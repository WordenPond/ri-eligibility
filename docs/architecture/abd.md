# Medicaid for elders and adults with disabilities: the SSI method

Phase 5, #38. Code: `api/app/rules/programs/abd/`. Cases: `api/golden/abd/`. Figures:
`api/params/abd/`.

Medicaid for elders and adults with disabilities (EAD), medically needy and long-term services
use the financial method of SSI (42 CFR 435.601; 210-RICR-40-00-3 section 3.2), not MAGI. Rhode
Island isn't a 209(b) State, so its method may be less restrictive than SSI's but never more
(42 CFR 435.601(b), (d)).

## Countable income (#38)

`abd.countable_income` counts one month's income of an applicant, or of a couple who both apply.
It establishes figures and decides nothing: a coverage group's rule compares them with its limit.

**Kinds of income.** `abd.income.treatment` says how each kind of income is treated:

| Treatment | Kinds | Source |
|---|---|---|
| Earned | wages, tips, net self-employment, foreign earnings | 20 CFR 416.1110 |
| Unearned, general exclusion applies | Social Security, pensions, unemployment, support, alimony, net rent, gifts | 416.1121 |
| Based on need, no general exclusion | SSI, RI Works | 416.1124(c)(12); RICR §3.4.4(A)(15) |
| Counted only in the month received | lump sums | 416.1123(a) |
| Not counted | interest, dividends, capital gains, scholarships for school, protected tribal income | 416.1103(c), 416.1124(c)(3), (22) |
| The item has to say whether it is based on need | VA benefits, other untaxed income | 416.1124(c)(12) |
| Valued from `shelter` (below) | in-kind support and maintenance | 416.1130–416.1148 |

**Exclusions, in order** (`abd.income.exclusions`, `abd.income.earned_share_excluded`):

1. Income received infrequently or irregularly, if that quarter's total is at most $30 earned or
   $60 unearned. Over that, all of it counts. The State's text says "less than"; the federal "the
   first $30" decides, because the State may not be more restrictive.
2. The $20 general exclusion, from unearned income other than income based on need, and what is
   left of it from earned income.
3. $65 of earned income, then one half of the rest. Countable earned income is rounded to the
   cent, half up.

A couple who both apply get each exclusion once, on their combined income (RICR §3.4.2(A)(2)(b),
§3.4.3(A)(1)). Unused earned income exclusions never reduce unearned income, and nothing goes
below zero.

**Exclusions that depend on the person** (`person_facts`, #199), in the federal order
(416.1112(c)):

1. **The student earned income exclusion** comes after infrequent income: up to
   `abd.income.student_exclusion` a month ($2,410 in 2026), and up to $9,730 for the year
   counting earlier months.
2. Then the $20 that is left and the $65.
3. **Impairment-related work expenses** of a disabled person who isn't blind come off before the
   half.
4. **A blind person's work expenses** come off after the half.
5. **Earned income set aside under a plan to achieve self-support** comes off last. Unearned
   income set aside under the plan comes off after the $20.

Work expenses and the plan need the person to be under 65, or to have had SSI as a blind or
disabled person the month before turning 65.

**A child** keeps a third of child support from an absent parent (416.1124(c)(11)), the third
rounded up to the cent.

| Question | Used | Instead of |
|---|---|---|
| Student exclusion | any student under 22, or a blind or disabled person regularly attending school at any age (RICR §§3.2.8(A)(6), 3.4.3(A)(6)) | under 22 only (416.1112(c)(3)) |
| The plan after 65 | blind or disabled with SSI the month before 65 (416.1112(c)(9)) | blind only (RICR §3.4.2(A)(3)) |

**In-kind support and maintenance** (`shelter`, #199; research in
[06-ssi-in-kind-and-deeming.md](../research/06-ssi-in-kind-and-deeming.md)). It is shelter only,
valued with `abd.income.federal_benefit_rate` ($994, couple $1,491 in 2026):

| Living arrangement | Counted |
|---|---|
| Another's household, shelter and **all meals** from it | one third of the rate ($331.33), no exclusion, nothing else (416.1131) |
| Another's household, shelter without all meals | the presumed maximum value, one third plus $20 ($351.33), or less if shown: market rent, less rent required. Rent at or above it is a business arrangement and counts nothing (416.1130(b)(1), 416.1140) |
| Own household | what others pay toward shelter, up to the presumed maximum value (416.1141(b)) |
| Someone else in the household on public assistance, SNAP included | only what someone outside pays, up to the presumed maximum value (416.1142) |

A couple who both apply use the couple's rate (416.1147). One third of the rate is rounded down to
the cent.

| Question | Used | Instead of |
|---|---|---|
| Food | not income, from 2024-09-30 (89 FR 21199) | food or shelter (RICR §3.4.7) |
| Rent below market but at least the presumed value | a business arrangement (89 FR 25507) | in-kind support up to market rent |
| Public assistance household | one other member on assistance, SNAP included (89 FR 28622) | everyone on assistance (RICR §3.4.7(A)(2)(a)) |

Rhode Island's §3.4.7 predates these federal changes, which are less restrictive, so they apply
(42 CFR 435.601(b)). They also favor the applicant.

**Deeming** (210-RICR-40-05-1 §1.11.5; 20 CFR 416.1160–416.1165; research in
[06-ssi-in-kind-and-deeming.md](../research/06-ssi-in-kind-and-deeming.md)). The spouse or
parents at home who aren't applying are named in `ineligible_spouse` or `ineligible_parents`,
with their income in `income`. The other children at home who aren't applying are in
`ineligible_children`, with their own income. The **deeming standard** is the couple's federal
benefit rate less the individual's ($497 in 2026).

- **Never deemed** (416.1161(a)): income based on need (SSI, RI Works, VA based on need),
  in-kind support and maintenance, income received infrequently or irregularly, a lump sum of
  another month, and what is not income for the applicant either. Court-ordered support the
  spouse or parents pay (`deemor_support_paid`) comes off, from unearned income first.
- **Allowances**: the deeming standard for each other child, less the child's own income, from
  unearned income first.
- **From a spouse**: if what is left, after the $20, $65 and half, is at most the deeming
  standard, nothing is deemed. Otherwise the spouse's income (after the allowances, before the
  exclusions) is added to the applicant's, the exclusions apply once, and `family_size` is 2.
