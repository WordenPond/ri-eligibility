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
  - electronic verification beyond income ([below](#electronic-income-data), #43); and
    retroactive months (#31's rule is there, the application
    doesn't ask for them).

  An LTSS application reads the decision on the adult group from here
  ([ltss-application.md](ltss-application.md#the-magi-adult-group-first)).

## Community engagement

From January 1, 2027 `magi.application` is version 2: someone placed in the adult group also has
to show community engagement, or be excluded from it (Social Security Act 1902(xx); 42 CFR
435.550 to 435.560). An application waits while the person has their 30 days to answer the notice
of noncompliance; a renewal passes and coverage continues meanwhile. Nothing is decided against
anyone for it through June 30, 2027. Everything is in
[community-engagement.md](community-engagement.md).

## Notices

A decision that passed or failed has a notice, as for MSP, EAD and LTSS
([medicaid-notice.md](medicaid-notice.md#magi)): `GET /v1/determinations/{id}/notice`, recorded
as given with `POST .../notice/given`. A later decision that fails where a pass stood is a
termination. It takes effect only once its notice is given in time, and what was granted stands
until then. A decision in another MAGI group takes nothing away. The task queues list the notices
still to give ([task-queues.md](task-queues.md)).

## On screen

The pages are those of MSP, EAD and LTSS with another `kind` ([msp-application.md](msp-application.md)),
for the same permissions (#48):

| Page | Shows |
|---|---|
| `/magi/applications` | The applications, newest first, in the menu too. A new one is entered at `/apply` ([one-application.md](one-application.md)) |
| `/magi/applications/{id}` | Who is on it and who applies, the decisions already made, and the month to decide: the month of application or a later one, up to a year past today. No month before the application is offered, because the form asks about none |
| `/determinations/{id}` | The result, the coverage group, the days by which something has to be proved or answered, how community engagement was decided for each month, and every step in words. An undecided one that asks for something (the notice of noncompliance, a renewal form) links to its notice |

With `evidence:record` too, the application's page has:
- **Checks and proof** (`frontend/src/case/ChecksPanel.tsx`, shared with MSP, EAD and LTSS): ask the
  sources about income or status for a month, record that documents prove someone's income or
  status, and record an explanation of a difference in income (§5.10(B)). It shows counts only, as
  the API answers, and what was found is read with the next decision.
- **Work and community engagement** (`frontend/src/case/EngagementPanel.tsx`): what someone did in one
  month, and what excludes them ([community-engagement.md](community-engagement.md#on-screen)).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/magi/applications` | `person:write` | `201`, the application id and a person id for each `ref`. A retry with the same `submission_key` returns the one recorded, with `200`; the same key with other answers is `409 submission_changed` |
| `GET /v1/magi/applications` | `person:read` | A page of applications, newest first, as for MSP |
| `GET /v1/magi/applications/{id}` | `person:read` | The dates, the `applicant` and the `people` in the order listed, with whether each one applies. `404` if unknown |
| `GET /v1/magi/applications/{id}/determinations` | `determination:read` | The decisions on it, newest first. `404` if unknown |
| `POST /v1/magi/applications/{id}/income-check` | `evidence:record` | `{"asked", "found", "without_ssn"}`: counts only ([below](#electronic-income-data)). `409 refused` if the source won't be asked. An optional `{"month"}` says which month it is for, as for `determine`: for the one that renews a period, it begins the renewal ([renewal.md](renewal.md#when-a-renewal-is-initiated)) |
| `POST /v1/magi/applications/{id}/income-explanation` | `evidence:record` | `204`: `{"person_id", "explanation"}` recorded. `404` if the person isn't on the application |
| `POST /v1/magi/applications/{id}/income-proof` | `evidence:record` | `204`: `{"person_id"}`'s income is proved by documents. `404` if the person isn't on the application; `409 nothing_to_prove` if none of their income waits for proof |
| `POST /v1/magi/applications/{id}/status-check` | `evidence:record` | `{"asked", "confirmed", "without_ssn"}`: counts only ([below](#electronic-status-checks)). `409 refused` if the sources won't be asked. An optional `{"month"}` says which month it is for, as for `determine`: for the one that renews a period, it begins the renewal ([renewal.md](renewal.md#when-a-renewal-is-initiated)) |
| `POST /v1/magi/applications/{id}/status-proof` | `evidence:record` | `204`: `{"person_id"}`'s status is proved by documents. `404` if the person isn't on the application; `409 nothing_to_prove` if it is verified already |
| `POST /v1/magi/applications/{id}/community-engagement` | `evidence:record` | `204`: a person's community engagement for each month, and what excludes them ([community-engagement.md](community-engagement.md)). `404` if the person isn't on the application |
| `POST /v1/magi/applications/{id}/determine` | `determination:create` | `201`, `{"determinations": [...], "granted": [...]}`: one determination of `magi.application` for each person applying, the applicant first, and the eligibility they granted |

Each read is recorded in the audit log, one event per table with the columns it showed and never
a value. A MAGI application is shown in a person's case view ([case-view.md](case-view.md)) and in
the task queues ([task-queues.md](task-queues.md)), with `kind` `magi`.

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
| `ssn`, if given (never required; only someone applying would have to, 435.907(e)) | `PersonService.add_identifier`: encrypted, with a blind index. A number already on someone's record stays theirs | asked about by `income-check`, never read by the rules |
| `status_since`, `prior_status`, `military_connection`: only for someone who is not a citizen, and `prior_status` only for a permanent resident (else `422 answers_conflict`) | `StatusEvidence.record_immigration_status`, with `citizenship_status` | `magi.immigration_status` ([magi.md](magi.md#citizenship-and-immigration-status-43)) |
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

## Electronic income data

Issue #43. Code: `api/app/services/income_data.py`, `api/app/services/magi_verification.py`. Tests:
`api/tests/test_magi_income_data.py`. The rule that compares is in
[magi.md](magi.md#reasonable-compatibility-of-income-43).

- **Asking.** `income-check` asks the income data sources about everyone on the application with a
  Social Security number on record on the application date. Each answer is recorded as the
  registered fact `income_data` (`monthly_amount`, `asked_on`), valid from the application date,
  `verified`, with the source as its evidence source (`swica`, `work_number`). It sits beside the
  income reported and never replaces it, so nothing is counted twice. When nothing is found, the
  amount is `0` from `swica`, the State's own wage records. Asked again, the newer answer counts.
  The response gives counts only; revealing each number is audited, and the log names only the
  application.
- **The only source is synthetic.** `SyntheticIncomeData` answers from what a test or a demo put
  in it. It takes only synthetic numbers (area 9xx, group 01–49) and refuses to run in production
  (`409 refused`). Never add a client for a real source without a decision to. Federal tax
  information is never asked here: it could not be kept outside the `fti` schema.
- **Proving.** `income-proof` records that documents prove what a person reported (pay stubs for
  the last four weeks, an employer's letter: 210-RICR-30-00-5.12(A)). Each item of their income
  on the application date not proved yet is corrected to the same amounts, `verified` by
  `document`; the item before stays in the history. The same code proves income and resources
  on MSP, EAD and LTSS applications ([msp-application.md](msp-application.md#proof-of-income-and-resources)).
- **The day asked** is the day in Rhode Island, as the day of a decision is: at 8 p.m. in
  Providence it is already the next day in UTC, which would move the days to prove income, and the
  reasonable opportunity period, by one.
- **Explaining.** `income-explanation` records one of the reasonable explanations of
  210-RICR-30-00-5.10(B) as the registered fact `income_explanation`.
- **Deciding.** `determine` reads each person's latest `income_data` and `income_explanation` into
  `magi.application` (`income_data`, `income_data_source`, `explanation`, and the latest
  `asked_on` as `income_data_asked_on`). Income still not compatible waits 30 days from then for
  proof, showing `documents_due`, and is denied after them
  ([magi.md](magi.md#reasonable-compatibility-of-income-43)). Someone without a number
  isn't asked, so their household isn't compared and its income waits for proof.
- **Status** is checked separately ([below](#electronic-status-checks)).

## Electronic status checks

Issue #43. Code: `api/app/services/status_data.py`, `api/app/services/application_status.py`. Tests:
`api/tests/test_magi_immigration.py`. The rules are in
[magi.md](magi.md#citizenship-and-immigration-status-43).

- **Asking.** `status-check` asks SSA (for citizens and nationals) and SAVE through VLP (for
  everyone else) about each person whose status on the application date isn't verified and who
  has a Social Security number (42 CFR 435.956(a); 210-RICR-10-00-3 §3.7(G)). The response gives
  counts only, revealing each number is audited, and the log names only the application.
  - When the sources confirm the status said, the status record is corrected to `verified`, with
    `fdsh_ssa` or `fdsh_vlp` as its source and the date they give for it; the version before stays
    in the history.
  - Every check is recorded as the registered fact `status_check` (`asked_on`, `found`:
    `confirmed`, `not_confirmed` or `no_record`). A status that wasn't confirmed has its
    reasonable opportunity period counted from `asked_on`.
  - A status the sources contradict is never replaced: the worker resolves it with the person
    (prompt resolution, §3.7.1(A)(1)) and records what is right.
- **The only source is synthetic.** `SyntheticStatusData` answers by synthetic number only and
  refuses to run in production (`409 refused`). The real services are asked with a name, a birth
  date and a document number too; this stand-in needs only the number. Never add a client for a
  real source without a decision to.
- **Proving.** `status-proof` records that documents prove the status said (42 CFR 435.407;
  §3.7(G)(1)): the status is corrected to the same, `verified` by `document`.
