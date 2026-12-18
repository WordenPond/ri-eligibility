# Long-term services and supports: income, transfers and the patient share

Issue #41. Code: `api/app/rules/programs/ltss/`. Cases: `api/golden/ltss/`. Resources, with the
community spouse's resource allowance and the home equity limit, are in [abd.md](abd.md)
(`standard: ltss`).

Every figure is a dated, cited parameter, all `llm-draft` until a person reviews them. Where a
source is unclear or two sources differ, the rules use the reading that favors the person and
cite both. The questions for the State are in #222.

## Settings

`CareSetting`: `nursing_facility`, `icf_idd`, `long_term_hospital` (health institutions, each with
its private-pay cost in 210-RICR-50-00-2 §2.7) and `home_and_community` (HCBS), which is compared
with a nursing facility.

## Income: `ltss.income` (benefit month)

The applicant's own income, by the SSI method (`abd.countable_income`), with no deeming from a
community spouse (1924(b)(1)).

| Way in | Test | Source |
|---|---|---|
| Special income | countable income ≤ `ltss.special_income_limit_fbr` × the SSI rate for one (300%: $2,982 in 2026) | 1902(a)(10)(A)(ii)(V); 42 CFR 435.236; 50-00-1 §1.9 |
| Medically needy, in a health institution | `spend_down` = countable income − the medically needy income limit for one − `ltss.private_pay_cost` for the setting, met by `medical_expenses` | 50-00-2 §§2.5–2.7; 40-00-3 §3.2.8(A)(8) |

