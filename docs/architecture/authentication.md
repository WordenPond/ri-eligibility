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
  and shows a notice (AC-11). It ends the provider's session too, like **Sign out**: silent
  renewal keeps that session alive while the tab is open, so forgetting the token in the page
  alone would let anyone at the desk sign straight back in without a password or second factor.
  The notice survives the trip to the provider as a flag in this tab's sessionStorage, never a
  token. If the provider can't be reached, the page still forgets the token.
- **Sign out** ends the provider session too: the next sign-in asks for the password again.
- **Calls:** API calls carry `Authorization: Bearer <access token>`. `GET /v1/me` drives the
  "My account" page.
- **Authority:** the same origin at `/auth` by default. The dev stack sets `VITE_OIDC_AUTHORITY`
  because Keycloak runs on its own port there.

`make e2e` (against `make deploy-local`) and `make e2e-dev` (against `make up`) sign in as eight
kinds of user through real Chromium and Firefox ([end-to-end-tests.md](end-to-end-tests.md)). They
check the account page in English and Spanish, that nothing is left in web storage, that sign-out
ends the session, and that there are no console or CSP errors. They run locally in Docker, not in CI.

## Roles

| Role | May | Purposes |
|---|---|---|
| applicant | Own profile; own household's record (scoped in #20); apply online and save one application to finish later (`own_application:file`, [apply-online.md](apply-online.md)) | client_request |
| authorized_representative | Own profile; the record of the person they represent (scoped in #20) | client_request |
| assister | Read and write people's data; **not** reveal identifiers, record proof or see decisions | case_management |
| eligibility_worker | Read and write people's data; reveal identifiers; decide applications, and read and replay determinations | case management, determination, appeal, break-the-glass |
| supervisor | Worker's permissions plus the audit log, and every worker's activity, statewide (`worker_activity:read`, [ADR 0011](../adr/0011-supervisor-dashboard.md)), and the statewide reports (`report:run`, [ADR 0012](../adr/0012-reporting-package.md)) | Worker's purposes plus quality control, audit review and reporting |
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
| `GET /v1/reports/caseload`, `…/compliance`, `…/fns-366b`, `…/performance-indicators`, `…/eligibility-processing`, `…/eligibility-processing-update` | report:run (totals only; each read is one audit event with nobody in it, for the purpose `reporting`; see [reports.md](reports.md)) |
| `POST` and `GET /v1/reports/runs`, `GET …/runs/{id}`, `…/runs/{id}/worksheet` | report:run (federal reports kept as they were run; totals only, audited as above; see [reports.md](reports.md#reports-run-to-be-submitted)) |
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
and a 12-character password policy.

**Every sign-in needs a second factor** (IA-2(1)(2); decided 2026-12-22, QA finding S4): its
browser flow, "browser with a second factor", asks for the password and then a WebAuthn passkey
or an authenticator code (TOTP: HMAC-SHA1, 6 digits, 30 seconds, each code good once). That
holds for every role, applicants and representatives included. Someone with neither sets one up
before going on. A passkey is phishing-resistant, which production requires of staff (below);
the code is here so that every test can sign in.

- **Test users** each have an authenticator credential seeded at import, with one shared secret
  from a placeholder like the password: `synthetic-dev-only-otp-secret` on the dev stack,
  `DEPLOY_TEST_OTP_SECRET` (random) in `.env.deploy`.
- **Getting a code:** `scripts/totp.py` prints the code now (it reads `RIE_TEST_OTP_SECRET` or
  `DEPLOY_TEST_OTP_SECRET`; `set -a; . ./.env.deploy` first), and `scripts/totp.py --uri
  worker1` prints a link to add the test authenticator to an app.
- **Scripts:** `scripts/oidc_login.py` answers the code page itself, waiting for the next code if
  this user's was just used, and `make e2e` does the same in both browsers. A smoke
  check confirms that a password alone gets no token (`--password-only` exits 3).
- Keycloak imports the realm only when it doesn't exist yet, so a local deployment from before
  this needs `make reset-local` to get the second factor.

**The API checks it too.** A token whose `amr` claim names no second factor is refused, whatever
the identity provider was meant to do: 401 with `WWW-Authenticate: Bearer
error="insufficient_user_authentication"` (RFC 9470). The methods that count are
`OIDC_SECOND_FACTOR_METHODS`, by default RFC 8176's `otp`, `hwk`, `swk`, `sc` and `mfa`; the
setting can be changed for another provider but never emptied (`TokenVerifier`). In the realm,
the AMR mapper puts `amr` in the web client's tokens, and each step names its method (`pwd`,
`otp`, `hwk`) and for how long that holds (`default.reference.maxAge`): as long as the longest
session, so that a refreshed token, and signing in again within the session, keep it. Without that
setting Keycloak drops a method after a second. A local deployment from before it (#290) refuses
its users within minutes, and needs `make reset-local`, which deletes its data.

- **Someone who has just set up an authenticator** signed in without using it (Keycloak doesn't
  count setting one up), so their token says only `pwd` and the API refuses it. The app then
  signs in afresh once (`prompt=login`, `src/auth/AuthProvider.tsx`): password, then the new
  code. If the API still refuses, the app signs them out and says why, instead of trying again.

## Deployment requirements (the State's identity provider)

These are provider and deployment configuration, not application code. They must be in place
before any real data (research 05 §B3):

- **Phishing-resistant MFA** (FIDO2/WebAuthn or PIV) for every staff role (IA-2(1)(2)(8)).
  Its tokens must say so in `amr` (RFC 8176), with the values set in
  `OIDC_SECOND_FACTOR_METHODS`: the API refuses a token that names no second factor.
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
