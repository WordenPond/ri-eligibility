# 0010. Whose records a user may see, decided by the database

- Status: Accepted by the project owner (2026-12-27)
- Date: 2026-12-21

## Context
Roles (ADR 0007) say what a user may *do*. Before this ADR they did not say *about whom*. Any
assister could open any application by its id. Research 04 §6.5 asks for row-level security
keyed on who is signed in:
- workers see their office's cases or queue;
- clients see their own household;
- assisters see the applications they are linked to.

#20 delivered deny-by-default RLS and FTI isolation, and left this part for later.

Rhode Island DHS gives each household a "home office" by town, for scheduling interviews only
([office locator](https://dhs.ri.gov/office-locator-tool)). People may apply at any office
(218-RICR-20-00-1 §1.3.2(A)(2); 210-RICR-30-00-3 §3.1.4). Staff work backlogs across offices
(DHS staffing report, September 2024).

## Decision
- **A scope per role, as code** (`ROLE_SCOPES`). A user's scope is the union over their roles:
  - staff and auditors: `all`;
  - assisters: `filed`;
  - applicants and representatives: `own`, the person their sign-in is linked to by a one-time
    code a worker issues after checking who they are ([account-links.md](../architecture/account-links.md));
  - policy administrators: none.
- **Postgres enforces it.** The scope travels as `rie.scope` beside `rie.actor`. Each table
  about people has a `rie_context` policy that asks `rie_sees_person(...)` about the person the
  row is about, for reading and writing alike.
- **Creators see what they create.** `person`, `address`, `resource`, `living_group` and
  `meal_group` get `created_by`, filled in by the database from `rie.actor`.
- **What must see past the scope is a narrow `SECURITY DEFINER` function**:
  - the audit chain trigger;
  - whether an identifier is on record;
  - the id of an address already on record;
  - the access history of a person in scope.
- **Workers stay statewide** for now. A home office, if one is modeled, decides where interviews
  are scheduled, not who may see a case. That follows DHS's own practice.

## Consequences
- A route that forgets a check still can't show records outside the user's scope.
- Every new table about people must call `rie_sees_person` in its policy, and a test enforces it.
- The per-row policy costs a function call. For `all` it returns at once; for `filed` it uses
  the indexes on `application.created_by` and `person.created_by`.
- Applicant and representative sign-ins see nothing until a worker links them. The link is only as
  strong as the worker's identity check, until the State's identity provider proofs people
  (IA-12).
