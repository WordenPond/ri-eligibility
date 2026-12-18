# MAGI Medicaid rules

Phase 3. Code: `api/app/rules/programs/magi/`. Cases: `api/golden/magi/`. Figures:
`api/params/magi/`.

## Household composition (#28)

`magi.household` builds **one applicant's** household under 42 CFR 435.603(f) and counts its
family size under 435.603(b). Each member of a family is evaluated separately, and their
households can differ.

| Situation | Paragraph | Household |
|---|---|---|
| Expects to file, and nobody expects to claim them | (f)(1) | The taxpayer and everyone they expect to claim. On a joint return both spouses claim the dependents, whichever is named as claiming them (#42) |
| Expects to be claimed | (f)(2) | The claiming taxpayer's household, including that taxpayer's spouse at home |
| Claimed, but not as a spouse or child (for example a parent) | (f)(2)(i) → (f)(3) | Non-filer rules |
| A child living with both parents, who won't file jointly | (f)(2)(ii) → (f)(3) | Non-filer rules |
| A child claimed by the non-custodial parent | (f)(2)(iii) → (f)(3) | Non-filer rules |
| Neither files nor is claimed | (f)(3) | The person, plus these if living with them: spouse; children under the age limit; and, for a child, parents and siblings under the age limit |
| Married and living together | (f)(4) | Always in each other's household |
| A claim that can't be established | (f)(5) | Counts only as (f)(3) would |

**Family size.** A pregnant woman counts as herself plus the children she expects. For other
members of her household, the State's election applies.

**Input.** `HouseholdFacts` holds the people, with expected filing and claims for the current
tax year, the relationships (spouse; parent, covering natural, adopted and step; sibling,
including half and step), and who lives together. Siblings are also inferred from a shared
parent.

**When facts are missing,** the rule is `unknown` and `facts_needed` lists what to ask, for
example "age of kid" or "whether adult expects to file taxes".

### Rhode Island's elections

Both are confirmed on the approved State Plan Amendment pages:
[RI SPA 13-0020](https://www.medicaid.gov/State-resource-center/Medicaid-State-Plan-Amendments/Downloads/RI/RI-13-0020-MM3.pdf),
page S10, effective 1 January 2014.

| Option | RI's election | Parameter |
|---|---|---|
| 435.603(f)(3)(iv) age for children | Age 19. The full-time-student extension to 21 is not elected. | `magi.household.child_age_limit` |
| 435.603(b) pregnant woman in another's household | Herself plus expected children. 210-RICR-30-00-5.4(A)(2)(d) says the same. | `magi.household.pregnant_woman_in_others_household` |

The same page also elects:
- **cash support** from a claiming taxpayer counts for (f)(2)(i) dependents, under 435.603(d)(3);
- **current monthly income** for current beneficiaries.

Both belong to MAGI income (#29).

### An interpretation to confirm

Under (f)(5), when a claim can't be reasonably established, the person claimed is treated as not
claimed for their own household too. The regulation speaks only of the taxpayer's household.
This is recorded in the code and is part of the `llm-draft` review.

## Household income (#29)

Rules `magi.household_income` and `magi.poverty_guideline`, in
`api/app/rules/programs/magi/income.py`. Golden cases are in `api/golden/magi/income.yaml`.

**Input**
- The household facts from #28.
- Each member's income items, as **current monthly** amounts (435.603(h)(1); RI also uses
  current monthly income for beneficiaries, SPA 13-0020 S10).
- Optionally, per person, what decides whether they must file a tax return.

**Pay for another period (#94).** An income item gives either a `monthly_amount`, or an `amount`
with its `frequency` (`hourly` with `hours_per_week`, `weekly`, `biweekly`, `semimonthly`,
`monthly`). The rule makes it monthly with `magi.income.pay_periods_per_year`: the amount times the
pay periods in a year, divided by 12; an hourly rate times the hours a week, weekly. Nothing is
rounded before the comparison, and the trace keeps both the amount as said and the monthly figure.

No Rhode Island Medicaid source gives a method (RICR Part 30-00-5 asks for "current monthly
income" and says no more). Exact arithmetic (52/12 = 4.3333…) was chosen on 2026-12-17: it is the
factor of RI's own DHS child care rule (218-RICR-20-00-4.6, "4.3333 weeks per month") and of CMS's
income frequency table (weekly ×52, every two weeks ×26, twice a month ×24). SNAP's 4.3 and 2.15
(7 CFR 273.10(c)(2)) are a SNAP rule. The figure is `llm-draft`; if the State gives its RIBridges
method, add it as the next value.

**What counts (435.603(e))**
`magi.income.treatment` maps each `IncomeKind` to one of:
- `counted`;
- `excluded`;
- `month_received` (lump sums count only in the month received);
- `state_option` (cash support from the person claiming a dependent).

MAGI follows 26 USC 36B(d)(2)(B): AGI plus untaxed foreign earned income, tax-exempt interest
and the untaxed part of Social Security. So SSI, TANF, child support, workers' compensation,
veterans' benefits and post-2018 alimony are excluded, and all Social Security is counted.

**Whose income counts (435.603(d)(2), (d)(3))**
- A **child in a parent's household** has their income left out unless they are expected to be
  required to file. Such a child is either under the age limit, or claimed by a parent in the
  household. An adult who takes in their own parent is not one.
- The same applies to a **tax dependent who is not a spouse or child**, in the household of the
  taxpayer who claims them.
- **Who must file** comes from IRS Publication 501, with `federal.irs.filing_requirement` by tax
  year:
  - Table 2 for someone claimed as a dependent;
  - Table 1 (single filer) for anyone else, since nobody is the dependent of someone who need not
    file;
  - married people need `required_to_file` recorded directly;
  - when it can't be told, the rule is `unknown` and asks for it.
- **Cash support (d)(3):** RI elected to count cash support from the claiming taxpayer
  (`magi.income.count_claimant_cash_support`). It counts in the dependent's own household only.
  RI defines no "nominal" amount, so the income item should hold only support above a nominal
  amount.

**Comparison**
- `magi.poverty_guideline` uses the guideline **in effect when the applicant applies**
  (210-RICR-30-00-5.6(B)(4)), so it reads the application date, not the benefit month.
- The rule gives `household_income`, `annual_fpl`, `monthly_fpl` (for display),
  `percent_fpl` (rounded down to the cent), `disregard_amount` and
  `percent_fpl_after_disregard`, plus `income_explained`, one line per item.
- The 5% disregard (435.603(d)(4)) is only reported here. The coverage-group rules (#30) apply
  it, because it may be used only for the group with the highest income standard.

**Verification**
Income items carry their source and verification status, and unverified income makes the result
`pending_verification`. RI's reasonable-compatibility test (210-RICR-30-00-5.9(B), 10%) belongs
to the verification workflow (#43). The research is posted there.

**Fallback below 100% FPL (#95)**
See "Tax family fallback" below.

## Coverage groups (#30)

Rule `magi.coverage_group`, in `api/app/rules/programs/magi/coverage.py`. Golden cases are in
`api/golden/magi/coverage.yaml`.

**Input:** the household-income facts from #29, plus:
- whether the applicant is entitled to or enrolled for Medicare;
- whether they are a caretaker relative other than a parent.

Age and pregnancy come from the household facts.

**Groups** ([210-RICR-30-00-1 §1.6](https://rules.sos.ri.gov/regulations/part/210-30-00-1), version effective 08/17/2025)

| Group | Who | Threshold | Ceiling with disregard |
|---|---|---|---|
| `child` | Under 19 | 261% | 266% |
| `pregnant` | Pregnant (any age) | 253% | 258% |
| `parent_caretaker_1931` | Parent or caretaker relative of a dependent child living with them, or their spouse (435.110(b)) | 116% | 121% |
| `other_parent_caretaker` | Same | 133% | 138% |
| `expansion_adult` | 19 to 64, not pregnant, no Medicare (435.119(b)) | 133% | 138% |

A **dependent child** is under 18, or under 19 while in school full-time (§1.3(A)(3)).

**The 5% disregard** (435.603(d)(4)) is added only to the highest standard among the groups the
person could be in. Groups still undecided count as possible, so a decision never rests on a
disregard the person might not get. Limits are compared exactly (income × 12 against the
annual guideline × ratio). `disregard_applied` says whether the person needed it.

**Placement**
The person is placed in the first group they qualify for, in this order: children, pregnant,
§1931 parents, other parents, adults. The mandatory groups (435.118, 435.116, 435.110) come before
the adult group, because 435.119(b)(4) excludes people eligible for mandatory coverage.

If an earlier group is undecided, the group can't be told yet, and the result is `unknown`. The
order among the mandatory groups is an interpretation for the State to confirm.

**Continuous eligibility**
Children placed in `child` get `continuous_eligibility_months` (12,
[210-RICR-30-00-5.13(C)](https://rules.sos.ri.gov/regulations/part/210-30-00-5)). The exceptions,
including turning 19, are applied by renewals and changes (#45).

**Reason codes**
- `MAGI-NO-GROUP`: in no group.
- `MAGI-INCOME-OVER`: in at least one group, but over every applicable limit.

**Not yet**
- Medicaid vs CHIP funding, and two conditions on parents (#97).
- Thresholds before 08/17/2025 (#98).

## Retroactive coverage (#31)

Rule `magi.retroactive_month`, in `api/app/rules/programs/magi/retroactive.py`. Golden cases are in
`api/golden/magi/retroactive.yaml`.

**Each retroactive month is decided on its own.** Evaluate the rule once per month, with
`benefit_month` set to that month and `application_date` set to the application. The person must:
- have been eligible in that month, on that month's facts (the coverage-group rule runs for the
  month);
- have received covered services in the period (435.915(a)(1)).

How far back coverage can reach depends on the group the person was in then. It's read from
`magi.retroactive.months_by_group` on the **application date**:

| Applications | Pregnant | Child in a 1902(l)(4)(A) group | Parents, caretakers, expansion adults |
|---|---|---|---|
| 1/1/2026 – 12/31/2026 | 3 months (435.915(a)) | 3 months | none (1115 waiver) |
| from 1/1/2027 | 2 months (P.L. 119-21 §71112, 1902(a)(34)(B)) | 2 months | none |

**Sources and gaps**
- RI's [1115 approval](https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-appvl-11282025.pdf)
  (1/1/2026 – 12/31/2030) waives retroactive eligibility. The waiver does not apply to the
  1902(l)(4)(A) groups or to ABD people.
- Without the waiver, the statute would give expansion adults one month (1902(a)(34)(A)).
- **To confirm with the State:**
  - 210-RICR-30-00-1 §1.6(A) gives retroactive coverage only to pregnant people, "ninety (90)
    days" before the eligibility date. The waiver also requires it for poverty-level children.
    Which RI children are in those groups is #97. Until then the rule asks for
    `poverty_level_child` and is `unknown` without it.
  - RICR counts in days; the federal rule counts in months.
  - RICR doesn't yet reflect the 2027 change (#59).
- Values before 2026 are #98.

**Reason codes**
- `MAGI-RETRO-NOT-AVAILABLE`: the group has no retroactive coverage.
- `MAGI-RETRO-TOO-EARLY`: the month is further back than the group can reach.
- `MAGI-RETRO-NO-SERVICES`: no covered services were received in the period.

The coverage-group reason codes appear when the person wasn't eligible that month.

## Tax family fallback (#95)

Rule `magi.tax_household_income`, in `api/app/rules/programs/magi/tax_household.py`, applied by
`magi.coverage_group`. Golden cases are in `api/golden/magi/tax_household.yaml`.

**When it applies:** income fails every group the person could be in. Then 42 CFR 435.603(i)
uses the household income of their **tax family** under
[26 CFR 1.36B-1(e)](https://www.ecfr.gov/current/title-26/chapter-I/subchapter-A/part-1/section-1.36B-1),
if it is below 100% FPL.

**The tax family** (1.36B-1(d)(2)) is:
- the person filing the return the applicant is on (the applicant, or whoever claims them);
- a spouse filing jointly with that person;
- everyone either of them claims.

**Its income** is what the filers have, plus that of other family members who must file. It uses
the same income treatment and filing thresholds as #29, but cash support from a claimant isn't
counted, since for tax purposes it's a gift.

**The test**
- Income must be strictly below the guideline for the tax family's size (the guideline in effect
  on the application date, as for MAGI).
- Every RI threshold is at least 116%, so passing it meets the income test of every group the
  person is in.
- The result sets `tax_family_fallback: true` and `disregard_applied: false`.

**Typical cases**
- A married person filing separately, whose spouse's income makes the MAGI household too
  rich.
- A child claimed by the parent they don't live with.

**Interpretations to confirm**
- Using current monthly amounts rather than annual tax-year income, consistent with
  435.603(h).
- Using the Medicaid poverty guideline rather than the one 1.36B-1(h) defines for tax credits.

