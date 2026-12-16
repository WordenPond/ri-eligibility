# SSI method: in-kind support and maintenance, and deeming

Research for #199, as of 2026-12-15. It covers how Rhode Island's community Medicaid (EAD,
medically needy, and the Medicare Savings Programs) values free or subsidized shelter (in-kind
support and maintenance, ISM), and how it counts the income of a spouse or parent who isn't
applying (deeming). Where Rhode Island's text and the federal SSI rules differ, it notes which is
less restrictive. Rhode Island isn't a 209(b) State, so it may not be more restrictive than SSI
(42 CFR 435.601(b)), and the project takes the reading that favors the applicant.

Sources, read on 2026-12-15:
- Final rules effective 2024-09-30:
  - 89 FR 21199 (Mar. 27, 2024), omitting food
  - 89 FR 25507 (Apr. 11, 2024), rental subsidy
  - 89 FR 28622 (Apr. 19, 2024), public assistance household
  - SSA, *Spotlight on Living Arrangements Regulatory Changes*, 2026 edition
    (https://www.ssa.gov/ssi/spotlights/spot-living-arrangements-reg.htm, seen in search results
    only)
- 20 CFR 416.1130–416.1148 (ISM) and 416.1160–416.1169 (deeming), eCFR version of 2026-12-01.
- 210-RICR-40-00-3 §3.4.7 (in-kind income), amended 2026-03-19.
- 210-RICR-40-05-1 §§1.11.3–1.11.7 (financial responsibility unit and deeming), effective
  2026-10-21.
- SSA, *Cost-of-Living Increase and Other Determinations for 2026*, 90 FR (Nov. 3, 2025), FR Doc.
  2025-19763: federal benefit rate (FBR) $994 individual, $1,491 couple, for 2026.

## 1. In-kind support and maintenance

### Rhode Island's text is older than the 2024 federal changes

210-RICR-40-00-3 §3.4.7 still describes the pre-2024 SSI rule:
- ISM is **food or shelter**.
- **Living in the household of another** for a whole month, without an ownership interest or
  paying a fair share of expenses:
  - all meals **and** shelter are provided → one-third of the FBR counts, without the $20
    exclusion, and no other ISM counts (VTR)
  - food **or** shelter → presumed maximum value (PMV) = one-third of the FBR plus $20, unless the
    person shows it is worth less
- **In one's own household**, food and/or shelter received → the PMV rule.
- **An assistance household** (everyone in it receives assistance based on need) → no ISM.

Three federal final rules, all effective **2024-09-30**, changed SSI:

| Change | Federal rule | Effect |
|---|---|---|
| **Food is no longer ISM** | 89 FR 21199 (Mar. 27, 2024); 416.1130(b) now counts shelter only | Only shelter (room, rent, mortgage, property tax, heat, gas, electricity, water, sewer, garbage) counts |
| **Rent at or above the PMV is a business arrangement** | 89 FR 25507 (Apr. 11, 2024), nationwide from 2024-09-30 (it had applied in 7 States); 416.1130(b)(1) | No ISM when required rent ≥ PMV; when less, ISM is the shortfall up to the PMV or market rent, whichever is less |
| **Public assistance household** | 89 FR 28622 (Apr. 19, 2024); 416.1142 | One other member, not everyone, receiving assistance (now including SNAP) is enough: no ISM from inside the household |

The one-third reduction (VTR) still needs **all meals** from others in the household, but the
amount counted is for shelter: one-third of the FBR, all or nothing, without exclusions
(416.1131). Without all meals, shelter is valued under the PMV rule (416.1141(a)).

SSA's 2026 *Spotlight on Living Arrangements* puts the business-arrangement test as rent at least
"the lesser of the PMV or the current market rental value". The eCFR says rent at least the PMV,
and otherwise ISM is the shortfall up to the PMV or market rent, whichever is less. Rent at or
above market rent therefore gives no ISM either way, and the two agree.

**Each federal change is less restrictive than Rhode Island's text,** so the federal rules apply
(42 CFR 435.601(b)). They also favor the applicant.

### 2026 figures

| Figure | Individual | Couple | Source |
|---|---|---|---|
| FBR | $994 | $1,491 | 90 FR, Nov. 3, 2025 |
| VTR (one-third of FBR) | $331.33 | $497.00 | 416.1131; 416.1147(a) |
| PMV (one-third of FBR + $20) | $351.33 | $517.00 | 416.1140(a)(1); 416.1147(c) |

One-third of $994 is $331.333…; SSA rounds the VTR and PMV to the cent (POMS SI 00835.300
`[unverified]`, ssa.gov refuses automated fetches). Rounding down favors the applicant.

### What the rule needs to know

- Whether the person lives in **another person's household** (416.1132), meaning none of these
  hold:
  - the person (or spouse, or anyone whose income is deemed to them) owns the home or has a life
    estate
  - is liable for part of the rent
  - pays at least a pro rata share of household operating expenses (416.1133)
  - lives in a noninstitutional care situation (416.1143)
  - lives in a public assistance household (416.1142)
- Whether others in the household provide **all meals**.
- What the person **pays** for shelter, the **required rent**, and the **current market value**,
  or what someone else pays (for the PMV rebuttal, 416.1140(a)(2)).
- Shelter paid by **someone outside the household** is valued under the PMV rule even in a
  public assistance household (416.1142(b)).
