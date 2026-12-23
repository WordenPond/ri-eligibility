# Organizations and their members

Part of #20 and #42. A navigator or certified application counselor agency is an **organization**.
The assisters it employs are its **members**, and they share the application drafts their
organization starts ([application-drafts.md](application-drafts.md)). An **account admin** keeps
both in this system's database. The identity provider says only who someone is and what role
they have.

Code:
- `app/models/organization.py`, `app/services/organizations.py`, `app/routes/organizations.py`;
- migration `0034`;
- `frontend/src/pages/Organizations*` (`/admin/organizations`).

## Decisions

Made by the project owner on 2026-12-22:

- **The database, not the identity provider**, keeps organizations and memberships, with an
  admin screen. This replaces a first design that read them from Keycloak groups.
- **A new role, `account_admin`**, with only `account:manage` (and `profile:read`). It sees no
  case data, and no other role may manage organizations. This keeps deciding who shares what
  apart from using it (separation of duties, AC-5).
- **Users are picked from those who have signed in.** The API notes a user the first time they
  sign in with a role (`app_user`: subject and username), so the admin picks a real account, not
  a typed name. Someone has to sign in once before they can be added.
- **One organization at a time.** A new draft is stamped with the starter's one organization. To
  move someone, end their membership and add them elsewhere; both stay on record.
- **Access ends at once.** Ending a membership, or deactivating an organization (which ends all
  of its memberships), stops that person sharing its drafts from the next request. Both are
  final; nothing is ever deleted.

## The tables

| Table | What | The API may change |
|---|---|---|
| `app_user` | Each user who has signed in with a role: subject (the IdP's stable id), the username it last came with, when first and last seen | `username`, `last_seen_at` |
| `organization` | Code (set once: lower-case letters, digits and hyphens), name, who created it and when, when it was deactivated and by whom | `name`, `deactivated_at`, `deactivated_by` |
| `organization_membership` | Which subject belongs to which organization, from when, until when, started and ended by whom | `ended_at`, `ended_by` |

- **The database enforces the rules:**
  - at most one open membership per user, through a unique index on `subject` where `ended_at`
    is null;
  - an end or a deactivation can't be undone, through a trigger (`rie_final_once`);
  - the API role can't delete anything.
- **Row-level security:** every table needs an audit context. Who may read or write is decided
  by the `account:manage` permission on every route, since none of it is case data.
- **Recording sign-ins:** `authorize` notes each sign-in with a role (`record_sign_in`). It
  writes only when the username changed or at most once an hour, and isn't audited as a write
  about anyone. The identity provider logs sign-ins.

## Whose organization it is: `rie_org()`

`rie_org()` is the organization of the signed-in actor: their open membership in an organization
that isn't deactivated.

- **It decides for itself.** It runs with the owner's rights and takes the actor from the audit
  context (`rie_actor()`). Nothing the API sends decides it.
- **It stamps new drafts.** A trigger on `application_draft` sets `organization_id` from it on
  every insert, whatever the insert says.
- **It decides who sees a draft.** The draft policy adds `organization_id = (SELECT rie_org())`
  to the rules in [record-scope.md](record-scope.md). It is evaluated once per statement, and is
  never true for someone who belongs to none.

## The API (`account:manage`)

| | |
|---|---|
| `GET /v1/organizations` | Every organization, active first, with how many belong now |
| `POST /v1/organizations` `{code, name}` | 201; 409 `code_taken` |
| `PATCH /v1/organizations/{id}` `{name}` | Rename; 404; 409 `deactivated` |
| `POST /v1/organizations/{id}/deactivate` | Final, and ends every membership; 404; 409 `deactivated` |
| `GET /v1/organizations/{id}/members` | Who belongs now, then who did (a disclosure, audited) |
| `POST /v1/organizations/{id}/members` `{subject}` | 201; 422 `unknown_user` (never signed in); 409 `already_member` (with the organization they belong to) or `deactivated` |
| `POST /v1/organizations/{id}/members/{membership}/end` | Final; 404; 409 `ended` |
| `GET /v1/users?q=` | Up to 50 people who have signed in whose username contains `q`, with where they belong (a disclosure, audited) |

Every change is an audit event (create or update, with the fields changed), recorded by the
service.

## Locally

`admin1` is the account admin. To try sharing, sign in once as `assister1`, `assister2` and
`assister3`. Then, as `admin1`, create two organizations at `/admin/organizations`, put
`assister1` and `assister2` in one and `assister3` in the other. A draft `assister1` saves is
then on `assister2`'s list and not on `assister3`'s.
