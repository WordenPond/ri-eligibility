# Applying for MAGI Medicaid, and deciding it

Issue #42 (the first box). Code:
- `api/app/schemas/magi_application.py`, `api/app/services/magi_applications.py` and
  `api/app/routes/magi_applications.py`;
- the rules `magi.application` and `magi.eligibility_period`
  (`api/app/rules/programs/magi/application.py`), which apply `magi.coverage_group` ([magi.md](magi.md)).

Tests: `api/tests/test_magi_applications.py` and `api/golden/magi/application.yaml`.

What it shares with the other applications decided from the evidence is `ApplicationIn` and
`ApplicationService` (`api/app/services/ssi_applications.py`): recording once for a
`submission_key`, the three reads, and deciding a month for each person applying.
The MSP, EAD and LTSS applications ([msp-application.md](msp-application.md)) build on the same base.

A worker records an application for a household. Its facts become self-attested evidence,
written in one transaction. Then the worker asks for a decision on a month. Each request records
new determinations and never changes one.

## The decision on scope (2026-12-17)

The first slice is deliberately narrow. Confirmed with the maintainer on 2026-12-17:

- **Up to 12 people** on one application, anyone of them applying.
- **Income as paid.** The form takes each kind of income as a gross `amount` and how often it is
  paid (`frequency`: `hourly` with `hours_per_week`, `weekly`, `biweekly`, `semimonthly` or
  `monthly`), and self-employment net of the same period's business expenses. Evidence keeps it
  as said; the rules make it monthly (52/12 a week, 26/12 every two weeks, twice a month; #94,
  [MAGI rules](magi.md#household-income-29)). Income paid less often than monthly is refused. A self-employment loss is
  refused for now: it would offset other income (26 USC 62), and `magi.household_income` takes no
  negative amounts.
- **Refused, not guessed at:** kinds of income whose MAGI treatment depends on a fact the form
  doesn't ask. These are a pension and a retirement distribution (the taxable part), alimony
  (counted only under a divorce before 2019), rental income (the net), foster care payments (may
  not be income for taxes) and "other" (the kind is needed). Each is a `422 not_taken_yet` on
  the income item.
- **Not in this slice:**
  - screens for the worker (#48);
  - electronic verification (#43) and retroactive months (#31's rule is there, the application
    doesn't ask for them);
  - a referral to LTSS.

## Notices

A decision that passed or failed has a notice, as for MSP, EAD and LTSS
([medicaid-notice.md](medicaid-notice.md#magi)): `GET /v1/determinations/{id}/notice`, recorded
as given with `POST .../notice/given`. A later decision that fails where a pass stood is a
termination. It takes effect only once its notice is given in time, and what was granted stands
until then. A decision in another MAGI group takes nothing away. No task queue lists MAGI notices
yet, since there are no worker's screens for MAGI (#48).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/magi/applications` | `person:write` | `201`, the application id and a person id for each `ref`. A retry with the same `submission_key` returns the one recorded, with `200`; the same key with other answers is `409 submission_changed` |
| `GET /v1/magi/applications` | `person:read` | A page of applications, newest first, as for MSP |
| `GET /v1/magi/applications/{id}` | `person:read` | The dates, the `applicant` and the `people` in the order listed, with whether each one applies. `404` if unknown |
| `GET /v1/magi/applications/{id}/determinations` | `determination:read` | The decisions on it, newest first. `404` if unknown |
| `POST /v1/magi/applications/{id}/determine` | `determination:create` | `201`, `{"determinations": [...], "granted": [...]}`: one determination of `magi.application` for each person applying, the applicant first, and the eligibility they granted |

Each read is recorded in the audit log, one event per table with the columns it showed and never
a value. A MAGI application is shown in a person's case view ([case-view.md](case-view.md)) without
a page to open (`kind` `null`), and isn't in the task queues yet ([task-queues.md](task-queues.md)):
both follow the worker's screens.

`determine` takes an optional body, `{"month": "2026-12-01"}`, the first day of the month to
decide; without it, the month of application. It answers 409, and records nothing, with:
- `parameters_not_reviewed`: unless in [DEMO MODE](demo-mode.md)
- `rules_not_in_force`: applications before 2025-08-17
- `person_merged`
- `already_being_decided`
- `income_not_taken`: income on record, such as a worker's correction, that isn't a month's
  income of a kind decided here, or a self-employment loss

## What the application holds

| Asked | Recorded as | Read for the rule as |
|---|---|---|
| Name, birth date, citizenship, disability | `PersonService`, `StatusEvidence` | the age on the day read |
| `applying`, `caretaker_relative`, `required_to_file`, `indian_health_eligible` | the registered fact `magi_answers` | as said; one left out stays open |
| `medicare`: Part A premium-free, bought or none; Part B | `MedicareEntitlement` for each part held; no Part A and no Part B is `without_medicare` in `magi_answers` | `true` with either part, `false` without both, otherwise open |
| `pregnancy`: due date and children expected | the registered fact `pregnancy` | `expected_children` |
| `school`: enrollment and level | the registered fact `student_status` | `full_time_student` |
| `taxes`, `files_jointly_with`, `claimed_by` | `HouseholdGraph`: a filing intent and dependent claims for the year of the application | `expects_to_file`, `files_jointly_with`, `expects_to_be_claimed_by`, for the year of the month decided |
| `relationships`: spouse, parent, sibling | `HouseholdGraph.relate` | the household rule's relationships |
| `living_together`: groups of two or more | `HouseholdGraph.form_living_group` | `living_together` |
| `income` | `FinancialEvidence`, amount and frequency as said | `IncomeItem` as paid, net of business expenses; the rule makes it monthly |

Program households are never stored: `magi.household` derives one for each person from these
facts, when it decides them.

## How long a period lasts

A decision that **passes**, and isn't a [demo](demo-mode.md), grants its person an eligibility
segment in their coverage group, from the month decided until `period_end`. This goes through the
same `SsiEligibility` as MSP, so a decision only ever gives more (see
[msp-application.md](msp-application.md#eligibility)). The MAGI groups all give full Medicaid, so
none takes the place of another: a later decision fills months that aren't covered.

`magi.eligibility_period` sets `period_end`. It is keyed to a new relevant date, the
**decision date**: the day the determination is made, in Rhode Island. Granting a period
schedules its renewal (CMS SMD #26-001, footnote 17), so the length in force that day applies
(`magi.renewal.months`).

| Determined eligible | In the adult group | In any other MAGI group | Source |
|---|---|---|---|
| Before 2027-01-01 | 12 months | 12 months | 42 CFR 435.916(a)(1) |
| From 2027-01-01 | 6 months, or 12 for an exempt American Indian or Alaska Native | 12 months | Social Security Act 1902(e)(14)(L), added by P.L. 119-21 §71107; CMS SMD #26-001, pages 3-4 |

The months are counted from the month decided.

### Interpretations to confirm

| Question | What the system does | Sources |
|---|---|---|
| Does someone determined eligible in 2026 keep 12 months? | Yes. A renewal they were given in 2026 is not moved forward (CMS's Option 2), the reading that favors the applicant. Which option Rhode Island takes is to confirm with the State | SMD #26-001, pages 8-10 |
| What if the Indian Health question isn't answered? | The adult gets the 6 months the statute sets, and the trace shows `renewal_exempt` unanswered. A question about when to renew never holds up coverage | 1902(e)(14)(L)(ii); `magi.eligibility_period` |
| Who counts as exempt? | Someone who says they are an Indian eligible for services from the Indian Health Service, a tribe or an urban Indian organization | 1902(xx)(9)(A)(ii)(II), as SMD #26-001 page 4 reads it |
| A dependent claimed on a joint return | Is in the household of both spouses, whichever one is named as claiming them. This was a defect in `magi.household`, fixed with this application | 42 CFR 435.603(f)(1); 26 USC 6013 |

Everything here is `provenance: llm-draft`: the parameter `magi.renewal.months`, the golden
cases, and these readings.
