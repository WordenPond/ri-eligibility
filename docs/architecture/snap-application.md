# SNAP application API

Issues #112 and #125 (version 2). Listing applications and decisions is issue #129. Code:
`api/app/routes/snap_applications.py`, `api/app/schemas/snap_application.py` (the contract),
`api/app/services/snap_applications.py`, `api/app/models/application.py`, migration `0013`.
Version 2: `snap_applications_v2.py` (routes) and `snap_application_v2.py` (the contract).
Tests: `api/tests/test_snap_applications.py`, `api/tests/test_snap_applications_v2.py`, `api/tests/test_snap_applications_list.py`.

Staff and assisters file an application for a household. Applicant self-service waits until
records can be scoped to a person's own household.

## Contract (v1)

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/snap/applications` | `person:write` | `201 {application_id, people: [{ref, person_id}]}`; a retry with the same `submission_key` returns the one already recorded (`200`), different content is `409` |
| `GET /v1/snap/applications` | `person:read` | A page of applications: [below](#listing-applications) |
| `GET /v1/snap/applications/{application_id}` | `person:read` | The application as recorded; 404 if unknown |
| `POST /v1/snap/applications/{application_id}/determine` | `determination:create` | The decision: [snap-determination.md](snap-determination.md) |
| `GET /v1/snap/applications/{application_id}/determinations` | `determination:read` | The decisions on it, newest first: [below](#listing-decisions-on-an-application) |
| The answers and proof that come after filing | `evidence:record` | [snap-answers.md](snap-answers.md) |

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
- **A retried submission is safe (#127).** `submission_key` is an optional random id the client
  makes once per draft and resends on every attempt. The same key with the same content returns
  the application already recorded (`200`, not `201`); the same key with different content is a
  `409` and records nothing. A unique index enforces it, so two attempts at once can't both be
  recorded. The key says nothing about a person, and neither it nor the body is logged. A request
  with no key is always recorded as a new application. An optional field left empty is not part of
  what is compared, so a later version of the contract doesn't turn a retry into a conflict.
- **Relationships:** `parent` means a is the natural, adoptive or step parent of b.
  `parental_control` means a, who is not b's parent, has parental control of b. `spouse` has no
  direction. This is the direction of `SnapRelationship` (7 CFR 273.1(b)(1)).
- **Groups:** a person is in at most one group of each kind. Someone in no group lives, or buys
  and cooks, alone.
- **Dates** are `YYYY-MM-DD`. **Amounts** are strings with up to 10 digits and 2 decimals, never
  JSON numbers.
- **Allowed values** are the existing enums: `ImmigrationStatus`, `IncomeType`, `ExpenseType`,
  `ResourceType` and `Frequency`.
- **Hourly pay** is an income with the frequency `hourly`. Its `amount` is the pay for one hour, and
  `hours_per_week` (a string, 0 to 168, up to 2 decimals) is how many hours a week are paid. The
  hours are required then and refused otherwise; a response has them only then. The rules convert
  the pay (RICR §1.6.8(C)(5), `snap.income_conversion`). The hours also say how much someone works.
- **Hours that change from week to week** are the average of the last four weeks (RICR
  §1.6.8(C)(3)(b)), unless the person expects something else from now on (7 CFR 273.10(c)(1)(ii)).
- **What a resource is used for** (#183): a resource may have `use` and, if it is a vehicle,
  `licensed` (true or false). Both are optional: left out, nobody has said. Which uses go with which
  kind is the parameter `snap.resource_use`; anything else is a 422 `answers_conflict` at
  `["body", "resources", n, "use"]` (or `"licensed"`), and nothing is recorded. A response has
  them as recorded, or `null`. See [snap-determination.md](snap-determination.md).
- **Hours at another rate,** such as overtime, are an income of their own with that rate and those
  hours. The weekly hours of all jobs are added up. RICR §1.6.8(C)(3)(b)(1) names overtime as a
  reason why hourly pay changes.
- **An expense by the hour is refused.** The evidence tables reject it too.
- **A foster care or guardianship payment** is the income type `foster_care`. `person` is who gets
  it, and in version 2 `for_person` names the child or adult it is for, someone else on the
  application. It is required for that type and refused for any other. The payment counts only if
  that person is a member of the household (7 CFR 273.9(b)(2)(ii), (c)(15); RICR
  §1.5.3(A)(24)) (#164). Version 1 can't say whom it is for, so it refuses `foster_care`
  (`version_2_needed`); reading one, it shows the payment without `for_person`.
- **Limits:** 50 people and 200 entries per list. These bound the work of one request.

`GET` returns the same fields plus `application_id`, `status` (`submitted`), `submitted_at`, and
`person_id` on each person. A resource owned together, from
[one application for several programs](one-application.md), is an entry for each owner with their
share of the value. Entries come back ordered by the people's order in the request; several
entries for one person come in a stable order that may differ from the request. Amounts always
have two decimals.

## Version 2: more questions

Version 1 doesn't ask everything that the rules need, so a worker had to ask the household again.
Version 2 (#125) is version 1 with more answers. Version 1 stays as it is: it refuses the new
fields, and never shows them.

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v2/snap/applications` | `person:write` | As version 1 |
| `GET /v2/snap/applications/{application_id}` | `person:read` | The application as recorded, with the new answers. Filed as version 1, it has none |
| `GET /v2/snap/intake-ages?on=2026-11-04` | `person:write` | [Whom to ask what](snap-intake-form.md#who-is-asked-what) |

Everything else about an application stays under `/v1`.

```json
{
  "people": [
    {"ref": "p1", "…": "…",
     "ssn_status": "applied",
     "receives_ri_works": false,
     "student": {"enrollment": "half_time", "level": "post_secondary", "work_study": true},
     "work": {"weekly_hours": "22.5", "unfit": false, "pregnant": false}}
  ],
  "household": {
    "home": {"living_arrangement": "private_residence",
             "address": {"line1": "100 Synthetic St", "city": "Providence", "state": "RI", "zip5": "02903"}},
    "heating_or_cooling_billed": true,
    "energy_assistance_received": false,
    "farmworker": false
  }
}
```

- **Every new answer can be left out**, and `null` means the same: nobody knows, or nobody was
  asked. Nothing is recorded then, and the decision asks for the fact if it needs it. It is never
  a "no".
- **The names** are those of the requests that record the same answers later
  ([snap-answers.md](snap-answers.md)). `work` leaves out what the household can't know: whether the
  area is waived, and the months already counted against the time limit. A worker adds them from
  the records.
- **`ssn_status`** says why there is no number: `applied`, `good_cause` or `refused`. That someone
  has a number can't be recorded without it, so this stays open until a worker records the number.
- **`citizenship_status`** can also be `declined`: the household chose not to give it, which it
  does not have to (7 CFR 273.4(b)(2); RICR 1.4.2(D)(5)). It is recorded as
  `immigration_status_declined`, never as a status. That person can't get SNAP, nobody asks for
  the status again, and the others can still get it (#126). A worker can record one later with `status-declined`
  (#192). Version 1 refuses `declined`, and
  leaves the field out when it reads such a person.
- **`home`** is where the applicant lives. `homeless` covers shelters (7 CFR 271.2) and has no
  address. Never say what kind of facility someone stays in.
- **`race_ethnicity`** (of a person) is the applicant's own answer, and voluntary (7 CFR 272.6(g)).
  The form says so, that it changes neither eligibility nor benefits, and why it is asked. It asks
  nobody else: [FNS-101](https://fns-prod.azureedge.us/sites/default/files/resource-files/Form%20FNS-101.pdf)
  counts one "household contact" per household, the person who applies or is interviewed.
  - It is the one fact Medicaid's forms fill too, in the detailed categories of T-MSIS
    ([tmsis.md](tmsis.md)), so nobody has two answers. `declined`: they were asked and chose not to
    say. Left out: nobody asked or answered.
  - A worker adds or replaces an answer after filing on the person's page, as they give it: never
    from how someone looks, their name or their language.
  - Who asked is recorded with it (`asked_by`, decision of 2026-12-29): `snap` on SNAP's own form;
    on the one application, `snap` and, for each person on a Medicaid application, `medicaid`. The
    household doesn't say it, so it isn't in what is read back. An answer only SNAP asked for is
    never sent in [FHIR](fhir.md), [NIEM](niem.md) or a plan's [834 file](x12-834.md) (7 CFR
    272.1(c)(1)); [T-MSIS](tmsis.md) reports it to CMS.
  - No rule reads it, and it is in no determination's inputs or trace.
  - A State may ask more categories than FNS-101's if each maps to one of them
    ([88 FR 86563](https://www.govinfo.gov/content/pkg/FR-2023-12-14/pdf/2023-27351.pdf), quoting FNS
    Instruction 113-1). These do, except `other`, for which the form has no line. Every form still
    offers it, in the applicant's own words, and nobody picks a listed race for them
    ([decisions](../decisions.md#settled-by-the-standing-rule)). How to count an applicant whose
    only race is `other` has to be settled with FNS before a report is built.
  - Nothing waits for an answer nobody gave.

    | FNS-101 | Races recorded |
    |---|---|
    | American Indian or Alaska Native | `american_indian_alaska_native` |
    | Asian | `asian_indian`, `chinese`, `filipino`, `japanese`, `korean`, `vietnamese`, `other_asian` |
    | Black or African American | `black` |
    | Native Hawaiian or Other Pacific Islander | `native_hawaiian`, `guamanian_chamorro`, `samoan`, `other_pacific_islander` |
    | White | `white` |
    | Hispanic or Latino (column B) | `mexican`, `puerto_rican`, `cuban`, `other_hispanic` |

| Answer | Recorded as | About |
|---|---|---|
| `citizenship_status: declined` | `immigration_status_declined` | The person |
| `race_ethnicity` | `race_ethnicity` | The applicant |
| `ssn_status` | `ssn_status` | The person |
| `receives_ri_works` | `ri_works_coverage` | The person |
| `student`, `work` | `student_status`, `snap_work_status` | The person |
| `home` | `residence` | The applicant |
| `heating_or_cooling_billed`, `energy_assistance_received` | `heating_or_cooling`, `energy_assistance` | The applicant |
| `tanf_funded_service`, `farmworker` | `snap_household` | The applicant |

The form no longer asks `tanf_funded_service`: every household has the TANF-funded service, so no
rule reads it (C19 in [snap-review.md](snap-review.md)). The contract still accepts it, so older
clients keep working.

They are recorded in the same transaction as the rest, `self_attested` and `unverified`.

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
| `hours_required`, `hours_not_hourly` | Hourly pay without its weekly hours; hours with any other pay |
| `too_many_hours` | More than 168 hours in a week |
| `hourly_not_supported` | An expense by the hour |
| `answer_needed` | Version 2: someone enrolled without a `level`, or a home without its address |
| `answers_conflict` | Version 2: a `level` for someone not enrolled, or an address for someone homeless |
| `address_not_usable` | Version 2: an address without a street or city in it |

## How it is stored

| Submitted | Recorded through | As |
|---|---|---|
| Name, birth date | `PersonService.create_person` | Legal name and demographics |
| `citizenship_status` | `StatusEvidence` | `immigration_status`; `declined` (version 2) is a registered fact instead |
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
| `person_demographic.race`, `ethnicity`, `needs_interpreter` | empty, empty (the answers are the fact `race_ethnicity`), `false` |
| `immigration_status.military_connection` | `false` |
| `resource_valuation.encumbrance` | `0` |
| `resource_ownership.can_access` | `true` |

`disabled` is different: it is required, so no `disability` row for a person on the application
means they answered "no". A `parent` may be a natural, adoptive or step parent; the form does not
say which, and it is stored as `parent`.

## Listing applications

`GET /v1/snap/applications` finds an application a worker or assister lost the number to, without
showing more than is needed to pick the right one: the applicant's current legal name, the
application date, whether it is decided, and nothing else about the household.

Query parameters, all optional:

| Parameter | Meaning |
|---|---|
| `page` (default 1), `page_size` (default 25, max 100) | Which page, and how many rows. `422` if `page_size` is out of range |
| `filed_from`, `filed_to` | Bound `application_date`, inclusive. `422 date_range` if `filed_from` is after `filed_to` |
| `decided` | `true` when the latest determination is `pass` or `fail`, `false` otherwise (no determination, or the latest is `unknown` or `pending_verification` — something is still missing), omitted for both (#172) |
| `oldest_first` | `true` for the oldest `application_date` first. For those not decided that is the nearest day 30 and day 60 first ([snap-clock.md](snap-clock.md)) |

```json
{
  "applications": [
    {
      "application_id": "…", "application_date": "2026-11-04", "submitted_at": "…",
      "status": "submitted", "applicant_given_name": "…", "applicant_family_name": "…",
      "decided": false, "decide_by": "2026-12-04", "deny_after": "2027-01-03"
    }
  ],
  "page": 1, "page_size": 25, "total": 1
}
```

Newest `application_date` first unless `oldest_first`, ties broken by id. `decide_by` and
`deny_after` are day 30 and day 60, or `null` when their figures can't be used (#159). The applicant's name is their current legal
name (`person_name`, `name_use: legal`, as of today), not the name as it was reported on the
application: `as_recorded` in [snap-determination.md](#what-is-read) explains why a determination
reads facts as of the application date, but a worker picking an application out of a list wants to
recognize the household as it is known today.

## Listing decisions on an application

`GET /v1/snap/applications/{application_id}/determinations` lists the determinations recorded for
one application, newest first, with only what is needed to tell them apart. 404 if the application
is unknown.

```json
[
  {"determination_id": "…", "created_at": "…", "outcome": "pass", "demo": true}
]
```

An empty list means the application has not been decided yet, not an error. Each decision in full,
including its trace and values, is still read through `GET /v1/determinations/{determination_id}`
([snap-determination.md](snap-determination.md)).

## Audit and logs

- Every route that reveals personal data records a disclosure for every row, with the column names
  and the people concerned. `POST` records it before the commit, so nothing is saved if it cannot
  be recorded. The applications list discloses only `person_name.given_name`/`family_name` and the
  `application` columns already listed above; the decisions list discloses only
  `determination.outcome` and `created_at`.
- Logs carry the application and person ids only. Database errors are logged as a type, SQLSTATE
  and constraint name, and reach the client as a bare 500 (`api/app/routes/errors.py`).
