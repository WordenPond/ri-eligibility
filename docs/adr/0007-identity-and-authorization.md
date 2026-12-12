# 0007. Identity and authorization

- Status: Accepted
- Date: 2026-12-12

## Context
Every endpoint needs to know who is calling, and the audit log (#19) must record that person and their purpose of use. A real deployment will sign in through the State's identity provider (likely Entra ID or Okta), which provisions workers, enforces MFA and disables inactive accounts (research 05 §B3, controls 1–4). Local development and human testing need a realistic stand-in that the maintainers control.

## Decision
- **The API is a standard OIDC resource server.** It accepts bearer access tokens signed with RS256 or ES256 and checks issuer, audience, expiry and subject. Keys come from the provider's JWKS endpoint. The API runs no sessions and stores no passwords.
- **Roles come from the token's `roles` claim.** There are seven: applicant, authorized_representative, assister, eligibility_worker, supervisor, policy_admin and auditor. What each role may do, and which purposes of use it may claim, is code (`app/core/auth.py`), reviewed and tested like any rule.
- **Every endpoint declares a permission** through `Depends(authorize(...))`, and a test fails if a route lacks one. Only `/healthz` and `/readyz` are public.
- **Authorization binds the audit context.** The audit actor is the token's `sub`, never a name or email. The purpose comes from `X-Purpose-Of-Use`, and break-the-glass needs `X-Access-Reason`. Refusals are audited.
- **Locally, Keycloak** runs with a synthetic realm (`keycloak/ri-eligibility-realm.json`). It sits on its own port in the dev stack and behind the app's origin at `/auth` in `make deploy-local`.
- **The browser uses the authorization-code flow with PKCE** against a public client. No client secrets exist in the browser or the repository.

## Consequences
- Swapping in the State's provider is configuration only (`OIDC_ISSUER`, `OIDC_JWKS_URL`, `OIDC_AUDIENCE`), plus a `roles` claim mapping on the provider's side.
- **Account policy belongs to the provider and the deployment, not this code.** That covers phishing-resistant MFA for staff, 60-day and 15-month inactivity disables, and proofing (IA-12). It is documented in `docs/architecture/authentication.md` as deployment requirements.
- Row-level scoping (which households a worker or applicant may see) is not decided by roles alone; it is #20.
- Keycloak in dev mode is only for local testing, never a production identity provider for this project.
