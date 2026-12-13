# SNAP application API

Issue #112. Code: `api/app/routes/snap_applications.py`, `api/app/schemas/snap_application.py`
(the contract), `api/app/services/snap_applications.py`, `api/app/models/application.py`,
migration `0013`. Tests: `api/tests/test_snap_applications.py`.

Staff and assisters file an application for a household. Applicant self-service waits until
records can be scoped to a person's own household.

## Contract (v1)

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/snap/applications` | `person:write` | `201 {application_id, people: [{ref, person_id}]}` |
| `GET /v1/snap/applications/{application_id}` | `person:read` | The application as recorded; 404 if unknown |
| `POST /v1/snap/applications/{application_id}/determine` | `determination:create` | The decision: [snap-determination.md](snap-determination.md) |

The request names people by a `ref` the client chooses; the server assigns the person ids.

```json
{
  "application_date": "2026-11-04",
  "applicant": "p1",
  "people": [
    {"ref": "p1", "given_name": "Synthetic", "family_name": "Example", "birth_date": "1992-11-09",
     "citizenship_status": "us_citizen", "disabled": false},
    {"ref": "p2", "given_name": "Sample", "family_name": "Example", "birth_date": "2019-11-21",
     "citizenship_status": "us_citizen", "disabled": false}
  ],
  "relationships": [{"kind": "parent", "a": "p1", "b": "p2"}],
  "living_together": [["p1", "p2"]],
  "purchase_and_prepare_together": [["p1", "p2"]],
  "income": [{"person": "p1", "type": "wages", "amount": "520.00", "frequency": "biweekly"}],
  "expenses": [{"type": "rent", "amount": "1150.00", "frequency": "monthly", "paid_by": "p1"}],
  "resources": [{"owner": "p1", "type": "checking", "value": "340.00"}]
}
```

- **Every field is required.** An empty list is an answer ("no income"); a missing one is refused,
  so a skipped question is never taken for a "no".
- **Relationships:** `parent` means a is the natural, adoptive or step parent of b.
  `parental_control` means a, who is not b's parent, has parental control of b. `spouse` has no
  direction. This is the direction of `SnapRelationship` (7 CFR 273.1(b)(1)).
- **Groups:** a person is in at most one group of each kind. Someone in no group lives, or buys
  and cooks, alone.
- **Dates** are `YYYY-MM-DD`. **Amounts** are strings with up to 10 digits and 2 decimals, never
  JSON numbers.
- **Allowed values** are the existing enums: `ImmigrationStatus`, `IncomeType`, `ExpenseType`,
  `ResourceType` and `Frequency`.
- **Hourly amounts are refused.** `hourly` is a `Frequency`, but it says nothing without weekly
  hours, which this version does not ask for. The evidence tables reject it too.
- **Limits:** 50 people and 200 entries per list. These bound the work of one request.

`GET` returns the same fields plus `application_id`, `status` (`submitted`), `submitted_at`, and
`person_id` on each person. Entries come back ordered by the people's order in the request; several
entries for one person come in a stable order that may differ from the request. Amounts always
have two decimals.

### Errors

422 responses have FastAPI's shape, `{"detail": [{"type", "loc", "msg"}]}`, where `loc` is the
exact field, such as `["body", "income", 1, "person"]`. The `input` and `ctx` keys are left out,
on every route, because they repeat what was submitted. Checks between fields run once each field
is valid by itself. Their types:

| `type` | Meaning |
|---|---|
| `unknown_ref` | The ref is not one of `people` |
| `duplicate_ref` | Two people share a ref |
| `same_person` | A relationship between a person and themselves |
| `duplicate_relationship` | The pair already has a spouse or parent relationship, or a parental-control one |
| `already_in_group`, `empty_group` | A person listed twice in one kind of group; a group of nobody |
| `date_in_future`, `birth_after_application`, `birth_too_early` | Impossible or mistyped dates |
| `date_format` | Not `YYYY-MM-DD` |
| `hourly_not_supported` | See above |

## How it is stored

| Submitted | Recorded through | As |
|---|---|---|
| Name, birth date | `PersonService.create_person` | Legal name and demographics |
| `citizenship_status` | `StatusEvidence` | `immigration_status` |
| `disabled: true` | `StatusEvidence` | `disability`, determined by `self_reported` |
| `spouse`, `parent` | `HouseholdGraph.relate(a, b, …)` | `relationship`, stored once per pair |
| `parental_control` | `HouseholdGraph.set_parental_control` (child b, controller a) | `parental_control` |
| Groups | `HouseholdGraph` | Living and meal groups. The SNAP household is still derived |
| Income, expenses, resources | `FinancialEvidence` | Gross amounts; the owner holds the whole resource |

- **Provenance:** every fact is `self_attested`, `unverified`, reported on the application date and
  valid from it. Read the facts as of the application date or later, not the first of its month.
- **One transaction.** Everything is saved or nothing is. Audit events are the exception: they are
  written separately and keep failed attempts (see [audit-log.md](audit-log.md)).
- **The filing record** is `application` (program, date, applicant, status, who filed it) and
  `application_person` (person, ref, position). It never repeats a fact. The API may insert and
  read, not change, both; `application_person` is immutable even for the owner.
- **As recorded:** all facts share one recorded time, the application's `created_at`. `GET` reads
  the evidence as known then, so later corrections never alter what was filed. A determination
  reads the evidence as known when *it* runs.
- **New people every time.** Without identifiers nobody can be matched, so filing twice creates two
  sets of people. Duplicates are resolved with `PersonService.merge`.

## What is not asked

A fact the application does not ask is unknown, not "no". Most are simply absent, but some columns
cannot be empty and hold a placeholder. Rules must not read these as answers:

| Column | Placeholder |
|---|---|
| `person_demographic.sex_at_birth` | `unknown` |
| `person_demographic.preferred_language` | `und` (ISO 639-2 "undetermined") |
| `person_demographic.race`, `ethnicity`, `needs_interpreter` | empty, empty, `false` |
| `immigration_status.military_connection` | `false` |
| `resource_valuation.encumbrance` | `0` |
| `resource_ownership.can_access` | `true` |

`disabled` is different: it is required, so no `disability` row for a person on the application
means they answered "no". A `parent` may be a natural, adoptive or step parent; the form does not
say which, and it is stored as `parent`.

## Audit and logs

- Both routes record a disclosure for every row they reveal, with the column names and the people
  concerned. `POST` records it before the commit, so nothing is saved if it cannot be recorded.
- Logs carry the application and person ids only. Database errors are logged as a type, SQLSTATE
  and constraint name, and reach the client as a bare 500 (`api/app/routes/errors.py`).