- Shelter provided by a person whose income is deemed to the applicant (spouse, parent) is not
  ISM (416.1148(b)(1)), and the VTR doesn't apply in their household (416.1148(a)).
- **Earned in-kind income** (shelter or food instead of wages) counts at current market value as
  earned income (RICR §3.4.7(A)(1); 416.1110). It isn't ISM.

Institutions (416.1144, 416.1145) belong with LTSS (#41) and aren't needed for community cases.

## 2. Deeming

Rhode Island deems income from a spouse or parent who lives with the applicant and isn't applying
(210-RICR-40-05-1 §1.11.5). Income is never deemed from a child, sibling, stepparent, grandparent
or relative caretaker (§1.11.5(E)). Sponsor deeming for non-citizens is in 210-RICR-10-00-3 and
isn't covered here.

### Spouse to spouse (§1.11.5(C); 416.1163)

1. Start with the non-applicant spouse's income, without the items 416.1161(a) excludes:
   - public income-maintenance payments
   - court-ordered support paid out
   - ISM
   - infrequent or irregular income
   - tax refunds
   - income set aside under a PASS
   - and others
2. Subtract an allocation for each ineligible child at home, from unearned income first, then
   earned (416.1163(b)). The allocation is the **deeming standard** (couple FBR − individual FBR =
   **$497** in 2026) less the child's own income. There is no allocation for a child who receives
   public income maintenance.
3. If what remains is **at most the deeming standard**, nothing is deemed. The applicant's own
   income is compared with the limit for one.
4. Otherwise the two are treated as a couple. Their earned and unearned incomes are combined, the
   exclusions are applied once, and the result is compared with the limit for **two**
   (§1.11.5(C)(1)(d): "the Medicaid eligibility group income limit for the family size involved").

**Judgement call:** at step 3 the federal rule compares the spouse's income **before** the $20,
$65 and one-half (416.1163(d)). Rhode Island's §1.11.5(C)(1)(c)–(d) subtracts "exclusions and
disregards that apply when calculating countable income for the applicant spouse" first, then
compares. Applying the $20, $65 and half before the comparison means less deeming, which favors
the applicant. Rhode Island's text supports it, so it is the reading to use, citing both.

**For the Medicare Savings Programs** (210-RICR-40-05-1 §1.7.2): QMB and SLMB say "Deeming rules
do not apply", but QI says "Deeming applies". QDWI is silent; deeming follows the general rule
of §1.11.5.

### Parent to child (§1.11.5(D); 416.1165)

This applies to a child under 18, not emancipated, living with a biological or adoptive parent. A
father not married to the mother counts only if paternity is established. It doesn't apply to a
child in State foster care or adoption subsidy, or one seeking Katie Beckett.

1. The parents' income, with the 416.1161(a) exclusions but **not** the $20, $65 and one-half.
2. Allocations for ineligible children: the deeming standard each, less their own income. None
   for children on SSI or RI Works.
3. Those allocations come off unearned income, then earned.
4. Then $20 from unearned income (the rest from earned), $65 and one-half of earned income.
5. Subtract the parents' living allowance: the individual FBR ($994) for one parent, the couple
   FBR ($1,491) for two. None for a parent receiving public income maintenance (416.1165(d)).
6. What remains is the child's unearned income. If more than one child applies, it is divided
   equally.

Rhode Island notes that SSI-method children are mostly medically needy (§3.3.3(A)(4) of
40-00-3), because children under 19 are usually in MAGI groups.

### Resources

Resource deeming (§1.11.7) follows the same people:
- **Spouse:** all the couple's resources against the couple's limit, whether or not the spouse
  applies.
- **Parent to child:** the parents' countable resources over their own limit are deemed,
  shared equally among the eligible children.

Implemented in `abd.countable_resources` (#201).

## 3. What the rules need from evidence

- **Living arrangement for the month:**
  - own household / another's household / public assistance household / noninstitutional care
  - owns or rents, and liable for rent or not
  - pro rata share paid
  - all meals provided
  - shelter paid by someone outside the household, and how much
  - required rent; market rent
- **Non-applicant spouse or parent at home:** their income by kind; court-ordered support they
  pay; whether they receive public income maintenance; paternity for an unmarried father.
- **Ineligible children at home:** their own income; whether they receive SSI, RI Works or other
  public income maintenance.

The household graph has relationships and who lives together. Income and expenses are in
financial evidence. The living-arrangement facts above are new and would be a registered fact
type.

## 4. Slices for #199 (both done)

1. **ISM** in `abd.countable_income`: the VTR and PMV rules on shelter only, the business
   arrangement, the public assistance household, and the rebuttal. It needs an
   `abd.income.federal_benefit_rate` parameter (2026: $994 / $1,491). Replaces the "can't value
   in-kind yet" answer.
2. **Spouse deeming**, then **parent-to-child deeming**: the steps above, with the judgement call
   on spouse deeming. The coverage rules then compare a deemed couple's income with the limit for
   two. This lets QI and QDWI decide with a spouse at home (#206).

Open points:
- **The `[unverified]` VTR/PMV rounding.** POMS SI 00835.300 can't be fetched. The rule rounds
  down, which favors the applicant.
- **Whether Rhode Island means to keep counting food.** Its text predates 2024, but it may not be
  more restrictive than SSI, so the federal rule applies either way. Worth telling EOHHS when
  #53 and the other open questions go to them.