- **From parents to a child under 18**: after the allowances, the $20, $65 and half, the
  parents keep the individual's rate ($994) or, for two parents, the couple's ($1,491). What is
  left is the child's unearned income, shared equally among `children_sharing_deemed_income`,
  and the child's own exclusions apply.

| Question | Used | Instead of |
|---|---|---|
| When the spouse's income is compared with the standard | after the $20, $65 and half (RICR §1.11.5(C)(1)(c)–(d)) | before them (416.1163(d)) |
| A child on public assistance, in deeming from a spouse | still has an allowance (RICR §1.11.5(C)(1)(a): every dependent child) | none (416.1163(b)) |
| A parent on public assistance | keeps the parents' allowance (RICR §1.11.5(D)(2)(e) makes no exception) | none (416.1165(d)) |
| Infrequent or irregular income of a spouse or parent | never deemed, all of it (416.1161(a)(14)) | deemed above $30 or $60 a quarter |
| A share of a parent's income | rounded down to the cent | — |

**Sponsor deeming** (`sponsor`; 8 U.S.C. 1631; 210-RICR-10-00-3 §3.8; 416.1166a): for a lawful
permanent resident whose sponsor signed an affidavit of support. The sponsor's and the sponsor's
spouse's monthly income, less the individual's benefit rate for the sponsor and half of it for
each dependent, is the applicant's unearned income. It stops with
`abd.income.sponsor_deeming_quarters` (40) quarters of work, during a waiver for battery or
cruelty or for indigence, and when the sponsor is the spouse or parent already deemed. The State
deems gross income without the allowances; SSI's allowances are less restrictive and are used.
The State deems no sponsor's resources.

**Values.** `countable_unearned`, `countable_earned`, `countable_income`, `income_explained` (each
item and what happened to it), or `facts_needed` with the outcome unknown.

## Resources (#38)

`abd.countable_resources` decides the resource test for community Medicaid, for EAD or the
medically needy (and, with their own limits in `msp.resource_limits`, the Medicare Savings
Programs), for one applicant or a couple who both apply. It passes when countable resources
are at or below the limit (`abd.resources.limits`), and fails with `ABD-RES-OVER` otherwise.

**When the sources differ, the applicant is favored.** Rhode Island may be less restrictive than
SSI, never more (42 CFR 435.601(b)). Where the State's text and the federal text differ, or the
State's text can be read two ways, the rule uses the reading that helps the applicant, and cites
both:

