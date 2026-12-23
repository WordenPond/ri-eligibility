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

## In the browser

`frontend/src/auth/`: `oidc.ts` configures `oidc-client-ts`, and `AuthProvider` exposes `useAuth()`.

- **Flow:** authorization code with PKCE against the public client `ri-eligibility-web`. There is
  no client secret anywhere. The callback is `/signed-in`, which returns the user to the page they
  started from, and only ever to a path inside the app.
- **Tokens** stay in memory, never in localStorage or sessionStorage. Only the pending sign-in
  (state and PKCE verifier) goes in this tab's sessionStorage, because it must survive the
  redirect, and the library removes it once sign-in completes. After a reload the app shows as
  signed out; "Sign in" then completes without a password while the provider's session lives.
- **Idle lock:** 15 minutes without mouse, keyboard, touch or scroll activity signs the user out
  of the app and shows a notice (AC-11). The provider's own 15-minute idle session backs this up.
- **Sign out** ends the provider session too: the next sign-in asks for the password again.
- **Calls:** API calls carry `Authorization: Bearer <access token>`. `GET /v1/me` drives the
  "My account" page.
- **Authority:** the same origin at `/auth` by default. The dev stack sets `VITE_OIDC_AUTHORITY`
  because Keycloak runs on its own port there.

`make browser-check` (against `make deploy-local`) and `make browser-check-dev` (against
`make up`) sign in through real Chromium and Firefox. They check the account page in English and
Spanish, that no token or pending state is left in web storage, that sign-out ends the session,
and that there are no console or CSP errors. These checks run locally in Docker, not in CI.

## Roles

| Role | May | Purposes |
|---|---|---|
| applicant, authorized_representative | Own profile; own household's record (scoped in #20) | client_request |
| assister | Read and write people's data; **not** reveal identifiers, record proof or see decisions | case_management |
| eligibility_worker | Read and write people's data; reveal identifiers; decide applications, and read and replay determinations | case management, determination, appeal, break-the-glass |
| supervisor | Worker's permissions plus the audit log, and every worker's activity, statewide (`worker_activity:read`, [ADR 0011](../adr/0011-supervisor-dashboard.md)) | Worker's purposes plus quality control and audit review |
| policy_admin | Rules and parameters; **no** people's data | system_maintenance |
| auditor | The audit log; replay determinations (outcomes only, never input values); **no** other people's data | audit review, quality control, program integrity |
| account_admin | Organizations and who belongs to them ([organizations.md](organizations.md)); **no** case data | system_maintenance |

The mapping is `ROLE_PERMISSIONS` / `ROLE_PURPOSES`; tests pin the least-privilege
properties (for example, no people's data for policy admins and auditors).

## Endpoints so far

| Endpoint | Permission |
|---|---|
| `GET /v1/me` | profile:read |
| `GET /v1/audit/people/{person_id}/access-history` | audit:read (this read is itself audited) |
| `GET /v1/supervisor/worker-activity` | worker_activity:read (counts only; audited against the staff shown, see [worker-activity.md](worker-activity.md)) |
| `GET /v1/supervisor/worker-activity/{staff_id}/events` | worker_activity:read (one worker's actions; a disclosure about the people in them) |
| `POST /v1/snap/applications` | person:write (see [snap-application.md](snap-application.md)) |
| `GET /v1/snap/applications/{id}` | person:read (every row shown is audited) |
| `POST /v1/snap/applications/{id}/determine` | determination:create (see [snap-determination.md](snap-determination.md)) |
| `GET /v1/snap/applications/{id}/records`, and every `POST` that records answers or proof | evidence:record (see [snap-answers.md](snap-answers.md)) |
| `GET /v1/snap/applications/{id}/history` | determination:read (every version shown is audited; see [snap-answers.md](snap-answers.md#the-history-of-a-record)) |
| `GET /v1/determinations/{id}` | determination:read (audited for everyone it has facts about) |
| `GET /v1/determinations/{id}/notice` | determination:read (see [snap-notice.md](snap-notice.md)) |
| `POST /v1/determinations/{id}/notice/given` | notice:record (can reduce or end benefits: [snap-changes.md](snap-changes.md)) |
| `POST /v1/determinations/{id}/replay` | determination:replay (the outcomes shown are audited) |

## Local identity provider

| | Dev stack (`make up`) | Local deployment (`make deploy-local`) |
|---|---|---|
| Keycloak | http://localhost:8081 | `<public url>/auth` (same origin as the app) |
| Issuer | `http://localhost:8081/realms/ri-eligibility` | `$DEPLOY_PUBLIC_URL/auth/realms/ri-eligibility` |
| Test users | `worker1`, `supervisor1`, `auditor1`, `policy1`, `assister1`, `assister2`, `assister3`, `admin1`, `rep1`, `applicant1` | same |
| Password | `synthetic-dev-only-password` | random, `DEPLOY_TEST_USER_PASSWORD` in `.env.deploy` |

- All accounts are synthetic, and the realm file holds no secrets: passwords come from
  environment placeholders.
- For testers on your network: `make deploy-local DEPLOY_BIND=0.0.0.0
  DEPLOY_PUBLIC_URL=http://<your-ip>:8080`.
- `admin1` is an account admin: they put assisters in organizations at `/admin/organizations`
  ([organizations.md](organizations.md)). An assister has to sign in once before they can be
  added. Keycloak imports the realm only when it doesn't exist yet, so a local install from
  before `admin1` and `assister2`/`assister3` needs `make reset-local` to get them.
- `scripts/oidc_login.py` signs in like a browser and prints a token for manual API calls. The
  smoke tests use it.

The realm sets a 5-minute access token, a 15-minute idle session (AC-11), brute-force lockout
and a 12-character password policy. It configures, but does not force, WebAuthn passkeys.

## Deployment requirements (the State's identity provider)

These are provider and deployment configuration, not application code. They must be in place
before any real data (research 05 §B3):

- **Phishing-resistant MFA** (FIDO2/WebAuthn or PIV) for every staff role (IA-2(1)(2)(8)).
  Consumers get MFA after identity proofing at IAL2 (IA-12). ARC-AMPE v1.02 IA-12(01) also
  requires supervisor or sponsor authorization for every account, consumers included; v1.03
  reportedly drops it for proofed consumers, but that text isn't public (#57).
- **Inactivity:** disable staff accounts after 60 days (AC-2(3), ARC-AMPE v1.02) and consumer
  accounts after 15 months (v1.03, known only from a vendor's summary). Sessions lock after 15
  minutes idle (AC-11/AC-12, v1.02).
- **Provisioning** via SCIM. The `roles` claim is mapped from groups, and roles that grant FTI
  access require current training and background attestations (PS-3, AT-2/3). Which
  organization an assister works for is kept in this system, not the identity provider
  ([organizations.md](organizations.md)).
- **TLS everywhere;** `OIDC_ISSUER` and `OIDC_JWKS_URL` must be https in production (enforced
  at startup).
