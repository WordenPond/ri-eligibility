# Whose records each user may see

Part of #20. Row-level security (`database-roles.md`) already hides every row from a code path
that has no audit context. This adds the second question: given who is signed in, **which
people's records** may they see? The database answers it, so a route that forgets to check still
can't show someone else's data. Code: `ROLE_SCOPES` in `app/core/auth.py`, `RecordScope` in
`app/core/audit.py`, `app/db/context.py`, migration `0031`.

## Scopes

A user's scope is the union of their roles' scopes, sent to Postgres with every statement as the
transaction-local setting `rie.scope`, beside `rie.actor` and `rie.purpose`.

| Role | Scope | Sees |
|---|---|---|
| Eligibility worker, supervisor | `all` | Everyone. Every read is still audited. |
| Auditor | `all` | Everyone, through the routes their permissions allow (audit log, replay). |
| Assister | `filed` | The people on the applications they filed, the records they created, and nobody else (research 04 §6.5: "assisters see only applications they are linked to"). |
| Policy administrator | none | Nobody: they manage rules and figures, never people. |
| Applicant | `own`, `filed` | The person their sign-in is linked to, with a worker's code ([account-links.md](account-links.md)) or by an application they filed online as someone new: themself and the people on applications they made. And, as an assister does, the people on the applications they filed online themself ([apply-online.md](apply-online.md)). Nobody until then. |
| Authorized representative | `own` | The person they represent while the designation holds, once their sign-in is linked with a worker's code. Nobody until then: they hold `filed` too, but only during the request that files an application online ([apply-online.md](apply-online.md#as-a-representative)). |

This system's own jobs (`acting_as(...)` with a `SYSTEM` or `SERVICE` actor) keep `all`.

## How the database decides

- **`rie_sees_person(person)`** is true in three cases:
  - the scope is `all`;
  - the scope is `filed`, and the person was created by this user or is on an application this
    user filed (`application`, `snap_joined`);
  - the scope is `own`, and the person is the one a link of this user names (or merged with it),
    or is on an application that person made. For a representative, it is only the person they
    act for, while the designation is in force.
- **Each table's `rie_context` policy** asks it about the person the row is about:
  `person_id` for evidence, determinations, segments, notices and cases; either person for a
  relationship, parental control or a dependent claim. Reading and writing are scoped alike, so
  an assister can't add a fact to someone they can't see.
- **Rows that name no person directly** (`address`, `resource`, `living_group`, `meal_group`)
  are visible through the people they belong to, and to whoever created them.
- **`created_by`**: `person` and those four tables record who created each row, filled in by
  the database from `rie.actor`. A new row is visible to its creator before anything links it to
  them. Existing people got the actor of the audit event that created them.
- **Having made a person, an application or a signature** shows it only to someone with the scope
  `filed` (migration `0040`), so a representative doesn't keep seeing what they filed.
- **Applications** are visible to whoever filed them, and to whoever may see their applicant.
- **Saved drafts** are visible to whoever created or last saved them, to colleagues in the
  organization that started them, and to a caller holding the draft's key
  ([application-drafts.md](application-drafts.md)). The API sets `rie.draft_key` for the
  transaction when a request names one. `rie_org()` (migration 0034) is the actor's organization,
  read by the database from their open membership ([organizations.md](organizations.md)).
- **The audit log**: anyone may write their own events, and reads are scoped to one's own
  unless the scope is `all`.
- **Federal tax information** needs FTI access *and* the person in scope.

The functions run with their owner's rights (`SECURITY DEFINER`), so their own lookups aren't
scoped.

## Things that must see past the scope

Some answers depend on rows the caller may not read. They run with the owner's rights and return
no more than they must:

- **The audit chain trigger** links each event to the last one written, whoever's it is. Run
  with the caller's rights, it would link to the last event the caller could see, and the chain
  would break.
- **`rie_identifier_taken`**: is this Social Security number on anyone's record? An identifier
  has one owner. An assister filing for someone whose number is already on record doesn't add
  it a second time, and learns nothing about whose it is (`PersonService.identifier_taken`).
- **`rie_address_id`**: an address is shared by everyone at it, and stored once. An assister
  who gives an address already on record links to it by its id, and sees nothing about who else
  lives there (`HouseholdGraph.address`).
- **`rie_access_history`** (who accessed my record) gives nothing about a person outside the
  scope.

## Rules for new tables

- A table about people states its expression in its migration:
  `rie_has_context() AND (rie_sees_person(person_id))` for USING and WITH CHECK. Only tables
  about nobody (fact types, parameters) keep the bare `rie_has_context()`.
- `test_every_table_about_people_is_scoped` (`tests/test_record_scope.py`) fails for a table
  whose policy doesn't call a scope function.
- A lookup that has to find a row the caller may not see (to keep one owner, or one copy) is a
  `SECURITY DEFINER` function that returns the least it can: a yes or no, or an id.

## Not covered yet

- **Offices.** Workers are statewide. DHS assigns each household a home office by town
  ([office locator](https://dhs.ri.gov/office-locator-tool)), but only for scheduling
  interviews. People may apply at any office ("No Wrong Door"; 218-RICR-20-00-1 §1.3.2(A)(2);
  210-RICR-30-00-3 §3.1.4), and staff work backlogs across offices.
