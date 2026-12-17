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
[medicaid-notice.md](medicaid-notice.md). The MAGI
adult group, which a new applicant under 65 without Medicare is considered for first, isn't
decided yet (#42): for them a failure is unknown, never a denial, and the patient share is left open.
Citizenship and immigration status are recorded but not tested.

## Endpoints

| Endpoint | Permission | Returns |
|---|---|---|
| `POST /v1/ltss/applications` | `person:write` | as for MSP |
| `POST /v1/ltss/applications/{id}/determine` | `determination:create` | as for MSP: one determination of `ltss.application`, for the applicant |

`determine` takes an optional `{"month": "2026-12-01"}`; without it, the month of application. A
month before it is decided only if the application asked for it. Each endpoint decides only its
own applications; another id is `404`.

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