Someone at home over the special income limit fails here and is assessed for community
medically needy coverage (#39). Reason code: `LTSS-INCOME-OVER`.

## Transfers of assets: `ltss.transfer_penalty` (application date)

1917(c); 50-00-6 §§6.6–6.6.2, 6.12.

- **Look-back:** `ltss.look_back_months` (60) before the application date, and any time after.
- **Not penalized** (`exemption`): the home to a spouse, a child under 21, a blind or disabled
  child, a sibling with an equity interest, or a caregiver child; anything to a spouse or a blind
  or disabled child; a trust for someone disabled under 65; a transfer meant for fair value or
  shown to be for another purpose (1917(c)(2)).
- **Uncompensated value:** equity value less what was received and what was given back, all
  transfers added together.
- **Penalty:** whole months of `ltss.transfer_penalty_divisor` (monthly), then whole days of the
  daily figure for what is left. Until 2026-07-27 the divisor was the private-pay rate of the
  setting ($10,190 / $335 for a nursing facility, $22,350 / $735 for an ICF/I-DD); since then
  $12,106 / $398 for every setting.
- **Start:** the later of `otherwise_eligible_from` and the first day of the month of the first
  transfer (§6.6.1(E)(3)(b)), and after any penalty still running (`earlier_penalty_end`,
  §6.6.1(E)(4)). `penalty_end` is the first day services can be paid.
- **A spouse who becomes eligible too** (`spouse_eligible_from`, §6.6.1(E)(2)): half the whole
  period from its start (`full_penalty_end` is the unshared end), but never ending before the
  spouse became eligible. What is left of a spouse's half when they die is the worker's to add.
- **Undue hardship** found by the State (`undue_hardship`) waives it.
- Reason code: `LTSS-TRANSFER-PENALTY`.

## The patient share: `ltss.patient_share` (month of service)

1902(q), 1924(d); 42 CFR 435.725, 435.726; 50-00-8. Gross income, less what is excluded (a
veteran's reduced pension up to $90, SSI kept for a short stay, a State supplement), less, in
order:

1. **Personal needs** (`ltss.personal_needs_allowance`): $75 in an institution, or nothing more
   for a veteran who keeps the $90 pension instead. At home, `ltss.hcbs_maintenance_fbr` × the
   SSI rate ($2,982 in 2026), plus the State's own allowance ($39.92 in their own household,
   $51.92 in another's) when income less exclusions is at or below that.
   - **Assisted living** (`hcbs_household: assisted_living`, `ltss.assisted_living`): the SSI
     rate plus $332 ($120 personal needs included) at or below 300%; above it 300% of the rate,
     85% of that in a `double_room` (`ltss.assisted_living_double_room`).
   - **I/DD programs:** earnings up to 300% of the SSI rate besides (`idd_earnings`).
   - **A hearing's increase** at home, up to the minimum monthly maintenance needs allowance
     (`hearing_increase`).
   - **Additions** (`special`, `ltss.special_allowances`, §8.6(A)(2)): in an institution, $85 and
     half of net therapeutic earnings, up to $400; anywhere, guardianship expenses and legal fees
     up to $125 each, a guardian ad litem up to $250, a legal fee to obtain income up to a third
     of the settlement, and taxes or support a court or taxing authority orders paid.
2. **Spousal allowance:** the minimum monthly maintenance needs allowance, plus shelter costs
   (and the SNAP standard utility allowance if the spouse pays utilities) above the housing
   standard, at most the maximum; less the spouse's gross income; or an ordered amount if more.
3. **Family allowance:** with a spouse at home, (minimum allowance − the member's income) ÷
   `ltss.family_allowance_divisor` (3) for each member; without one, the medically needy income
   limit for the family (the person counted only at home) less the family's income.
4. **Health coverage costs** and **medical expenses** still owed, with `medical_carried_over`
   from earlier months; what the month can't absorb is `medical_expenses_carried_forward`
   (§8.7(A)(6)).
5. **Home maintenance** for a single person in an institution, certified likely to return, with
   no one left at home, for `ltss.home_maintenance_months` (6): the costs, up to
   `ltss.home_maintenance_fpl` × the poverty guideline for one, monthly.

Children under 19 and people with SSI 1619(b) status (`exemption`) pay nothing (§8.3).

**When it is owed** (`timing`, §8.9(A)(1)): `monthly_share` is the month's amount; `patient_share`
is what is owed for the month of service: nothing before the month of application, nothing at
home until the month after `determined_on`, nothing in an institution before the month of
`admitted_on`, and a month cut short prorated by `days_of_care` (rounded down to the cent). The
first-month reduction (§8.9(A)(1)(c)) is the State's discretion and isn't applied.

The rule establishes each allowance and `patient_share` (never below zero); it decides nothing.

## Eligibility: `ltss.otherwise_eligible` and `ltss.application` (#231)

`api/app/rules/programs/ltss/eligibility.py`. Cases: `api/golden/ltss/otherwise_eligible.yaml`,
`application.yaml`. An application is decided from the evidence as in
[ltss-application.md](ltss-application.md).

**`ltss.otherwise_eligible`** decides a month (`benefit_month`), transfers aside
(210-RICR-50-00-1 §§1.7 to 1.9):
- **Need:** the State's assessment found a level of care that fits the setting
  (`LTSS-NO-LEVEL-OF-CARE`). Nursing facility care, and care at home in its place, need `high`
  or `highest` (§1.9(A)(2)(b)(4)); an intermediate care facility `icf_iid` (BHDDH); a long-term
  hospital `long_term_hospital`. `preventive` is never enough. Without an assessment the outcome
  is unknown. The assessment is the established need of §1.7(A)(2)(a)(3), so no stay is
  required.
- **SSI recipients:** the level of care is enough; income and resources aren't looked at again
  (§1.9(A)(1)(b), (c)).
- **Everyone else:** `ltss.income` and `abd.countable_resources` with `standard: ltss`.
- **MAGI first:** a new applicant under 65 without Medicare is first considered for the MAGI
  adult group (§1.9(A)(2)(c)(1)), which has no resource test. `magi.application` decides that
  group; its decision for the month is the input `magi_adult_group` (#42):
  - in the adult group, the month passes on the level of care alone;
  - found outside it, the SSI method decides, and failing it is a denial;
  - with no MAGI decision for the month, failing the SSI method is unknown, never a denial. So
    is an applicant under 65 whose Medicare is unknown, or whose age is unknown without
    Medicare; 65 or older, or Medicare, settles it.

  A MAGI decision pending verification that placed them in the adult group makes the month
  pending too. A month **before the month of application** is decided by the SSI method alone,
  since the MAGI groups have no retroactive coverage (§1.9(A)(2)(c)(1), (d)): the input
  `month_before_application`.

**`ltss.application`** takes the application as reported (income by the SSI method, as in
`abd.reported`) and decides a month given the application date:
- **Months before the application** are covered only from `retroactive_from`, the first month
  the applicant asked for, and at most `ltss.retroactive_months` back (`LTSS-NOT-THIS-MONTH`).
- **Age** is on the last day of each month, from the birth date.
- **Transfers:** the penalty (`ltss.transfer_penalty`) starts on the first day of the earliest
  month, from `retroactive_from` or the month of application, that passes
  `ltss.otherwise_eligible`, pending verification included. If a month before it is unknown,
  the start is unknown too. A month passes when the penalty has ended by its last day
  (`LTSS-IN-PENALTY`, with `LTSS-TRANSFER-PENALTY`). Its values are `countable_income`,
  `penalty_end` and, for an earlier month, `months_before_application`.
- **The patient share** (`ltss.patient_share`, built by `share_facts.py`), for a month that is
  covered, is shown beside the decision and never changes it. The month decided is its month of
  service. Medical expenses the income left can't absorb carry forward from the month of
  application. It is left open:
  - for an applicant under 65 without Medicare, until the MAGI adult group is decided. In that
    group the share is `0`: the post-eligibility treatment of income doesn't apply
    (§1.9(A)(2)(b)(1));
  - when the application reports dependent family, whom it can't record yet;
  - in an institution, without the day of admission.

  Income is the month's gross income by the SSI method. The exclusions of 50-00-8 §8.5(B)(5),
  (8), (9) (a veteran's reduced pension, SSI kept for a short stay, a State supplement) need
  facts an application doesn't hold, so none is taken. A month of admission after its first day
  is prorated from the day of admission; the months of a stay count from the month of admission.

## Judgement calls (#222)

| Question | Used | Instead of |
|---|---|---|
| Look-back anchor | the application date (50-00-6 §6.5(B)) | the first day of its month (§6.6(B)) |
| Part of a day left over | dropped: less than $398 is no penalty | rounded up |
| Medically needy boundary | at or below the cost of care (50-00-2 §2.5(A)) | below (50-00-1 §1.9(B)(5)) |
| Nursing facility private-pay cost from 2026-07-27 (#54) | $12,106 (50-00-6 §6.6.1(D)(2)) | $10,190 (50-00-2 §2.7, August 2023) |
| Family allowance with a spouse | ⅓ × (minimum − income) (1924(d)(1)(C)) | ⅓ × minimum − income (50-00-8 §8.6(D)(1)) |
| Family allowances and the maximum | not limited (1924) | counted toward the maximum (§8.6(D)) |
| Income for the State's HCBS allowance | less the exclusions of §8.5(B) | gross |
| Personal needs allowance of $75 | from 2023-07-01 (FY2024 budget) | from the emergency rule, 2023-07-29 |
| Splitting a penalty with a spouse | half the whole period | half of what is left |
| Start with several transfers | the month of the first (§6.6.1(E)(3)(b)) | of the last |
| Therapeutic employment | $85 + half of all net earnings, as written | half of what is over $85 |
| Assisted living above 300% | 300% of the SSI rate, nothing more | plus the $120 |
| A month of care cut short | prorated by days | the whole month's share |
| Months before the application | 3 calendar months (40-05-3 §3.2(A)), 2 from 2027 | 90 days before the eligibility date (50-00-1 §1.9(A)(3)(d)) |
| When the penalty starts, on an application | the first month that passes every other test, from the first month asked for | a date the worker records |
| Under 65 without Medicare, failing the SSI method | unknown until the MAGI adult group is decided | a denial |
| A MAGI decision pending verification | counts only if it placed them in the adult group, and the month is pending too | waiting for its proof |
| In a MAGI group other than the adult group (a pregnant applicant) | the SSI method decides, with the share (§1.9(A)(2)(c)(1) names the adult group) | no share in any MAGI group |
| Retroactive months for someone under 65 | the SSI method for those months only; the MAGI adult group first from the month of application | the SSI method for the whole application (§1.9(A)(2)(c)(1) can be read so) |

## Limits of the data

- The SNAP utility allowance is in the store from 2026-10-01 only: an earlier month where the
  spouse pays utilities raises a missing parameter.
- The medically needy income limit is in the store from 2026-01-01 (the regulation's 2026
  table), so `ltss.income` and `ltss.patient_share` start then.
