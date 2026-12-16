# Long-term services and supports: income, transfers and the patient share

Issue #41. Code: `api/app/rules/programs/ltss/`. Cases: `api/golden/ltss/`. Resources, with the
community spouse's resource allowance and the home equity limit, are in [abd.md](abd.md)
(`standard: ltss`).

Every figure is a dated, cited parameter, all `llm-draft` until a person reviews them. Where a
source is unclear or two sources differ, the rules use the reading that favors the person and
cite both. The questions for the State are in #222; what isn't covered yet is in #223.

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
- **Start:** the later of `otherwise_eligible_from` and the first day of the month of the last
  transfer. `penalty_end` is the first day services can be paid.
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
2. **Spousal allowance:** the minimum monthly maintenance needs allowance, plus shelter costs
   (and the SNAP standard utility allowance if the spouse pays utilities) above the housing
   standard, at most the maximum; less the spouse's gross income; or an ordered amount if more.
3. **Family allowance:** with a spouse at home, (minimum allowance − the member's income) ÷
   `ltss.family_allowance_divisor` (3) for each member; without one, the medically needy income
   limit for the family (the person counted only at home) less the family's income.
4. **Health coverage costs** and **medical expenses** still owed.
5. **Home maintenance** for a single person in an institution, certified likely to return, with
   no one left at home, for `ltss.home_maintenance_months` (6): the costs, up to
   `ltss.home_maintenance_fpl` × the poverty guideline for one, monthly.

The rule establishes each allowance and `patient_share` (never below zero); it decides nothing.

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

## Limits of the data

- The SNAP utility allowance is in the store from 2026-10-01 only: an earlier month where the
  spouse pays utilities raises a missing parameter.
- The medically needy income limit is in the store from 2026-01-01 (the regulation's 2026
  table), so `ltss.income` and `ltss.patient_share` start then.
