# Applying for a Medicare Savings Program, and deciding it

Issue #231. Code: `api/app/schemas/msp_application.py`, `api/app/services/msp_applications.py`,
`api/app/routes/msp_applications.py` and the rule `msp.application`
(`api/app/rules/programs/msp/application.py`). What it shares with the EAD application
([ead-application.md](ead-application.md)) is `SsiApplicationIn`, `SsiApplicationService`
(`api/app/services/ssi_applications.py`) and `api/app/rules/programs/abd/reported.py`. Tests: `api/tests/test_msp_applications.py` and
`api/golden/msp/application.yaml`. The rules are described in [msp.md](msp.md).

A worker records an application. Its facts become self-attested evidence, written in one
transaction as for SNAP ([snap-application.md](snap-application.md)). Then the worker asks for a
decision on a month. Each request records new determinations and never changes one.

**A pass is not yet enrollment.**
- Nobody is made eligible: no eligibility segment is granted.
- There is no notice (#44); `GET /v1/determinations/{id}/notice` answers 409 `not_a_snap_decision`.
- Citizenship and immigration status are recorded but not tested yet.
- Whether someone could get full Medicaid instead, which QI and QDWI need, is left unknown until
  the ABD rule decides it (#231).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/msp/applications` | `person:write` | `201`, the application id and a person id for each `ref`. A retry with the same `submission_key` returns the one recorded, with `200`; the same key with other answers is `409 submission_changed` |
| `POST /v1/msp/applications/{id}/determine` | `determination:create` | `201`, `{"determinations": [...]}`, one for each person applying, the applicant first, each shaped like `GET /v1/determinations/{id}` |

`determine` takes an optional body, `{"month": "2026-12-01"}`: the first day of the month to
decide. Without it, the month of application. QMB starts the month after the application, so a
worker usually asks for that month too. It answers 409, and records nothing, with:
- `parameters_not_reviewed`: unless in [DEMO MODE](demo-mode.md)
- `rules_not_in_force`: applications before 2026-06-19
- `person_merged`

## What the application holds

- **People:** the applicant, and their spouse if they live together (`spouse`), applying or not.
  Nobody else. `spouse: null` says there is no such spouse.
- **Medicare, for each person:**
  - `part_a`: `premium_free`, `bought` or `none`
  - `part_b`
  - `part_b_immunosuppressive_only`
  - `may_buy_part_a_after_work` (only without Part A)

  Parts held become `medicare_entitlement` rows. The rest goes in the registered fact
  `msp_answers` ([fact-types.md](fact-types.md)), with `applying`: no Medicare record can say
  that someone has no Part A.
- **Income:** gross, an amount and how often, with `hours_per_week` for hourly pay and
  `business_expenses` for self-employment. **Refused for now**, rather than guessed at:
  - pay by the day and one-time payments
  - lump sums
  - rent received, whose expenses aren't on record
  - foster care payments
- **Resources:** the value after debts, owned by one person or by both spouses (half each).
- **Extra Help:** `extra_help_filed_on` and `objected_to_msp_application`, about the applicant
  (Social Security Act 1935(a)(4)).

Any answer that is left out stays open, and the decision asks for it.

## What is read

- **Evidence:** what was true on the application date, or on the first day of a later month
  decided, as known when the request began. A month before the application is decided on the
  facts at application.
- **Spouses:** both spouses applying are each decided on their own Medicare, with their incomes
  and resources counted together. A spouse at home who isn't applying is deemed (QI, QDWI) and
  is not decided. A spouse who no longer shares the applicant's living group is neither.
- **Ages** come from the birth date; **blindness and disability** from the disability evidence.
- **People are called by their person id.** The log has only the application and determination
  ids.

## Turning income into a month

`msp.application`, like `abd.ead_application`, turns each reported income into a month's income
by the SSI method, which
counts income in the month it is received (20 CFR 416.1111(a), 416.1123(a)). Evidence keeps no
pay dates, so `abd.income.paydays` gives the fewest payments a month can have:

| Paid | A month counts |
|---|---|
| weekly | four payments |
| hourly | the hours of a week × 4 |
| biweekly, semimonthly | two |
| quarterly, twice a year, yearly | the payment ÷ 3, 6 or 12 |

Cents are rounded down, and self-employment is net of business expenses. Counting the fewest
paydays favors the applicant. The State should confirm it (#233). The result goes to
`msp.coverage_month`, and the groups it finds are shown as `values`: `msp_group`,
`eligible_groups` and `undecided_groups`.