| Question | Used | Instead of |
|---|---|---|
| EAD limit (#53, settled) | $4,000 / $6,000 (R.I. Gen. Laws 40-8.5-1; SPA RI-19-0002; 210-RICR-40-00-3 §3.2.8(A)(5)) | $2,000 / $3,000 (Senate Fiscal Office, which matches §40-8-3's medically-needy-only figure that no rule applies) |
| From 1 January 2027 | $8,000 / $12,000 (FY2027 budget, Article 8) | waiting for the amended regulation and State plan |
| Joint account with someone not applying | equal shares (§3.6.5(A)(2)(b)) | all of it (§3.7.2(A)(4)(b)(1); 416.1208(c)) |
| Vehicles after the one excluded | equity over $4,500 for each | over $4,500 for all together; SSI counts all of it |
| More than one vehicle or home that qualifies | the most valuable is excluded | |
| Life insurance | no cash value counts up to $4,000 of face value; above it, only cash value over $4,000 (§3.6.5(A)(1)(h)) | $1,500, then all cash value (416.1230) |
| Income-producing property | yields 6% of the excluded equity (416.1222) | 6% of the whole market value (§3.6.5(A)(1)(c)) |
| A couple's burial funds | $3,000 pooled | $1,500 each |
| Tax refunds | excluded 12 months (26 USC 6409; §3.7.4(A)(3)) | 9 months (416.1235) |
| Education funds | all excluded (§3.6.5(A)(2)(h)) | all but the State tax deduction (§3.7.3(A)(2)) |
| An annuity in its payout phase | excluded unless it can be cashed in (§3.6.5(A)(2)(a)(3)) | comparing its commuted value with its equity value |
| A spouse's pension funds, a parent's | not deemed (416.1202(a)(1), (b)(1)(i)) | deemed with the rest (RICR §1.11.7 is silent) |
| A child's home or vehicle beside the parents' | the child's are excluded first | the parents' |
| What a parent keeps before deeming | the group's own limit ($4,000 / $6,000) | SSI's ($2,000 / $3,000, 416.1205) |
| Infrequent federal exclusions with a calendar-year cap | one cap shared by every item of that kind | — |
| Extra Help's limit | with the $1,500 burial allowance per person | without it |
| The community spouse standard's yearly change | January 1 (RICR 40-00-3 §3.2.8(A)(7)(d); CMS) | July 1 for the maximum (50-00-6 §6.5.2(D)(7)) |
| Long-term care partnership benefits | disregarded after the spouse's allowance | before it |
| SSI recipients in QMB with premium Part A | QMB whether or not the State has a Part A buy-in (435.909(b)(1)(ii) not asked) | only with the buy-in |

**Kinds of resources** (`abd.resources.treatment`):

- **Counted at equity value:** cash, bank accounts, stocks and bonds, a health savings account,
  and anything else.
- **Excluded whatever the value:**
  - household goods and personal effects
  - burial spaces
  - term and burial insurance
  - education funds
  - ABLE accounts
  - business real estate
- **The home** is excluded, whatever its value, while the owner lives there or means to return
  (§3.6.5(A)(1)(a)). Otherwise it counts.
- **Retirement funds** count when a lump sum can be drawn. They're excluded when a payout needs
  leaving a job, when none is available, or when payments are drawn over the owner's life
  expectancy (those payments are income).
- **Other real property** counts, unless it's used in a business, or it produces income: up to
  $6,000 of the equity in all such property together is then excluded.
- **Burial funds**, including revocable burial contracts, are excluded up to $1,500 per person
  applying, or $4,000 for the medically needy. That's less the face value of excluded life
  insurance on their lives. An irrevocable burial contract counts over $15,000.
- **Time-limited funds** are left out through the given number of months after the month they
  arrived (`abd.resources.time_limited_months`):
  - Social Security or SSI back payments, 9
  - money to replace an excluded resource, 9
  - tax refunds, 12
  - victims' compensation, 12
  - relocation payments, 12
  - money for a last illness and burial, 1
- **Annuities** (§3.6.5(A)(2)(a)): one the applicant or spouse owns counts if it can be
  surrendered, cashed in or assigned (presumed when the contract is silent), in either phase.
  One that can't be turned into cash is excluded. One owned by someone else isn't listed.
- **Trusts** (50-00-6 §6.11; 1613(e), 1917(d)):
  - a special needs trust (1917(d)(4)(A)) or a pooled trust account ((d)(4)(C)) is excluded
  - funded with the applicant's or spouse's own assets: if revocable, all of it counts; if
    irrevocable, what could be paid to or for the applicant (`trust_payable`)
  - funded by others: counts only if the trustee must pay for basic needs or the applicant may
    withdraw for them (`trust_access`)
- **Federally mandated exclusions** (§3.8; 416.1236), named in `federal_exclusion`, with their
  treatment in `abd.resources.federal_exclusions`:
  - some are excluded only while kept identifiable (`kept_identifiable`), such as Agent Orange
    and other settlement payments, LIHEAP, federal student aid and tribal funds
  - some whatever the case, such as disaster assistance, foster care and adoption payments
  - some only for some months (`abd.resources.federal_exclusion_months`): Coverdell
    distributions 9, appeal payments 3, the Cobell settlement 11, homestead sale proceeds 3,
    reissued benefits after a payee's misuse 9
  - some up to an amount a year (`abd.resources.federal_exclusion_yearly_caps`): clinical trial
    payments and cash gifts, $2,000

**Ownership and value.** Values are as of the first moment of the month, at equity value. A
jointly owned resource counts for the applicants' share: the title's share if it gives one,
otherwise equal shares, rounded down to the cent. When a co-owner whose consent is needed can't
be found or refuses, the resource is unavailable.

**Deeming** (210-RICR-40-05-1 §1.11.7; 416.1202):

- **A spouse at home who isn't applying** (`ineligible_spouse`): both spouses' resources are
  counted together against the couple's limit. The spouse's pension funds are left out.
- **Parents of a child under 18** (`ineligible_parents`, `applicant_age`): the parents'
  resources are counted with their own exclusions, without pension funds, and with one home and
  one vehicle for the family. What is over the parents' limit (the individual's for one parent,
  the couple's for two) is deemed, shared equally among `children_sharing_deemed_resources`.
- QMB and SLMB deem nothing ([msp.md](msp.md)): `without_deeming` keeps the applicant's own
  share.

**Long-term services and supports** (`standard: ltss`; 210-RICR-50-00-6 §6.5; part of #41):

- one applicant; the limit is `ltss.resource_limit` ($4,000, then $8,000 from 2027-01-01: the FY2027 budget names LTSS too, and the reading that favors the applicant is used while the regulation still says $4,000, #59)
- a joint account counts in full unless a title or deed shows a share (§3.6.5(A)(2)(b))
- the home is excluded only with equity at or below `ltss.home_equity_limit` ($752,000 in
  2026, $780,000 in 2027), unless a spouse or a child under 21, blind or disabled lives there
  (1917(f))
- home repair funds set aside are excluded up to $4,000 for a year (§3.7.4(A)(9))
- **the community spouse's allowance** (`community_spouse`; 1924(c); §6.5.2): half the couple's
  countable resources when continuous LTSS began (`couple_total_at_continuous_start`, or now),
  at least the minimum and at most the maximum of `ltss.community_spouse_resource_standard`
  ($32,532 to $162,660 in 2026; $33,744 to $168,720 in 2027), or more if a court or hearing
  set it (`csra_ordered`). The rest is the applicant's.
- benefits paid by a long-term care partnership policy are disregarded after that
- income, transfers of assets and the patient share are in [ltss.md](ltss.md)

**Part D Extra Help** (`standard: lis`; 20 CFR 418.3405): liquid resources and real property
other than the home. Vehicles, life insurance and other personal property don't count; burial
funds count against `lis.resource_limits`, which includes the burial allowance.

**Values.** `countable_resources`, `resources_explained`, `deemed_resources` (from parents),
`community_spouse_allowance` (LTSS), or `facts_needed` with the outcome unknown.

### Reasonable compatibility of resources: `abd.resource_compatibility` (#43)

Resources reported are compared with the accounts an asset verification system found (Social
Security Act §1940; 42 CFR 435.952(c)). The rule takes whether the person would be eligible on
the resources reported and on the accounts found in place of the deposit accounts reported
(`eligible_as_reported`, `eligible_on_data`), and passes when the difference changes nothing
(`difference_changes_nothing`): both eligible, both not, or not eligible as reported, which
stands. Otherwise `ABD-RESOURCES-NOT-COMPATIBLE`, and documents are needed. The applications
(`msp.application`, `abd.ead_application`, `ltss.application`) run it through `check_assets`
when they have `asset_data`; how is in
[msp-application.md](msp-application.md#electronic-asset-checks). Cases in
`api/golden/abd/resource_compatibility.yaml`.

`abd.income_compatibility` is the same test for the wages, Social Security and SSI reported,
against state wage data and SSA (`ABD-INCOME-NOT-COMPATIBLE`), run through `check_income`. For
MSP both also take the program decided either way (`group_as_reported`, `group_on_data`): another
program is another decision. Cases in `api/golden/abd/income_compatibility.yaml`.

## Community medically needy: `abd.medically_needy` (#39)

Social Security Act 1902(a)(10)(C); 42 CFR 435.831; 210-RICR-40-05-2. For an elder or adult with
a disability whose income is over the Medicaid limit.

- **Budget period:** six months from the first day of the month of application (§2.2(A)(1)),
  or of the month of renewal with `renewal` (§2.4). `income` is one month's, the same for all
  six, or one for each month. By the regulation the period starts with the month of application.
  The State plan answers Yes to including retroactive months (435.831(a)(2); RI-19-0002, Handling
  of Excess Income A.2); bills of the three months before count either way.
- **Spend-down:** the six months' countable income (SSI method) less six times the medically
  needy income limit for `family_size` (`abd.income.medically_needy_limit`: $1,200 for one and
  $1,242 for two in 2026). Nothing to spend down when the six months together are at or under,
  even if a month is over (§2.3(A)(2)).
- **Expenses** (`expenses`): what the person owes or paid after third parties, by the day the
  liability arose. Counted when incurred in the period; in the first period, in the three
  months before, paid or not (435.831(f)(3)); or earlier, if still unpaid or paid during the
  period (`paid_on`; §2.5(A)(2); 435.831(f)(5), (6)); less any part used for an earlier
  spend-down (`used_before`, §2.5(B)).
- **Institutional costs** (other than an acute hospital) may be projected to the end of the
  period at the Medicaid rate (`projected`; 435.831(g)(1), elected in §2.5(B)(2)(e)). Other
  predictable expenses (435.831(g)(2)) aren't projected: RI hasn't elected it.
- **Order** (435.831(h)(1); §2.5(B)(2)): health insurance costs, services the plan doesn't
  cover, plan services over its limits, plan services, institutional costs; oldest first
  within each.
- **Coverage:** from the day of the expense that meets the spend-down (`covered_from`; the first
  day of the period for an earlier expense) to the end of the period (`covered_through`). What
  the person still owes on that expense is `owed_on_last_expense`; Medicaid pays none of what
  met the spend-down (435.831(i)(5)).
- **Resources:** as of the first month, `standard: medically_needy` ($4,000 / $6,000).
- Reason code `MN-SPENDDOWN-NOT-MET`. Children, pregnant people and parents (§2.1(A)) have
  their own rule: [family-medically-needy.md](family-medically-needy.md).

## The EAD coverage group: `abd.ead` and `abd.ead_month` (#231)

Medicaid for elders and adults with disabilities in the community (R.I. Gen. Laws section
40-8.5-1; 210-RICR-40-05-1 section 1.6.2). Code: `api/app/rules/programs/abd/ead.py`. Cases:
`api/golden/abd/ead.yaml`, `ead_month.yaml`.

**`abd.ead`** decides a month (`benefit_month`):
- **Who:** 65 or older by the last day of the month (§1.9.2(A)(1)), or blind or disabled as
  SSA or the State's review team (MART) found (§1.6.2(A)(1)(a), 1.10.2(B)). Any other finding,
  such as the person's own word or a physician's, waits for MART: the outcome is unknown, never a
  denial. Reason `EAD-NOT-AGED-BLIND-DISABLED`.
- **Not receiving SSI** (`EAD-RECEIVES-SSI`): SSI recipients get Medicaid through SSI (§1.6.4).
- **Income:** `abd.countable_income`, at or below `abd.income.ead_limit_fpl` (100%) of the
  poverty guideline for the family size (`EAD-INCOME-OVER`). A spouse at home is in the group
  whether or not they apply (§1.11.2(A)(2)), and the income of one who isn't applying is deemed
  (§1.11.5(C)). The family size is what `abd.countable_income` establishes.
- **Resources:** `abd.countable_resources` with `standard: ead` ($4,000 / $6,000, then $8,000 /
  $12,000 from 2027), with a spouse's who isn't applying (§1.11.7). Reason `ABD-RES-OVER`.

**`abd.ead_month`** decides a month given the application date:
- the month of application and later months: as `abd.ead`
- up to `abd.retroactive_months` before it (3, or 2 for applications from 2027-01-01 under
  P.L. 119-21 §71112, which the State's rule doesn't yet say), each month on its own, with
  only the applicant's own income and resources: "No deeming is required" (40-05-3
  §3.2(A)(1)(b)). Reason `EAD-NOT-THIS-MONTH` for months further back.

**Dates in force.** The 40-05-1 text read is the amendment of 2026-10-21, which changed only the
Medicare Premium Payment Program. So `abd.ead` starts with the resource rule, on 2026-03-19, and
`abd.ead_month` on 2026-06-19, so every month it can reach back to is covered.

**From the evidence:** a worker records an EAD application and decides a month with
`abd.ead_application`, which reads the age, findings, income and resources on record
([ead-application.md](ead-application.md)). An unverified finding of SSA or MART asks for proof.

**Not yet** (#231): enrollment, notices and the citizenship test. The Medicare Savings Programs are in [msp.md](msp.md); long-term services and
supports in [ltss.md](ltss.md).
