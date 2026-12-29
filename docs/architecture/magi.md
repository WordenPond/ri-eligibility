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

**Groups** ([210-RICR-30-00-1 §1.6](https://rules.sos.ri.gov/regulations/part/210-30-00-1), version effective 08/17/2025; earlier figures under **History** below)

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

**History (#98).** The rule runs from 01/01/2014. Its parameters keep each earlier figure, with
the version of the rule it comes from:

| Period | §1931 parents | Other parents and caretakers | Pregnant | Children | Adults |
|---|---|---|---|---|---|
| 01/01/2014 – 06/06/2018 | 116% | 133% | 253% | 261% | 133% |
| 06/07/2018 – 08/16/2025 | 116% | **136%** | 253% | 261% | 133% |
| from 08/17/2025 | 116% | 133% | 253% | 261% | 133% |

- **2014 to 2018:** [MCAR section 1301](https://rules.sos.ri.gov/regulations/part/210-XXX-XX-7565)
  covered §1931 families "up to 110%" and parents "from 110% to 133%" under the 1115 waiver. The
  State plan ([SPA 13-0018](https://www.medicaid.gov/State-resource-center/Medicaid-State-Plan-Amendments/Downloads/RI/RI-13-0018-MM1.pdf)
  page S25-2) sets the §1931 standard at 116%, the MAGI-converted figure; it is used because it
  favors the applicant.
- **The 136% period.** From the version of 06/07/2018 the rule said 141% with the disregard
  (136% before it), and the State applied it. In 2025 EOHHS said it had "incorrectly
  implemented" 136% without authority, and corrected it to 133% (R.I. Gen. Laws 40-8.4-4(b)).
  The figure as applied is kept (decision of 2026-12-17), so a replay or a retroactive month in
  that period gives what the rule then gave.
- **Continuous eligibility** for children is 12 months from 01/01/2024, when section 5112 of the
  Consolidated Appropriations Act, 2023 made it mandatory; no earlier version of
  210-RICR-30-00-5 adopted the option, so it is 0 before then.
- **Federal figures** go back as far: poverty guidelines from 2014 and IRS filing amounts from
  tax year 2014, with the personal exemption that counted until 2017. The 2016 poverty
  guidelines don't add a constant amount per person, which `first + additional × (n − 1)` can't
  express, so that year is the published table by size, `federal.fpl.by_size_annual` (sizes 1
  to 8, then a step for each person over 8; #284). `magi.poverty_guideline` uses the table in a
  year that has one (`ctx.parameter_if_any`) and the formula in every other year.

**Two conditions on parents (#97)** change no outcome in Rhode Island, so neither is a test:
- 435.119(c) keeps a parent out of the **adult group** unless their child has coverage
  ([SPA 13-0030](https://www.medicaid.gov/State-resource-center/Medicaid-State-Plan-Amendments/Downloads/RI/RI-13-0030-MM1.pdf)
  page S32). The other parents' standard is never below the adult standard, so any parent who
  qualifies as an adult is placed in the parents' group first and the condition never applies.
- §1.6(A)(1) asks that the dependent child be eligible for Medicaid. A parent's household at or
  below the parents' ceiling (138%, 141% from 2018 to 2025) puts a child in it far under the
  children's 266%.

## Medicaid or CHIP (#97)

Rule `magi.medicaid_or_chip`, in `api/app/rules/programs/magi/funding.py`. Golden cases are in
`api/golden/magi/funding.yaml`. It runs the coverage group, then says who pays (`funding`:
`title_xix` or `title_xxi`). Funding never changes what the person gets: Rhode Island covers
children above the Medicaid levels as a CHIP-funded expansion of Medicaid, and has a separate
CHIP only for the unborn child.

| Group | Medicaid (Title XIX) | CHIP (Title XXI) |
|---|---|---|
| Children | Up to the poverty-level limit for their age, or insured | Above it, up to 261% (266%), uninsured |
| Pregnant | At or below 190%, or insured | Above 190%, up to 253% (258%), uninsured |
| Parents, caretakers, adults | Always | Never |

**Poverty-level children** ([SPA 13-0018](https://www.medicaid.gov/State-resource-center/Medicaid-State-Plan-Amendments/Downloads/RI/RI-13-0018-MM1.pdf)
page S30, 42 CFR 435.118): infants under 1 up to 190%, children 1 to 5 up to 142%, 6 to 18 up to
133% (`magi.coverage.poverty_level_child_fpl_ratio`, `…_ages`). These are the
1902(a)(10)(A)(i)(IV), (VI) and (VII) groups, so they are also the children the 1115 waiver
leaves retroactive coverage to. A child found eligible through the tax family fallback is below
100% FPL, under every band.

**Two readings chosen (decisions of 2026-12-17), both `llm-draft`:**
- **Children: the 5% disregard is added to the band.** 435.603(d)(4) gives it only for the
  highest-standard group (here, the children's 261%), but neither the State plan nor the waiver
  says how a child is sorted into the poverty-level groups, and adding it favors the child, who
  then keeps retroactive coverage.
- **Pregnant: 190% is measured without the disregard, and is inclusive.** No Rhode Island source
  says which; the federal rule gives the disregard only for the highest group (253%). The State
  plan ("at or below 190%") and the waiver ("above 190 and up to 253 percent") include exactly
  190% in Medicaid; RICR §1.6(A)(2) says "under 190%". This decides funding only.

**Insurance** (`other_coverage`): a child or pregnant person with a group health plan or other
insurance can't be a targeted low-income child or pregnant woman (Social Security Act 2110(b)(1)(C),
2112), so their coverage is Medicaid-funded. Above the Medicaid level the answer is needed, and the
result is `unknown` without it.

**Status and funding:** children and pregnant people are covered whatever their immigration
status ([below](#citizenship-and-immigration-status-43)): CHIPRA 214 for lawfully residing ones,
the unborn-child option for other pregnant people, and state-funded coverage for other children.
Which of these funds someone is not decided yet.

## Citizenship and immigration status (#43)

Rule `magi.immigration_status`, in `api/app/rules/programs/magi/immigration.py`. Golden cases are
in `api/golden/magi/immigration.yaml`, and the figure is `magi.immigration.waiting_months` (60).
The relevant date is the benefit month. `magi.application` applies it to the person applying when
its input `immigration` is given. The service always gives it; snapshots from before it was read
replay as they were.

- **Children under 19 and pregnant people** are covered whatever their status
  (210-RICR-10-00-3 §3.7(C)-(E)): lawfully residing ones under CHIPRA 214, other pregnant people
  through the baby they carry, and other children by state-funded coverage. Nothing about their
  status is asked to be proved.
- **Anyone else** needs an eligible status. **Version 1** (months until September 2026) takes
  citizens, nationals and the qualified non-citizens of 8 U.S.C. 1641(b), (c), with COFA migrants.
  **Version 2** (from October 1, 2026, Social Security Act 1903(v)(5) as amended by P.L. 119-21
  §71109; RICR §3.7(A)) takes citizens and nationals, lawful permanent residents, Cuban and Haitian
  entrants and COFA migrants. Amerasians and American Indians born in Canada are admitted for
  permanent residence, so they count as permanent residents. Refugees, asylees and parolees who
  are not permanent residents fail with `MAGI-IMMIGRATION-STATUS`. Emergency Medicaid (§3.7(F))
  is not decided here.
- **The five-year wait** (8 U.S.C. 1613(a); RICR §3.7(B)) applies to permanent residents, and
  under version 1 also to parolees, conditional entrants and battered non-citizens. It is counted
  from `status_since` to the last day of the month, so the month in which the five years end is
  covered (the reading that favors the applicant). No wait applies to someone who held a
  refugee-like status before (refugee, asylee, withholding, trafficking victim, Iraqi or Afghan
  SIV, Cuban or Haitian entrant, Amerasian), nor to anyone with a `military_connection`. A
  shorter wait fails with `MAGI-FIVE-YEAR-WAIT`; without the date it stays open. So does a shorter
  wait when nobody said whether there is a military connection (`military_connection` empty): it
  would spare the wait, so it is asked for (`facts_needed`), never taken as a no (decision of
  2026-12-28). Once the five years are over nobody is asked. Stored determinations hold `true` or
  `false` and replay as they were, so this is a correction under the same versions
  ([rules.md](rules.md#versions-and-the-relevant-date)). Rows recorded before it hold `false`
  wherever nothing was said; they are evidence and keep it. Afghan and
  Ukrainian parolees, treated as refugees, are recorded as parolees and are not told apart yet.
- **Proof.** A status that would make someone eligible is asked to be proved, and it counts while
  that happens: temporary, provisional eligibility during the reasonable opportunity period
  (RICR §3.7.1(A)(2)(a)(1); 42 CFR 435.956(b), 435.911(c)). The decision then shows
  `reasonable_opportunity: true`. A status that isn't eligible is taken as said.
- **The end of the period** (`magi.reasonable_opportunity`, relevant date: the day of the
  decision; 42 CFR 435.956(b); RICR §3.7.1(A)(2)). When SSA or SAVE didn't confirm the status
  ([magi-application.md](magi-application.md#electronic-status-checks)), the period is counted
  from the day of that check (`checked_on`), taken as the date of the notice until Medicaid
  notices (#44) record it. It begins when the notice is received, presumed 5 days later, and
  lasts 90 days (`magi.immigration.reasonable_opportunity_days`, llm-draft). The decision shows
  `reasonable_opportunity_ends`. Decided after it, with the status still unproved, the status
  fails with `MAGI-STATUS-NOT-VERIFIED`. Coverage already granted isn't ended by that decision
  until Medicaid has notices of adverse action (#44); RICR §3.7.1(A)(2)(b)(3) ends it within
  30 days with one. Extensions (§3.7.1(A)(2)(b)(2)) are not modelled.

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
| 1/1/2014 – 12/31/2026 | 3 months (435.915(a)) | 3 months | none (1115 waiver) |
| from 1/1/2027 | 2 months (P.L. 119-21 §71112, 1902(a)(34)(B)) | 2 months | none |

**Sources and gaps**
- RI's [1115 approval](https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-appvl-11282025.pdf)
  (1/1/2026 – 12/31/2030) waives retroactive eligibility. The waiver does not apply to the
  1902(l)(4)(A) groups or to ABD people.
- Without the waiver, the statute would give expansion adults one month (1902(a)(34)(A)).
- **To confirm with the State:**
  - 210-RICR-30-00-1 §1.6(A) gives retroactive coverage only to pregnant people, "ninety (90)
    days" before the eligibility date. The waiver also requires it for poverty-level children,
    which the rule works out from the child's age and income (see **Medicaid or CHIP**).
  - RICR counts in days; the federal rule counts in months.
  - RICR doesn't yet reflect the 2027 change (#59).
- **Before 2026 (#98)** the figures are the same, from 01/01/2014: every version of the waiver
  since 2009 waived retroactive eligibility "except for individuals under section 1902(l)(4)(A)"
  ([2013–2018 waiver list](https://www.medicaid.gov/Medicaid-CHIP-Program-Information/By-Topics/Waivers/1115/downloads/ri/Comprehensive-Demonstration/ri-global-consumer-choice-compact-demo-appvl-04232014.pdf),
  item 5; the [2019–2024 list](https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comphnsve-dmnstrtn-aprvl.pdf)
  and the extensions into 2025). RI's own rules (MCAR 1309.07, then 210-RICR-30-00-1 §1.6(A))
  say MACC groups have none except pregnant people; the waiver's exception for poverty-level
  children is used because it is the federal authority and favors the child. Children above the
  poverty-level limits (CHIP-funded) have none, as the rules say. The COVID emergency changed
  nothing here.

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


## Reasonable compatibility of income (#43)

Code: `api/app/rules/programs/magi/verification.py`. Cases: `api/golden/magi/compatibility.yaml`,
and the last four of `application.yaml`. Figure: `magi.verification.compatibility_pct`.

`magi.income_compatibility` compares the household's monthly income as the application states it
with what electronic data sources found, against the monthly limit of the group decided
(42 CFR 435.952(c); 210-RICR-30-00-5.9):

| Said | Found | Result |
|---|---|---|
| at or below the limit | at or below it | compatible (§5.9(B)(1)) |
| above the limit | anything | the statement stands (§5.9(B)(2); 435.952(c)(1)) |
| at or below the limit | above it, by no more than 10% of what was found | compatible (§5.9(B)(3)) |
| at or below the limit | above it, by more | not compatible (`MAGI-INCOME-NOT-COMPATIBLE`) unless one of the reasonable explanations of §5.10(B) was given |

`magi.application` uses it only when the decision waits for proof (`pending_verification`) and
`income_data` covers everyone in the person's MAGI household. A person found to have no income is
`0`, and a person not asked about leaves the comparison out.
- **Compatible, or explained:** the income items said but not proved are taken as
  `reasonably_compatible`, and the group is decided again on them.
- **Not compatible:** the comparison is shown beside the decision, which stays pending. Proof of
  current income is then needed (§5.11). It denies nothing.

### Interpretations to confirm

| Question | Used | Instead of |
|---|---|---|
| A difference of exactly 10% | compatible: the table's "ten percent (10%) or less" | §5.9(B)(3)'s "less than ten percent" |
| 10% of what | of the income found, the larger base | of the income said |
| Said over the limit, found under it | the statement stands; §5.9(B) has no row for it | asking for proof |
| At the limit | under it, as the coverage groups count it | over it |

What electronic sources found, and the explanation given, are recorded on the application
([magi-application.md](magi-application.md#electronic-income-data)).

**Time to prove income** (`magi.income_reconciliation`, relevant date: the day of the decision;
42 CFR 435.952(c)(2)(ii); 210-RICR-30-00-5.11, 5.12). Income not compatible and not explained is
to be proved within `magi.verification.reconciliation_days` (30, llm-draft) of the day the data was
asked for (`income_data_asked_on`), which is when documents are asked for until Medicaid notices
(#44) record the request. `magi.application` shows the day as `documents_due`. Decided by then,
the application waits; decided after it with the income still unproved, it fails with
`MAGI-INCOME-NOT-VERIFIED`. Asking the sources again restarts the days, since what they found is
new. Coverage isn't given while it waits. §5.11(A)'s "Medicaid eligibility is only available
during the reconciliation period as specified" could be read as coverage during it, but a grant
can't be undone until there are notices of adverse action (#44); the reading that grants nothing
yet is used, for the State to confirm.
