# Deciding a SNAP application

Issue #113. Code: `api/app/services/snap_determinations.py` (reads the evidence),
`api/app/rules/programs/snap/eligibility.py` and `reported.py` (the rules),
`api/app/routes/snap_applications.py`, `api/app/schemas/determination.py`, migration `0014`.
Tests: `api/tests/test_snap_determinations.py`, `test_snap_eligibility.py`,
`test_snap_reported.py` and `api/golden/snap/`.

A worker asks for a decision on an application. The service reads the evidence, runs the rule
`snap.eligibility` ([snap.md](snap.md)) and records the result
([determinations.md](determinations.md)). Once more facts are known the worker asks again: each
request records a new determination, and none is ever changed.

**A pass is not yet a full certification decision.** No rule here checks, or asks about:
- State residency (7 CFR 273.3, RICR §1.4.1);
- the applicant's identity (273.2(f)(1)(vii), RICR §1.6.7(A));
- the interview (273.2(e), RICR §1.3.4);
- members on strike (273.1(e), RICR §1.4.4);
- the income and resources of a permanent resident's sponsor (273.4(c), RICR §1.5.8);
- benefits cut by a sanction in another program, such as RI Works (273.11(j), RICR §1.5.9).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/snap/applications/{application_id}/determine` | `determination:create` | `201` and the determination |
| `GET /v1/determinations/{determination_id}` | `determination:read` | The same, as recorded |

Only eligibility workers and supervisors hold these permissions. An unknown id is a 404.

`determine` answers **409 when nothing can be decided**, and then nothing is recorded. The error
has the shape of a validation error: `{"detail": [{"type", "loc", "msg"}]}`.

| `type` | Meaning |
|---|---|
| `parameters_not_reviewed` | A figure the decision needs is an `llm-draft` no person has approved. **This is the answer everywhere but in the tests today,** because every SNAP figure is a draft (see [parameters.md](parameters.md)) |
| `rules_not_in_force` | There are no SNAP rules here for the month of application. They start with November 2026 |
| `person_merged` | The record of someone on the application was merged into another |
| `already_being_decided` | Another request is deciding it right now. Try again |

### The response

```json
{
  "determination_id": "…", "application_id": "…", "created_at": "…",
  "program": "snap", "rule_id": "snap.eligibility", "rule_version": 1,
  "dates": {"application_date": "2026-11-04", "benefit_month": "2026-11-01", "…": null},
  "outcome": "pass",
  "reason_codes": [],
  "values": {"monthly_allotment": "668", "certification_end": "2027-10-31", "…": "…"},
  "facts_needed": [],
  "facts_to_verify": [],
  "trace": {"…": "the explanation tree, see rules.md"}
}
```

| `outcome` | Meaning |
|---|---|
| `pass` | Eligible. Each member who can take part has an eligibility segment from the application date through `certification_end` |
| `fail` | Denied, for `reason_codes` |
| `unknown` | `facts_needed` lists what nobody has answered. No figure is given, because it could turn out wrong |
| `pending_verification` | Everything is answered, but `facts_to_verify` has to be verified. With `monthly_allotment`, the household would get that amount. Without it, what was reported is over a limit. Nobody is eligible yet |

**`values`** holds what the rule concluded. Amounts are strings, and dates are `YYYY-MM-DD`.

| Value | When | Meaning |
|---|---|---|
| `household` | Once known | Everyone who buys and prepares food together, by person id |
| `expedited`, `benefits_due_by` | Once known, unless denied | Expedited service, from what was reported |
| `member_roles` | Not `unknown` | Each one's part: `member` takes part; the income of `excluded_full` counts in full, and of `excluded_prorate` less a share; `nonmember` is a student who doesn't count |
| `ineligible_members` | Not `unknown` | Who can't take part, with the reason codes |
| `snap_household_size`, `gross_income`, `net_income` | Not `unknown`, once worked out | The eligible members only; monthly amounts |
| `monthly_allotment`, `initial_month_allotment`, `issued_with_next_month` | Eligible, also provisionally | The benefit, and the prorated first month |
| `certification_type`, `certification_months`, `certification_start`, `certification_end` | The same | The period; `certification_end` is its last day |
| `reporting`, `interim_report_month`, `report_income_over` | The same | What the household has to report |

**Reason codes.** `reason_codes` says why the household was denied: `SNAP-GROSS-OVER`,
`SNAP-NET-OVER`, `SNAP-RESOURCES-OVER`, `SNAP-NO-BENEFIT`, `SNAP-HH-RESIDENCE`,
`SNAP-HH-BOARDER` or `SNAP-HH-NO-ELIGIBLE-MEMBER`. `ineligible_members` says why a person can't
take part, whatever the outcome: `SNAP-DISQ-IPV`, `SNAP-DISQ-WORK`, `SNAP-DISQ-FLEEING`,
`SNAP-DISQ-FELONY`, `SNAP-SSN-REFUSED`, `SNAP-STATUS-INELIGIBLE`, `SNAP-LPR-NO-CONDITION`,
`SNAP-ABAWD-TIME-LIMIT` or `SNAP-STUDENT-INELIGIBLE`.

## Facts still needed

`facts_needed` and `facts_to_verify` are lists of `{fact, person, fact_id}`.
- **`fact`** is one of the names in `api/app/rules/programs/snap/facts.py`. The list is closed, and
  a test checks that nothing else is reported.
- **`person`** is null for a fact about the household, or about something that can have several
  owners.
- **`fact_id`** is the evidence to verify or complete. It is null when nothing is on record.

**A missing answer is never a "no".** It also never falls back on a default of the rule. Only
facts that could change the result are asked for, so they can come in rounds. Who is in the
household and each member's birth date come first, and the rest after that. An answer can raise
another question: someone in college is asked about work-study, for example. Nothing more is asked
about someone who is already known not to be able to take part.

### Where each one is recorded

No endpoint records these yet. They go through the evidence services, with a date valid on the
application date, or the determination won't see them. To verify a fact, `correct` it with a
verified provenance.

| Fact | Recorded as |
|---|---|
| `birth_date` | The person's demographics |
| `living_arrangement` | The home residence's `living_arrangement` or a stay in a facility. For a kind of place that may or may not be an institution, `snap_living_situation.place` |
| `arrangement`, `pays_reasonable_board` | `snap_living_situation` |
| `disqualifications` | `snap_disqualification`; an empty list means checked and not disqualified |
| `ssn` | The number, as an encrypted identifier; or `ssn_status` |
| `immigration_status`, `work_quarters` | `immigration_status` |
| `qualified_since` | The grant date on `immigration_status`, or `immigration_history` |
| `earlier_statuses`, `exempt_groups`, `military_connection`, `lawfully_residing_on_august_22_1996` | `immigration_history` |
| `disability_benefit`, `reported_disabled` | `disability_benefit`; `none` means asked and receives none |
| `disability_finding`, `receives_ssi` | The `disability` or SSI `income` row, verified |
| `enrolled_half_time`, `in_school_half_time`, `in_school_or_training_half_time`, `work_study`, `on_the_job_training`, `training_program_placement`, `adequate_child_care` | `student_status` (version 2) |
| `weekly_work_hours`, `hours_per_week` | Hours on the income or its job, or `snap_work_status.weekly_hours` |
| `unfit`, `pregnant`, `indian`, `waived_area`, `workfare`, `work_program_hours`, `complying_with_tanf_work`, `cares_for_incapacitated`, `unemployment_compensation`, `treatment_program`, `countable_months_used`, `worked_80_hours_in_30_days`, `lost_regaining_work` | `snap_work_status`. `pregnancy` counts too |
| `tanf_funded_service`, `migrant_or_seasonal_farmworker`, `destitute_migrant`, `average_expenses` | `snap_household`, about the applicant |
| `energy_assistance_received` | `energy_assistance`, about the applicant |
| `income`, `expense`, `resource`, `resource_ownership` | The row itself, verified |
| `business_expenses` | The income row |
| `weekly_earnings`, `monthly_amount`, `utility_kind`, `medical_expense_is_for` | Correct the row: a monthly amount, the kind of bill, whose bill it is |
| `resource_use` | Nowhere yet. See the limits below |

**Sensitive places and programs are never named.** `exempt_facility` covers treatment centers,
shelters and group homes, and `other_exemption` covers treatment programs, without saying which.
When someone is staying in such a place, the determination asks about it without naming the kind.

## What is read

- **Facts true on the application date, as known now.** "Now" is when the transaction began, and it
  is stored as `evidence_as_of`. A change that starts later is for a later determination.
- **The latest answer counts** when the same registered fact was recorded more than once. Every
  disability benefit counts.
- **Placeholders are not answers.** A `military_connection` of `false` reaches the rule as
  unknown (see [snap-application.md](snap-application.md)). Two placeholders about resources do
  count as they stand: nothing owed, and full access. So **whoever verifies a resource has to
  confirm what is owed on it and whether the owner can get at it**.
- **People are called by their person id,** in the input and the trace alike. No name, Social
  Security number or client `ref` is copied, only whether a number is on record.
- **Federal tax information is never read** (#88).
- **One decision at a time.** A second request for the same application is refused instead of
  waiting, because recorded time is when a transaction began.

**Audit.** The determination is recorded as about everyone on the application, with the classes
`pii` and `phi`. Both endpoints record a disclosure. `determine` does so before its commit, so
nothing is saved if that fails. The log has only the application and determination ids.

## Interpretations to confirm

The sources leave these open, or the rules go a step beyond their words. A policy reviewer should
confirm each one.

| Question | What the rules do | Sources |
|---|---|---|
| Do resources need proof before certification? | Yes, every resource that counts | RICR §1.5.5(C)(1) names documents as the primary source. 273.2(f)(2) asks for proof only of what is questionable |
| Whose disqualification records are checked? | Every household member's, children included | 273.16(i)(4)(i). States may exempt minors |
| When several reasons bar a person, which one decides how their income counts? | The first known, in the order disqualified, immigration status, SSN, time limit, student. The others aren't asked about | 273.11(c) and (d) say how each counts, not which comes first |
| How is the income of several ineligible members shared? | Divided among everyone, and the shares of **all** of them are left out | 273.11(c)(2)(ii), RICR §1.5.6(A)(1)(a). Wisconsin and Santa Clara County publish [worked](https://www.emhandbooks.wisconsin.gov/fsh/policy_files/4/47/4.7.5.htm) [examples](https://stgenssa.sccgov.org/debs/program_handbooks/calfresh/assets/CalFresh/ExcludedNHMembers/Examples.htm) |
| May excluding a member raise the allotment? | **Not applied.** RICR says no household's may be increased this way | RICR §1.5.6(A)(1)(c), for any excluded member. 273.11(c)(1)(ii)(D) has it only for those whose income counts in full |
| Which disqualifications keep the household from being categorically eligible? | Any member's, but over a work requirement only the head of household's | 273.2(j)(2)(vii)(A), (C), (D). RICR §1.5.1(G) leaves out fleeing felons and felons not complying with their sentence |
| Who is the head of household? | The applicant | RICR §1.2.7 and 273.1(d) let a family choose a parent, or else name the main earner. It matters for work registration at 16 and 17, and for the row above |
| Does Rhode Island have areas where the time limit is waived? | Asked for each person it matters to | No source found |
| Where does another household member live when nobody has said? | With the applicant. Someone recorded in an institution is in nobody's household, and their income doesn't count | 273.1(b)(7)(vi), 273.11(d)(1), RICR §1.2.8(A) |

## Limits

- **After a pass:** a later determination that fails, or in which a member can no longer take part,
  does not end eligibility granted before. That needs a notice of adverse action (273.13).
- **Expedited service** is only screened. Benefits before verification (273.2(i)(4)) aren't
  implemented, so an expedited household still waits for `facts_to_verify`.
- **Resources that depend on their use** (other property, trusts, annuities, an extra vehicle) can't
  be described yet. They keep the result `unknown` when they could put the household over the
  limit, unless it has been authorized a TANF-funded service.
- **Rental income** always asks for `business_expenses`, because the database keeps those for
  self-employment only.
- **Farm losses** are not offset against other income, and General Public Assistance is not an
  income kind of its own.
- **Replay** notices a changed rule, but not a changed helper function the rules call. The trace
  is still compared in full.
