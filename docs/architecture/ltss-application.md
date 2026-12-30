# Applying for long-term services and supports, and deciding it

Issue #231. Code: `api/app/schemas/ltss_application.py`, `api/app/services/ltss_applications.py`,
`api/app/routes/ltss_applications.py` and the rule `ltss.application`
(`api/app/rules/programs/ltss/eligibility.py`). Tests: `api/tests/test_ltss_applications.py`,
`api/tests/test_ltss_eligibility.py` and `api/golden/ltss/application.yaml`,
`otherwise_eligible.yaml`. The rules are described in [ltss.md](ltss.md).

It works as the Medicare Savings Program and EAD applications do
([msp-application.md](msp-application.md), [ead-application.md](ead-application.md)) and shares
their code (`SsiApplicationIn`, `SsiApplicationService`). Only what differs is here.

**A pass grants eligibility, not yet enrollment.** A decision that passes grants an `ltss`
segment until its renewal, replacing EAD from then on, as for MSP
([msp-application.md](msp-application.md#eligibility)). Its notice, with the patient share, is in
[medicaid-notice.md](medicaid-notice.md). A new applicant under 65 without Medicare is considered
for the MAGI adult group first, on their MAGI application ([below](#the-magi-adult-group-first)).
Citizenship and immigration status decide as in
[msp-application.md](msp-application.md#citizenship-and-immigration-status).

## The MAGI adult group first

Issue #42. For each month it looks at, `determine` takes the applicant's latest decision of
`magi.application` for that month ([magi-application.md](magi-application.md)), made by then, on
their record or a record merged into it. A worker who finds that the person on a MAGI application
is the LTSS applicant merges that record into the LTSS one. The decisions taken are in the input
as `magi` (month, `adult_group`, `proved`, `determination_id`), so a replay reproduces them, and
each one read is the input `magi_adult_group`, with the determination as its fact.

| The MAGI decision for the month | `magi_adult_group` | LTSS for a month that fails the SSI method | Patient share |
|---|---|---|---|
| None, or unknown | open | unknown | open |
| Passed, in the adult group | `true` | passes | `0` (§1.9(A)(2)(b)(1)) |
| Pending verification, in the adult group | `true`, not proved | pending verification | `0` |
| Pending verification, not in the adult group | open: left out | unknown | open |
| Passed outside the adult group, or failed | `false` | fails, with the SSI method's reasons | worked out |

Left out as well: a [demo](demo-mode.md) decision outside DEMO MODE, and one that used federal tax
information, which a decision on long-term care may not carry (#88). Months before the month of
application are decided by the SSI method whatever MAGI decided ([ltss.md](ltss.md)).

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/ltss/applications` | `person:write` | as for MSP |
| `POST /v1/ltss/applications/{id}/determine` | `determination:create` | as for MSP: one determination of `ltss.application`, for the applicant |
| `GET /v1/ltss/applications` | `person:read` | as for MSP (#48) |
| `GET /v1/ltss/applications/{id}` | `person:read` | as for MSP: the spouse is listed, not applying |
| `GET /v1/ltss/applications/{id}/determinations` | `determination:read` | as for MSP |
| `POST /v1/ltss/applications/{id}/income-proof` | `evidence:record` | as for MSP ([proof](msp-application.md#proof-of-income-and-resources), #43) |
| `POST /v1/ltss/applications/{id}/resource-proof` | `evidence:record` | as for MSP |
| `POST /v1/ltss/applications/{id}/asset-check` | `evidence:record` | as for MSP ([asset checks](msp-application.md#electronic-asset-checks), #43) |
| `POST /v1/ltss/applications/{id}/income-check` | `evidence:record` | as for MSP ([income checks](msp-application.md#electronic-income-checks), #43) |

`determine` takes an optional `{"month": "2026-12-01"}`; without it, the month of application. A
month before it is decided only if the application asked for it. Each endpoint decides, lists
and reads only its own applications; another id is `404`.

## What the application holds

- **People:** the applicant, who applies, and their spouse if they have one, who doesn't
  (`answers_conflict` otherwise). The spouse is the community spouse wherever they live, so no
  living group is formed: only the spouse relationship.
- **`setting`:** `nursing_facility`, `icf_idd`, `long_term_hospital` or `home_and_community`.
- **`level_of_care`:** what the State's assessment found (`level`, `assessed_by`, `assessed_on`),
  or `null` if it hasn't yet. BHDDH assesses the ICF/IID level, EOHHS the others. Kept in the
  registered fact `level_of_care`, as reported, so not verified.
- **`medicare`:** the applicant's Part A (`premium_free`, `bought`, `none`) and Part B. Parts held
  become `medicare_entitlement` rows; having neither is kept in `ltss_answers`.
- **`income` and `resources`** as for MSP. Only the applicant's income counts; the spouse's is
  recorded for the patient share. The couple's resources count together, with the community
  spouse's allowance.
- **`medical_expenses`:** allowable medical expenses a month, for a spend-down: a `medical`
  expense, `0` if none.
- **`transfers`:** assets the applicant or the spouse (`by`) gave away or sold: the day, the equity
  value, what was received and given back, and the exemption, if one was found. Each becomes the
  registered fact `asset_transfer` of the person who made it, valid from that day.
- **`retroactive_from`:** the first day of the first month before the month of application to
  cover, if asked.
- **`share`:** what the patient share needs, or `null`, and then the share is left open:
  - `ssi_1619b` and `dependent_family` (yes or no). With dependent family the share stays open:
    an application can't record family members yet.
  - `living` (`own`, `anothers`, `assisted_living`) and `double_room`, for care at home only.
  - `facility` (`name`, `admitted_on`), for care in an institution: an `institutional_stay`.
  - `expenses`: monthly costs of the applicant's or the spouse's home (rent, mortgage, property
    tax, insurance, condominium fees, utilities), and the applicant's health insurance premiums
    and co-payments. Each is a monthly `expense` of whoever pays it. The spouse's utilities
    bring the utility standard.
  - `spousal_allowance_ordered`, with a spouse; `special` (guardianship, legal fees, therapeutic
    employment, ordered payments); `home` (`return_certified`, `someone_at_home`), for a single
    person in an institution, whose home costs are their own home expenses.

  The answers go in `ltss_answers` version 2.

## What is read

As for MSP, with: the applicant's age on the last day of each month, from the birth date; the
latest `level_of_care`; Medicare; the applicant's monthly medical expenses; the transfers of both
spouses; and the setting and `retroactive_from` from `ltss_answers`. For the share: the answers,
the monthly costs, the stay and, for care at home, the day of the decision as the day eligibility
is determined. A cost on record that isn't monthly is refused with `409 expense_not_monthly`,
never turned into a month by a guess. The values shown are `countable_income`, `penalty_end`,
`patient_share`, `medical_expenses_carried_forward` and, for an earlier month,
`months_before_application`.

## The worker's screens

Issue #48. The pages of the Medicare Savings Programs
([msp-application.md](msp-application.md#the-workers-screens)) with the program `ltss`:
`/ltss/apply`, `/ltss/applications` and `/ltss/applications/{id}`. Their words are under `ltss`
in `frontend/src/i18n/locales/{en,es}.json`; what the form adds is in
`frontend/src/ssi/LtssSections.tsx`. What differs:

- The spouse is asked about wherever they live, and never whether they apply.
- After the applicant: their Part A and Part B, which may be left open; where they will get care;
  and whether the State has assessed the level of care, and what it found. Who assessed it follows
  from the level, since BHDDH assesses the ICF/IID level and EOHHS the others, so it isn't asked.
- After resources: medical expenses a month (`0` if none); assets given away or sold, with an
  exemption only if one was found; the first month before the application to cover, if asked;
  and whether to enter the patient share's answers now. Without them the share is left open. With
  them: 1619(b) and dependent family; where someone at home lives, and a double room in assisted
  living; the facility and the day admitted, both or neither, for care in an institution; monthly
  costs, where health insurance is only the applicant's; an allowance ordered for the spouse;
  special needs; and, for a single person in an institution, their home, both answers or neither.
- A decision is told apart from an EAD one, which shares its program, by its rule
  (`ltss.application`). Its view shows the patient share and the medical expenses carried forward,
  and, after a penalty for transferred assets, the day long-term care can be paid from:
  `penalty_end` is that first day ([ltss.md](ltss.md)). A `409 expense_not_monthly` is said in
  words.
- What a decision grants is named `ltss`, "Medicaid long-term services and supports".
