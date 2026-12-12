# Authentication and authorization

Issue #18; decision in [ADR 0007](../adr/0007-identity-and-authorization.md). Code:
`api/app/core/auth.py` (roles, permissions, token verification), `api/app/routes/security.py`
(the per-endpoint dependency). Local identity provider: `keycloak/`.

## Request flow

1. The browser signs in at the identity provider (authorization code + PKCE) and calls the API
   with `Authorization: Bearer <access token>`.
2. `authorize(Permission.X)` verifies the token:
   - signature (RS256/ES256 from JWKS), issuer, audience `ri-eligibility-api`, expiry, `sub`;
   - a missing or invalid token gives **401**;
   - an unreachable provider gives **503**, never a silent pass.
3. It resolves the **purpose of use**:
   - `X-Purpose-Of-Use`, or the role's default when the header is absent;
   - an unknown purpose gives 400;
   - a purpose the role may not claim gives 403;
   - break-the-glass without `X-Access-Reason` gives 400.
4. It checks the **permission**. A refusal gives **403** and is recorded as an audit event with
   outcome `denied`, the route *template* (never the concrete ids) and the permission.
5. It binds the **audit context** (actor = token `sub`, purpose, reason), so everything the
   endpoint touches is attributed to this user (see [audit-log.md](audit-log.md)).

## Roles

| Role | May | Purposes |
|---|---|---|
| applicant, authorized_representative | Own profile; own household's record (scoped in #20) | client_request |
| assister | Read and write people's data; **not** reveal identifiers | case_management |
| eligibility_worker | Read and write people's data; reveal identifiers | case management, determination, appeal, break-the-glass |
| supervisor | Worker's permissions plus the audit log | Worker's purposes plus quality control and audit review |
| policy_admin | Rules and parameters; **no** people's data | system_maintenance |
| auditor | The audit log; **no** people's data | audit review, quality control, program integrity |

The mapping is `ROLE_PERMISSIONS` / `ROLE_PURPOSES`; tests pin the least-privilege
properties (for example, no people's data for policy admins and auditors).

## Endpoints so far

| Endpoint | Permission |
|---|---|
| `GET /v1/me` | profile:read |
| `GET /v1/audit/people/{person_id}/access-history` | audit:read (this read is itself audited) |

## Local identity provider

| | Dev stack (`make up`) | Local deployment (`make deploy-local`) |
|---|---|---|
| Keycloak | http://localhost:8081 | `<public url>/auth` (same origin as the app) |
| Issuer | `http://localhost:8081/realms/ri-eligibility` | `$DEPLOY_PUBLIC_URL/auth/realms/ri-eligibility` |
| Test users | `worker1`, `supervisor1`, `auditor1`, `policy1`, `assister1`, `rep1`, `applicant1` | same |
| Password | `synthetic-dev-only-password` | random, `DEPLOY_TEST_USER_PASSWORD` in `.env.deploy` |

- All accounts are synthetic, and the realm file holds no secrets: passwords come from
  environment placeholders.
- For testers on your network: `make deploy-local DEPLOY_BIND=0.0.0.0
  DEPLOY_PUBLIC_URL=http://<your-ip>:8080`.
- `scripts/oidc_login.py` signs in like a browser and prints a token for manual API calls. The
  smoke tests use it.

The realm sets a 5-minute access token, a 15-minute idle session (AC-11), brute-force lockout
and a 12-character password policy. It configures, but does not force, WebAuthn passkeys.

## Deployment requirements (the State's identity provider)

These are provider and deployment configuration, not application code. They must be in place
before any real data (research 05 §B3):

- **Phishing-resistant MFA** (FIDO2/WebAuthn or PIV) for every staff role (IA-2(1)(2)(8)).
  Consumers get MFA after identity proofing at IAL2 (IA-12).
- **Inactivity:** disable staff accounts after 60 days and consumer accounts after 15 months
  (AC-2(3)). Sessions lock after 15 minutes idle (AC-11/AC-12).
- **Provisioning** via SCIM. The `roles` claim is mapped from groups, and roles that grant FTI
  access require current training and background attestations (PS-3, AT-2/3).
- **TLS everywhere;** `OIDC_ISSUER` and `OIDC_JWKS_URL` must be https in production (enforced
  at startup).
