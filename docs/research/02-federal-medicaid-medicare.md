# 02 — Federal CMS / Medicare / Medicaid Eligibility Rules and CMS System Requirements

*Track: federal Medicaid (MAGI and non-MAGI), CHIP, Medicare-related programs (MSP, LIS), procedural rules, the 2023/2024 E&E rules, P.L. 119-21 ("OBBBA", which CMS calls the "Working Families Tax Cut" or WFTC legislation), and CMS systems requirements (MES/SMC/MITA/433.112/T-MSIS).*
*Research date: 2026-12-11. SNAP and Rhode Island-specific rules are covered by other researchers.*

**Conventions.** Every factual claim carries a source URL. "[unverified]" marks claims I could not confirm against a primary source during this session. The "current" eCFR text was pulled from the eCFR versioner API as of 2026-12-09, except where noted. In citations, "§" means 42 CFR unless another title is given. "SSA §" means a section of the Social Security Act.

---

## 0. Executive summary: what changed in 2025–2026 that the system must reflect

1. **The 2024 E&E streamlining rule (89 FR 22780) is largely suspended through 9/30/2034.** P.L. 119-21 §71102 bars CMS from implementing, administering or enforcing every provision of the 2024 rule whose compliance date fell after 7/4/2025. While the moratorium lasts, states revert to the CFR as of 6/2/2024 for those sections ([CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf), Appendix F). Suspended provisions include aligned non-MAGI renewals, the 15-/30-day response minimums, the 90-day reconsideration at application, the new timeliness standards for renewals and changes, §435.919 (changes in circumstances and returned mail), and citizenship verification through SAVE or vital records without separate identity proof. Provisions that **stay in force** include §435.223 (children under 21), removal of the §435.608 requirement to apply for other benefits, projected-expense spenddown (§435.831), asset verification under §435.952, the ban on limiting reasonable-opportunity periods (§435.956), Medicaid↔CHIP transitions (§435.1200 core, §457.348/.350), and the CHIP bans on waiting periods and lockouts (same source).
2. **The community engagement (CE) interim final rule CMS-2454-IFC** was published 6/3/2026 at 91 FR 33348 and took effect 7/31/2026. It adds **§§435.550–435.563**. It also **re-codifies the pre-2024 text of §§435.907(d), 435.911(c), 435.912, 435.916, 431.213(d) and 431.231(d), removes §435.919, and sets all of these to sunset on 10/1/2034** ([IFR text, govinfo](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm)). States must condition eligibility on CE for medical assistance furnished on or after **1/1/2027** (§435.559). Good-faith exemptions are capped at **12/31/2028** (§435.560(c)). **SMD #26-006** (11/13/2026) offers an optional **hold-harmless period through 6/30/2027**: states must still *assess* CE but may suspend CE-based denials and terminations. States had to notify CMS by **12/11/2026** ([SMD 26-006](https://www.medicaid.gov/Federal-Policy-Guidance/Downloads/smd26006.pdf)). On **10/29/2026, *Massachusetts v. Oz* (D. Mass.)** vacated the IFR's added requirement that a medically frail person's condition must *also* "significantly impair" their ability to comply ([Morgan Lewis](https://www.morganlewis.com/pubs/2026/11/medicaid-work-requirements-remain-on-track-despite-partial-vacatur); SMD 26-006 fn. 3).
3. **Six-month renewals for expansion adults** begin with renewals scheduled on or after 1/1/2027 (SSA §1902(e)(14)(L)). States choose between two transition options and must file a SPA by 3/31/2027 ([SMD #26-001](https://www.medicaid.gov/federal-policy-guidance/downloads/smd26001.pdf)).
4. **Shorter retroactive coverage.** For applications made on or after 1/1/2027, retro coverage is 1 month for the adult (VIII) group and 2 months for everyone else, including medically needy spend-down. Optional CHIP retro coverage is also capped at 2 months ([CIB 11/18/2026 deck](https://www.medicaid.gov/federal-policy-guidance/downloads/cib111726.pdf)).
5. **Address and death checks from 1/1/2027.** States must regularly pull addresses from reliable sources (USPS returned mail with a forwarding address, NCOA, MCOs/PIHPs/PAHPs/PCCMs, and other Secretary-approved sources) and check the Death Master File at least quarterly. DMF hits are treated as fact and disenrolled without contacting the household. A CMS interstate duplicate-enrollment system is due by 10/1/2029 (same source; CIB 11/18/2025).
6. **Immigrant eligibility narrowed from 10/1/2026.** FFP for full benefits is limited to citizens and nationals, LPRs, Cuban/Haitian entrants and COFA migrants. Refugees, asylees, parolees and trafficking victims lose FFP for full benefits unless they hold another qualifying status. Emergency Medicaid and the CHIPRA 214 option for lawfully residing children and pregnant women are unaffected ([SHO #26-001](https://www.medicaid.gov/federal-policy-guidance/downloads/sho26001.pdf)).
7. **Later dates:** cost sharing for expansion adults above 100% FPL (10/1/2028, max $35 per service); home-equity cap of $1,000,000 except agricultural land (1/1/2028); quarterly provider DMF checks (1/1/2028); PERM-based disallowances (FY2030) ([CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).
8. **MSP rule (Sept 2023) under moratorium §71101.** The SSI→QMB auto-enrollment (§435.909(b), effective 10/1/2024) **remains in force**. The LIS-leads-as-application rule (§435.911(e)), the LIS family-size definition (§435.601(e)), the reduced-documentation rule (§435.952(e)) and QMB start at Part A entitlement for group-payer states (§406.21(c)(5)) are **suspended**. The underlying statutory duties in SSA §§1144(c) and 1935(a)(4) still apply ([CIB 11/18/2025 App. E](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).

**Design consequence:** the rules engine must be **effective-dated and version-aware**: CFR "as of 6/2/2024" vs. 2024 rule vs. IFR sunset 10/1/2034. Several rules are keyed to the **application date** (retro coverage), the **renewal-scheduled date** (6-month renewals) or the **month of service** (CE, FFP for noncitizens). Each needs its own date semantics.

---

## 1. MAGI methodology (42 CFR 435.603; CHIP 42 CFR 457.315)

Source text: [42 CFR 435.603 (eCFR)](https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-C/part-435/subpart-G/section-435.603), retrieved 2026-12-09. Last amended 81 FR 86456 (2016). The 2024 rule and the IFR did not change it.

### 1.1 Household composition: Medicaid MAGI household vs. tax household

The MAGI household is built **per individual**, applicant by applicant, from *expected* tax relationships for the *current* taxable year. It is not the tax unit on last year's return. Each person in a family can end up with a different household and therefore a different household size and income (§435.603(f)).

| Rule | Text / effect | Why it diverges from the IRS tax unit |
|---|---|---|
| **(f)(1) Tax filer not claimed by anyone** | Household = the taxpayer plus everyone the taxpayer **expects to claim** as a dependent, subject to (f)(5). | Based on expectation for the year of determination, not last year's return. |
| **(f)(2) Person expected to be claimed as a tax dependent** | Household = the claiming taxpayer's household, **except** in three cases that fall back to non-filer rules: (i) dependents other than a spouse or child, such as a claimed parent or other relative; (ii) a child under 19/21 living with both parents who will not file jointly; (iii) a child claimed by a **non-custodial** parent. Custody follows a court order or binding agreement; otherwise the parent with whom the child spends most nights. | A grandparent claimed by an adult child, or a child claimed by a non-custodial parent, is in the IRS unit but **not** in the Medicaid unit. |
| **(f)(3) Non-filer, not a dependent (and the (f)(2) exceptions)** | Household = the individual plus, **if living with them**: spouse; their children under 19 (or under 21 if a full-time student, at state option); and, for a child, the child's parents and siblings under the age limit. | Co-residence drives membership, not tax claims. |
| **(f)(4) Married couples living together** | Each spouse is always in the other's household, **regardless of** joint vs. separate filing or one claiming the other. | Married filing separately still yields a combined household. |
| **(f)(5) Dependency can't be established** | If the taxpayer cannot reasonably establish that a person is their dependent (verified per §435.956(f)), use (f)(3) for that person. | |
| **(b) Pregnancy** | A pregnant woman's own family size = 1 + the number of children expected. When she is in **another** person's household, the state elects to count her as 1, 2, or 1 + expected children. | The IRS does not count unborn children. |
| **(b) Definitions** | Child = natural, adopted or step. Parent = natural, adopted or step. Sibling includes half- and step-siblings. "Tax dependent" per §435.4. | |
| **(k) Family planning group (§435.214)** | The state may use a household of the individual only, count only their own income, and add one to family size. | |

**Household income (§435.603(d)):**
- Household income is the sum of MAGI-based income of every member.
- **Exclusion:** the income of a child living with a parent, or of a tax dependent, is **not counted** if that person is **not expected to be required to file** under IRC §6012(a)(1), even if they actually file ((d)(2)). CMS says a child's income *is* counted when the child is alone in their own household or lives only with siblings ([CIB 11/18/2025, fn. 55](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).
- State option: for (f)(2)(i) dependents, count actually available cash support above nominal amounts from the claiming taxpayer ((d)(3)).
- **5% disregard ((d)(4)):** subtract 5 percentage points of FPL for the applicable family size **only** to decide eligibility for the group with the **highest** MAGI income standard under that title. It is not applied group by group.

**MAGI-based income (§435.603(e))** = IRC §36B(d)(2)(B) MAGI (AGI + untaxed foreign income + tax-exempt interest + non-taxable Social Security benefits), with three Medicaid exceptions:
1. Lump sums count only in the month received.
2. Scholarships, awards and fellowships used for education (not living expenses) are excluded.
3. Six specific American Indian/Alaska Native exclusions (ANCSA distributions, trust-land income, cultural-property income, BIA student aid, and others).

**Other MAGI rules:**
- No asset test and no other disregards (§435.603(g)).
- Budget period: **current monthly** income for applicants. For enrollees, the state may elect current monthly or projected annual income for the rest of the calendar year. Reasonably predictable future changes may be prorated ((h)).
- If MAGI ineligible but household income under the IRS 36B method is below 100% FPL, use the 36B method (§435.603(i)).
- **MAGI-excepted groups (§435.603(j)):** SSI and deemed-SSI; age 65+ when age is a condition; blind/disabled bases; LTSS / institutional / level-of-care / needs-based HCBS groups; **MSP (Medicare cost sharing under SSA §1902(a)(10)(E))**; medically needy. These use §§435.601–.602, i.e., SSI methodology.

**P.L. 119-21 tax interactions with MAGI:**
- The 2025 single filing threshold rose to $15,750, which changes when dependent income counts. IRS inflation-indexing resumes for 2026.
- The tips (§70201), overtime (§70202) and car-loan interest (§70203) deductions are **below AGI** and do **not** affect MAGI.
- Source: [CIB 11/18/2025, "Tax-Related Provisions"](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf). The 2026 filing-threshold dollar amount is [unverified].

**Data model implications (MAGI):**
- `Person`: DOB; sex; pregnancy flag + expected number of children + due date; full-time student flag (for the 21 option); living-arrangement membership; AI/AN status.
- `Relationship` (directed, typed): spouse, parent/child (bio/adopt/step), sibling (incl. half/step), other relative, with a `lives_with` flag per pair.
- `TaxExpectation` **per person per tax year**: expects to file (Y/N); filing status (joint/separate/HoH/single); expects to be claimed (Y/N) and by whom; list of people this person expects to claim; claimer is non-custodial (Y/N); custody basis (court order / most nights); "expected to be required to file" (derived from income vs. the IRS threshold for that year).
- `IncomeItem`: type mapped to its MAGI treatment (wages, self-employment net, unemployment, taxable and non-taxable Social Security, pensions, alimony — pre-2019 decrees only per IRS, capital gains, rental, foreign, tax-exempt interest, lump sum, scholarship-for-education, AI/AN excluded types); frequency; amount; start/end; source; verification status.
- `Deduction` (above-the-line: educator expenses, HSA, SE tax half, student-loan interest, etc.).
- Derived per person: `magi_household[]`, `family_size`, `household_income`, `%FPL`, applied 5% disregard flag.

### 1.2 MAGI coverage groups

All URLs are eCFR. Income standards are state-set within federal floors and ceilings.

| Group | CFR | Federal parameters |
|---|---|---|
| Parents/caretaker relatives | [§435.110](https://www.ecfr.gov/current/title-42/section-435.110) | Income at or below the state's standard (not lower than the May 1988 AFDC standard). Caretaker relative definition in §435.4. Includes the dependent-child relationship. |
| Pregnant women | [§435.116](https://www.ecfr.gov/current/title-42/section-435.116) | Floor 133% FPL; ceiling 185% or the state's 1997 level if higher. Full or pregnancy-related coverage. 12-month postpartum option under SSA §1902(e)(16). |
| Infants and children under 19 | [§435.118](https://www.ecfr.gov/current/title-42/section-435.118) | Floor 133% FPL. |
| Adult group (VIII) | [§435.119](https://www.ecfr.gov/current/title-42/section-435.119) | Ages 19–64, not pregnant, **not entitled to or enrolled in Medicare Part A or B**, income ≤133% FPL (effectively 138% with the 5% disregard). Since 7/31/2026, §435.119(d) also requires community engagement ([IFR](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm)). |
| CHIP targeted low-income children / pregnant women | [42 CFR 457.310](https://www.ecfr.gov/current/title-42/section-457.310), [457.315](https://www.ecfr.gov/current/title-42/section-457.315) | MAGI applies (§457.315). Must screen and enroll in Medicaid first (§457.350). |

**Key data elements:** Medicare Part A/B entitlement and enrollment dates. They are an exclusion for the adult group *and* a CE exception (§435.553(a)(2)), so you need the Part A entitlement start date, the Part B enrollment start date and the premium-free-A indicator from BENDEX/EDB.

### 1.3 Continuous eligibility (CE) for children

- **12-month CE is mandatory** for children under 19 in Medicaid and CHIP from **1/1/2024** (CAA 2023 §5112; SSA §§1902(e)(12), 2107(e)(1)) ([SHO #23-004](https://www.medicaid.gov/sites/default/files/2023-09/sho23004.pdf); [Medicaid.gov CE page](https://www.medicaid.gov/medicaid/enrollment-strategies/continuous-eligibility-medicaid-and-chip-coverage/index.html)).
- Codified at [§435.926](https://www.ecfr.gov/current/title-42/section-435.926) and [§457.342](https://www.ecfr.gov/current/title-42/section-457.342) (89 FR 94591, 11/27/2024).
- The CE period starts on the effective date of eligibility or the latest renewal.
- **Only five exceptions** end coverage early: turning 19, voluntary withdrawal, leaving the state, eligibility erroneously granted due to agency error or fraud/abuse/perjury, and death (§435.926(d)).
- The data model needs `ce_period_start`, `ce_period_end` and a `ce_termination_reason` enum.
- T-MSIS carries `CONTINUOUS-ELIGIBILITY-CODE` (ELG277) ([T-MSIS ELG00005](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/eligibility-determinants/)).

---

## 2. Non-MAGI (ABD / LTSS / medically needy / MSP)

### 2.1 SSI-related methodology

Non-MAGI groups use SSI financial methodology (SSA §1902(a)(10), (r)(2); [§435.601](https://www.ecfr.gov/current/title-42/section-435.601)).

**Income** ([20 CFR 416 subpart K](https://www.ecfr.gov/current/title-20/chapter-III/part-416/subpart-K)):
- Earned vs. unearned income; in-kind support and maintenance (ISM); deeming from an ineligible spouse or parent.
- Exclusions: the $20 general exclusion; the $65 + ½ earned income exclusion ([20 CFR 416.1112](https://www.ecfr.gov/current/title-20/section-416.1112)); IRWE/BWE; PASS; student earned income exclusion.

**Resources** ([20 CFR 416 subpart L](https://www.ecfr.gov/current/title-20/chapter-III/part-416/subpart-L)):
- Limit $2,000 individual / $3,000 couple ([CIB 4/27/2026 chart](https://www.medicaid.gov/federal-policy-guidance/downloads/cib04272026.pdf)).
- Exclusions: home; one automobile; household goods; burial funds up to $1,500; burial spaces; life insurance with face value ≤ $1,500; property essential to self-support; ABLE accounts; and others (20 CFR 416.1210–1239).
- Valuation at the first moment of the month.

**2026 SSI figures** ([CIB 4/27/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib04272026.pdf)):
- FBR $994 individual / $1,491 couple.
- 300% special income cap $2,982.
- Earned-income break-even $2,073 / $3,067.
- Unearned break-even $1,014 / $1,511.
- SGA $1,690 (blind $2,830).
- 2026 CPI increase 3.0%.

**§1902(r)(2):** states may use methods *less restrictive* than SSI (extra disregards or resource exclusions). P.L. 119-21 §71108 bars any (r)(2) method that effectively raises home-equity limits ([CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).

**Data model implications:**
- `Resource` typed per SSI category (cash, bank, stocks/bonds, retirement, life insurance (face and cash value), burial fund, burial space, vehicles, real property (home vs. other), trusts, annuities, ABLE, business property) with ownership/joint-ownership, availability, CSV/FMV/equity value, encumbrances, valuation date and exclusion code.
- Income items carry SSI earned/unearned/ISM classification separate from the MAGI classification. The same raw item needs **two** methodology mappings.

### 2.2 Medically needy (42 CFR 435 subpart D, 435.301+; 435.811–.831)

- Optional groups ([§435.301](https://www.ecfr.gov/current/title-42/section-435.301)).
- The medically needy income level (MNIL) is capped at 133⅓% of the highest AFDC payment for the family size (SSA §1903(f); [§435.811](https://www.ecfr.gov/current/title-42/section-435.811)).
- Spend-down via incurred medical expenses over a 1–6 month budget period ([§435.831](https://www.ecfr.gov/current/title-42/section-435.831)).
- The 2024 rule option to count **projected predictable expenses** for non-institutionalized people **remains in force** ([CIB 11/18/2025 App. F](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).
- From 1/1/2027, retro coverage that is part of a medically needy budget period is capped at 2 months ([CIB 11/18/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib111726.pdf)).
- **Data model:** `IncurredExpense` (date of service, provider, amount, third-party liability, paid/unpaid, projected flag); `BudgetPeriod`; spend-down ledger.

### 2.3 Spousal impoverishment (SSA §1924)

- Applies to an institutionalized spouse (or HCBS spouse) with a community spouse ([SSA §1924](https://www.ssa.gov/OP_Home/ssact/title19/1924.htm)).
- At the first continuous period of institutionalization, compute the **spousal share** of total combined countable resources. Protect the community spouse resource allowance (CSRA).
- Post-eligibility, allow a community spouse monthly income allowance up to the MMMNA, with an excess shelter allowance above the housing standard.

**2026 standards** ([CIB 4/27/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib04272026.pdf)):

| Standard | 2026 |
|---|---|
| CSRA minimum | $32,532 |
| CSRA maximum | $162,660 |
| MMMNA maximum | $4,066.50 |
| MMMNA minimum (eff. 7/1/2026) | $2,705.00 (AK $3,381.25; HI $3,111.25) |
| Community spouse housing standard (eff. 7/1/2026) | $811.50 (AK $1,014.38; HI $933.38) |
| Home equity limit | min $752,000 / max $1,130,000 |

- P.L. 119-21 §71108 caps the **maximum home-equity limit at $1,000,000 from 1/1/2028**, except homes on land zoned agricultural ([CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).
- **Data model:** `Snapshot` of resources at the start of the continuous period of institutionalization; marital status and spouse link; institutionalization periods; the community spouse's own income and shelter costs (rent/mortgage, taxes, insurance, utility standard); family members' needs.

### 2.4 Transfer of assets (SSA §1917(c))

- 60-month look-back from the date the person is institutionalized **and** has applied ([SSA §1917](https://www.ssa.gov/OP_Home/ssact/title19/1917.htm)).
- Penalty months = uncompensated value ÷ the state's average monthly private nursing facility cost. The penalty begins when the person is otherwise eligible and receiving institutional-level care.
- Includes annuity, trust (§1917(d)) and hardship-waiver rules.
- **Data model:** `Transfer` (date, asset, FMV, compensation received, recipient, exempt-transfer reason codes such as to a spouse or a blind/disabled child), `PenaltyPeriod`, `HardshipWaiverRequest`, `Annuity`/`Trust` entities with remainder-beneficiary designation (the state must be named for annuities).

### 2.5 Post-eligibility treatment of income (PETI)

- §§435.725 (institutionalized, SSI states), 435.726 (HCBS), 435.832 (medically needy) ([§435.725](https://www.ecfr.gov/current/title-42/section-435.725)).
- Deduct from total income: personal needs allowance (federal floor $30/month per SSA §1902(q)), the spousal and family allowances above, and incurred medical expenses not covered by a third party. The remainder is the patient liability.
- **Data model:** `PatientLiability` by month, with its components. This must go to MMIS for claims offsets.

### 2.6 Estate recovery

- SSA §1917(b): mandatory recovery for people 55+ (NF, HCBS, related hospital and drug services) and for permanently institutionalized people of any age. States may recover other services. Undue-hardship waiver required ([SSA §1917](https://www.ssa.gov/OP_Home/ssact/title19/1917.htm)).
- CMS applies liens, recoveries, transfer rules and PETI to MAGI people receiving LTSS too ([SMD 14-001](https://www.medicaid.gov/federal-policy-guidance/downloads/SMD-14-001.pdf), cited in CIB 11/18/2025).
- **Data model:** date of death, age-55 date, services-paid history, TEFRA lien records, hardship applications.

---

## 3. Procedural requirements

> **Moratorium caveat.** Several of these sections are *currently* the pre-2024 text, re-codified by CMS-2454-IFC with a 10/1/2034 sunset. Cite and build against the version effective on the transaction date.

### 3.1 Application (§435.907)

- Single streamlined application for MAGI. Alternative forms need Secretary approval. Supplemental forms for non-MAGI.
- Must accept applications online, by phone, by mail, in person and through other electronic means. Electronic and telephonic signatures are allowed.
- In-person interviews are prohibited for MAGI. The IFR restored this as §435.907(d), sunsetting 10/1/2034.
- The 2024 rule's §435.907(c)(4) (non-MAGI forms through all modalities) and (d)(1)–(2) (15-day minimum response time, 90-day reconsideration at application, broader interview ban) are **removed during the moratorium**.
- Sources: [IFR](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm); [§435.907](https://www.ecfr.gov/current/title-42/section-435.907).
- **SSN** is required of applicants only (§435.910). Non-applicants may not be required to give an SSN (§435.907(e)). Applicants are enrolled pending SSN verification (SMC outcome EE8).

### 3.2 Verification (§§435.940–.965; Federal Data Services Hub)

- **Electronic data first.** States must request information from SSA, IRS, DHS (SAVE) and other sources through the **Federal Data Services Hub** where available ([§435.949](https://www.ecfr.gov/current/title-42/section-435.949)). They also use state wage (SWICA), UI, SNAP/TANF, PARIS and others (§435.948).
- A verification plan is required ([§435.945(j)](https://www.ecfr.gov/current/title-42/section-435.945)). The IFR expanded it to cover CE (§435.557).
- **Reasonable compatibility:** if attested and electronic data are both above or both below the standard, or differ by no more than the state's threshold, accept the attestation. Otherwise request documentation ([§435.952(c)](https://www.ecfr.gov/current/title-42/section-435.952)).
- The 2024 rule extended §435.952 to **assets**, and that remains in force ([CIB 11/18/2025 App. F](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).
- An asset verification system (AVS) is required for ABD under SSA §1940 [unverified current status of RI's AVS vendor].
- **Citizenship/immigration** ([§435.956](https://www.ecfr.gov/current/title-42/section-435.956), [§435.407](https://www.ecfr.gov/current/title-42/section-435.407)):
  - Verify through the Hub (SSA match for citizenship; SAVE for immigration).
  - Reasonable opportunity period (ROP) of 90 days with benefits. Under the 2024 rule, which is **not** under moratorium, states can no longer limit the number of ROPs.
  - Do not re-verify citizenship at renewal unless there is a reported change.
  - Verify veteran/active-duty status for the 5-year-bar exemption.
  - The 2024 §435.407 change (vital records or SAVE without separate identity proof) **is** suspended.

### 3.3 Determination timeliness (§435.912, current IFR-restored text)

- At most **90 days for disability-based applicants and 45 days for all others**, from application to notice ([eCFR §435.912](https://www.ecfr.gov/current/title-42/section-435.912), 91 FR 33480).
- New exception (e)(3): delays caused by the 30-day CE noncompliance window.
- Delays must be documented in the case record. Time standards may not be used as a waiting period or a reason to deny.

### 3.4 Effective date, retro coverage, presumptive eligibility

- **Retro (pre-2027):** up to 3 months before the application month if the person would have been eligible and received covered services ([§435.915](https://www.ecfr.gov/current/title-42/section-435.915)).
- **For applications on or after 1/1/2027:** 1 month for the adult group, 2 months for others (SSA §1902(a)(34) as amended by §71112). CMS intends to amend §435.915 and will not take enforcement action against states that apply its deck policy if the rule is not final by 1/1/2027 ([CIB 11/18/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib111726.pdf)).
- Retro months are evaluated **independently**. A person may be eligible for retro months while ineligible in the application month (same source).
- QMB has **no retro coverage**. Coverage starts the month after the determination (SSA §§1902(e)(8), 1905(a)) (same deck, fn. 2).
- **Presumptive eligibility:**
  - Hospital PE is mandatory to offer to qualified hospitals ([§435.1110](https://www.ecfr.gov/current/title-42/section-435.1110)).
  - State options for children, pregnant women and other groups ([§§435.1100–1103](https://www.ecfr.gov/current/title-42/section-435.1102)).
  - The PE period ends the last day of the following month if no full application is filed, or on the decision date if one is filed. Qualified entities notify the agency within 5 working days.
  - Pregnant women are limited to one PE period per pregnancy [unverified — §435.1103 text not pulled].

### 3.5 Renewals (§435.916, IFR-restored 2023 text) and 6-month renewals

- MAGI renewals once every 12 months and no more often (except §1902(e)(14)(L), see below).
- Ex parte first, using information in the account and data sources (§§435.948, .949, .956). If renewed ex parte, send a notice; no signature required.
- Otherwise send a **pre-populated form** with at least 30 days to respond through any modality.
- **90-day reconsideration** after termination for not returning the form, without a new application.
- No in-person interview.
- Non-MAGI: at least every 12 months, ex parte when possible.
- Act promptly on changes. Consider all bases before terminating. Assess other insurance affordability programs and transfer the account (§435.1200(e)).
- Text from [IFR](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm).

**6-month renewals** ([SMD #26-001, 3/6/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/smd26001.pdf)):
- Apply to the adult (VIII) group and to VIII-like adults under 1115 waivers that cover the whole VIII population. **Not** to AI/AN individuals described in §1902(xx)(9)(A)(ii)(II).
- Other MAGI groups stay at 12 months. There is no state option to do 6 months for them. Non-MAGI stays at least every 12 months.
- **Option 1:** reschedule 2027 renewal initiation dates (not before 1/1/2027) to get as close to 6 months as possible. Shortening an eligibility period is an "action" under §431.201 and needs advance notice and hearing rights.
- **Option 2:** keep the scheduled 2027 initiation dates and grant 6-month periods at that renewal.
- States may **not** shorten or extend periods to align household members' dates.
- Moving from a 12-month group to the 6-month adult group needs at least 10 days' advance notice.
- Multi-benefit forms cannot hold up Medicaid for SNAP-only questions.
- SPA through MACPro due **3/31/2027**.

**Data model:**
- `EligibilityPeriod` per person per group: start, end, renewal_initiation_date, renewal_scheduled_on (the date the schedule was set, needed for Option 2), period_length_rule.
- `RenewalCase`: ex parte outcome, form sent date, response due, reconsideration window end.

### 3.6 Notices and fair hearings (42 CFR 431 subpart E; §§435.917–.918)

- **Notices:**
  - Content requirements in §431.210.
  - **Advance notice at least 10 days before an adverse action** ([§431.211](https://www.ecfr.gov/current/title-42/section-431.211)), with exceptions in §431.213 (e.g., death, whereabouts unknown) and §431.214 (probable fraud, 5 days).
  - Eligibility notices must state the basis and, for approvals, the group and benefits; for denials or terminations, the specific reasons and regulation ([§435.917](https://www.ecfr.gov/current/title-42/section-435.917)).
  - Electronic notices only if the individual elects them (§435.918).
  - For CE, the notice must say whether the person is a specified excluded individual or an applicable individual and whether they complied ([IFR §435.556(d)](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm)).
- **Hearings:**
  - Request within a reasonable time not exceeding 90 days (§431.221).
  - Benefits continue if requested before the date of action (§431.230).
  - Final administrative action ordinarily within 90 days; expedited eligibility hearings within 7 working days ([§431.244](https://www.ecfr.gov/current/title-42/section-431.244)).
  - SMC outcome EE27 requires multi-channel appeals and status visibility ([SMC E&E outcomes](https://cmsgov.github.io/CMCS-DSG-DSS-Certification/Outcomes%20and%20Metrics/Eligibility%20and%20Enrollment%20(EE))).
- **Whereabouts unknown** (returned mail with no forwarding address): the state may terminate with notice no later than the date of action. If the person is found within the period, reinstate retroactively ([§§431.213(d), 431.231(d)](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm), IFR-restored).

### 3.7 New 2027 data-hygiene obligations

Source for this subsection: [CIB 11/18/2026 deck](https://www.medicaid.gov/federal-policy-guidance/downloads/cib111726.pdf).

**Address (SSA §1902(a)(88), (vv)):**
- Reliable sources: USPS returned mail with a forwarding address, NCOA, MCO/PIHP/PAHP/PCCM (if provided by or verified with the enrollee), and others approved by the Secretary.
- **In-state change:**
  - Option 1: verify first, then update if there is no response.
  - Option 2: update directly and notify.
  - Never terminate for an in-state move.
- **Out-of-state address:** check for more recent data, request information at least at the address on file (multi-modal outreach encouraged), allow a reasonable response time, then send advance notice and fair hearing rights before terminating.
- Managed care contracts must require plans to transmit address updates from 1/1/2027.

**Death Master File (§1902(a)(89)):**
- Check at least quarterly. The first check must fall in Q1 2027.
- DMF data is **factual**: disenroll prospectively from the processing date without contacting the household. Notice is due no later than the date of action.
- If misidentified, reinstate immediately and retroactively, and keep the renewal date.
- Non-DMF sources (state vital records) still require confirmation from the household before termination.

**Interstate duplicate enrollment:**
- A CMS system is due by 10/1/2029. States must submit at least monthly and at each determination, including SSN.
- PARIS may become optional after that date ([CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).

**Data model:**
- `Address` history with source enum (applicant, USPS-forward, NCOA, MCO, other approved), verified flag, in-state/out-of-state flag.
- `ReturnedMail` events.
- `DeathMatch` (source DMF vs. vital stats, match date, disposition, misidentification reversal).
- `InterstateMatch` (future).

---

## 4. 2023 MSP rule and 2024 E&E rule: status and compliance dates

| Rule | Citation | Original compliance | Status after P.L. 119-21 |
|---|---|---|---|
| MSP final rule ("Streamlining Medicaid; MSP Eligibility Determination and Enrollment") | 88 FR 65230, 9/21/2023 ([FR](https://www.federalregister.gov/documents/2023/09/21/2023-20382/streamlining-medicaid-medicare-savings-program-eligibility-determination-and-enrollment)); effective 11/17/2023 | Phased 2024–2026; most provisions 4/1/2026 ([CMS timeline](https://www.medicaid.gov/state-resource-center/downloads/integrated-regulatory-implementation-timeline-jan2025.pdf)) | **In force:** §435.909(a), (b)(1) SSI→QMB auto-enroll (10/1/2024), (b)(2) option for group payers, (b)(3). **Suspended until 9/30/2034:** §406.21(c)(5), §435.4 "LIS leads data" definition, §435.601(e) LIS family size, §435.911(e) LIS leads = application, §435.952(e) reduced documentation. SSA §§1144(c) and 1935(a)(4) leads duties still apply ([CIB 11/18/2025 App. E](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)). |
| E&E streamlining final rule (Medicaid, CHIP, BHP) | 89 FR 22780, 4/2/2024 ([FR](https://www.federalregister.gov/documents/2024/04/02/2024-06566/medicaid-program-streamlining-the-medicaid-childrens-health-insurance-program-and-basic-health)); effective 6/3/2024 | Staggered: 6/2024, 6/2025, 12/2025 (returned mail), 6/2026 (citizenship, records), 6/2027 (renewal alignment, 30-day response, 90-day reconsideration, changes, timeliness) ([Georgetown CCF explainer](https://ccf.georgetown.edu/2024/04/11/medicaid-eligibility-and-enrollment-rule-explainer/)) | **Suspended until 9/30/2034:** §§435.407, 435.907, 435.912, 435.916, 435.919, 435.1200(b)(3)(i)–(v), (e)(1)(ii), (h)(1), 447.56(a)(1)(v), 457.344, 457.960 removal, 457.1140(d)(4), 457.1170, 457.1180. **In force:** §§431.10, 431.17 (records), 435.223, 435.601, 435.608 removal, 435.831, 435.914, 435.940, 435.952, 435.956 (ROP), 435.1200 (rest), 457.65, 457.340, 457.348, 457.350, 457.480, 457.570, 457.805, 457.810, 457.965, 600.330, 600.525 ([CIB 11/18/2025 App. F](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)). The CE IFR then re-codified pre-2024 §§435.907(d), .911(c), .912, .916, 431.213(d), 431.231(d), 457.340(d)(1), 457.960 with a 10/1/2034 sunset ([IFR](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm)). |

Note: the user's labels "CMS-2421-F part 1/part 2" refer to these two parts of the same rulemaking. The FR describes the 2024 rule as "the second part of a two-part final rule" ([search summary of FR](https://www.federalregister.gov/documents/2024/04/02/2024-06566/medicaid-program-streamlining-the-medicaid-childrens-health-insurance-program-and-basic-health)). The docket number "CMS-2421" is [unverified] in this session.

---

## 5. P.L. 119-21 (OBBBA / "WFTC"), signed 7/4/2025: Medicaid eligibility provisions

Primary sources: [CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf) (Appendix A key dates); [CMS-2454-IFC](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm); [SMD 26-001](https://www.medicaid.gov/federal-policy-guidance/downloads/smd26001.pdf); [SMD 26-006](https://www.medicaid.gov/Federal-Policy-Guidance/Downloads/smd26006.pdf); [SHO 26-001](https://www.medicaid.gov/federal-policy-guidance/downloads/sho26001.pdf); [CIB 11/18/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib111726.pdf).

### 5.1 Community engagement (work requirements): §71119 → SSA §1902(xx) → 42 CFR 435.550–.563

All citations in this subsection are to the IFR regulatory text at [govinfo](https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm) unless noted.

- **Applicable individual (§435.551):**
  - Eligible or enrolled under §435.119, or under an 1115 MEC demonstration.
  - Ages 19–64, not pregnant, not entitled to or enrolled in Medicare A/B, not otherwise eligible under the state plan.
  - Not a specified excluded individual.
- **Demonstrating CE for a month (§435.552):** any one of:
  - ≥80 hours of work (paid, in-kind or unpaid);
  - ≥80 hours of community service (with a tracked organization);
  - ≥80 hours in a work program (WIOA, Trade Act, SNAP E&T, VA/DOL veteran programs);
  - at least half-time enrollment in an educational program;
  - a combination totaling ≥80 hours. Less-than-half-time credits convert as credit hours × 3 × 4.33. Hours may be derived from income ÷ federal minimum wage;
  - monthly income ≥ federal minimum wage × 80 ($7.25 × 80 = $580, per the [CMS fact sheet](https://cms.gov/newsroom/fact-sheets/medicaid-community-engagement-requirement-certain-individuals-interim-final-rule-comment-period-cms));
  - for seasonal workers (IRC §45R(d)(5)(B)), a 6-month average at that level.
  - **Income for this test is MAGI-based income** for the MAGI household (§435.552(f)(2)).
- **Mandatory exceptions, deemed compliance (§435.553):** for part or all of the month, under 19; on Medicare A/B; in a mandatory group under §1902(a)(10)(A)(i)(I)–(VII); or a specified excluded individual. Also anyone who was an **inmate at any point in the prior 3 months**.
- **Specified excluded individuals (§435.554):**
  - former foster youth (IX group, regardless of the 2023 age cutoff);
  - Indian (per §447.51);
  - parent, guardian or caretaker relative of a dependent child **aged 13 or under**, or of a disabled individual (ADA definition);
  - family caregivers (three sub-tests, including 80+ hours of non-resident care);
  - veterans rated 100% disabled;
  - **medically frail** (§1614 blind/disabled; SUD unless in recovery ≥5 years; disabling mental disorder; disability impairing ≥1 ADL; serious or complex condition). The state must maintain an auditable diagnosis list and an exceptions process. The IFR's extra "significantly impairs ability to comply" qualifier was vacated in *Massachusetts v. Oz*, 10/29/2026 ([Morgan Lewis](https://www.morganlewis.com/pubs/2026/11/medicaid-work-requirements-remain-on-track-despite-partial-vacatur));
  - compliant with TANF work requirements;
  - member of a SNAP household and not exempt from SNAP work requirements;
  - in drug or alcohol treatment (7 U.S.C. 2012(h));
  - inmate;
  - pregnant or postpartum.
- **Optional short-term hardship (§435.555):**
  - inpatient, NF, ICF/IID, IMD or similar-acuity care (on request);
  - a county with a presidentially declared disaster or emergency (automatic);
  - county unemployment ≥ the lesser of 8% or 1.5× the national rate (CMS-approved, automatic);
  - travel for serious medical care for self or a dependent (on request).
- **Look-back / assessed months (§435.556):**
  - Applicants: **1 to 3 consecutive months immediately before the application month** (state plan choice).
  - Enrollees: one or more months (consecutive or not) between the last determination and the renewal, or more often if the state elects (§435.557(d)).
  - Enrollees as of implementation are first checked at their first renewal on or after the implementation date (§435.559(c)).
- **Verification (§435.557):**
  - Must check **all** reliable information before contacting the person: electronic sources in the verification plan, other agencies, the Hub, case records, **payroll data**, and **12 months of claims (paid, pended, denied) and encounters**.
  - Must apply an exclusion whenever there is enough information.
  - If compliance is verified but an exclusion needs more information, enroll and verify the exclusion afterward.
  - Must connect to new Hub sources within 12 months.
  - Before 1/1/2028, documentation is optional (reasonable compatibility). **From 1/1/2028, documentation is required where reasonably available.**
  - Medical frailty attestation under penalty of perjury is accepted once per enrollment period from 2028, with reverification at least every 12 months.
  - Part 2 / HIPAA privacy applies to SUD data.
- **Noncompliance (§435.558):**
  - Notice → **30 calendar days** from receipt (receipt presumed 5 days after the notice date) to show compliance or exemption.
  - Coverage continues meanwhile.
  - Then consider all other bases, deny or terminate with advance notice and hearing rights **by the end of the month following the month the 30 days end**, and assess other IAPs / transfer to the Marketplace.
  - No reapplication restrictions. The 90-day reconsideration applies.
  - CE noncompliance also affects **APTC/PTC** eligibility (the notice must say so).
- **Implementation:**
  - By 1/1/2027 (§435.559).
  - Good-faith exemption: 6-month initial grants plus extensions, ending no later than **12/31/2028**, with quarterly reports (§435.560).
  - Outreach starting "3 months + the number of look-back months" before implementation, by mail plus one electronic modality (§435.561).
  - Monitoring data on enrollment, timeliness, outcomes and CE compliance by manner (§435.562).
  - CE cannot be waived through 1115 (§435.563).
  - MCOs, or contractors financially tied to them, may not determine CE compliance ([CIB 11/18/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).
- **Hold-harmless (SMD 26-006):**
  - Optional through 6/30/2027, covering applications received and renewals initiated through that date.
  - The state must still assess CE for everyone and may only suspend CE-based adverse actions.
  - Must be part of a CMS-approved mitigation plan.
  - Those determinations are not PERM/MEQC errors.
  - Early-adopter report: CT, NY, KY, MD, MA and OR announced use ([HFMA](https://www.hfma.org/payment-reimbursement-and-managed-care/medicaid-work-requirements-2027-enforcement/)) [secondary source].
- **Funding:** $200M Government Efficiency Grants for FY2026 for systems ([CIB 11/18/2025 App. B](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)).

**CE data model:**
- `CEStatus` per person per month: applicable? excluded (reason code + evidence source + verified date + next reverification)? deemed (reason)? compliant (method: hours / income / education / seasonal / combination), hours by activity, data source.
- `Activity` records: employer/organization, dates, hours, verifier contact.
- `MedicalFrailtyEvidence`: diagnosis codes from claims, attestation date, Part 2 consent flag.
- `HardshipEvent` (county FIPS, declaration ID, period).
- `NoncomplianceNotice` (sent, received+5, due, outcome).
- Monthly CMS reporting extracts.
- Ingest: payroll/wage feeds, SNAP work-registrant status, TANF compliance, VA disability rating, school enrollment (half-time), county unemployment and FEMA declarations, MMIS claims and encounters.

### 5.2 Other §§711xx eligibility-system provisions

| Section | Provision | Effective | System implication |
|---|---|---|---|
| 71101 | MSP rule moratorium | 7/4/2025–9/30/2034 | Use CFR as of 11/16/2023 for the suspended MSP sections. |
| 71102 | 2024 E&E rule moratorium | 7/4/2025–9/30/2034 | Use CFR as of 6/2/2024 / the IFR-restored text. |
| 71103 | Address updates; interstate duplicate check | 1/1/2027; 10/1/2029 | Address sources, NCOA, MCO feeds; national system feed (SSN). |
| 71104 | Quarterly DMF check | 1/1/2027 | DMF interface; auto-disenroll workflow. |
| 71105 | Provider DMF quarterly | 1/1/2028 | MMIS/provider. |
| 71106 | Eligibility error-rate disallowance (>3%) | FY2030 | PERM accuracy, audit trail. |
| 71107 | 6-month renewals for the VIII group | Renewals scheduled ≥1/1/2027 | Per-group period lengths. |
| 71108 | Home equity cap $1M (non-agricultural) | 1/1/2028 | Home equity value + agricultural zoning flag. |
| 71109 | FFP for full benefits only for citizens/nationals, LPRs, Cuban/Haitian entrants, COFA | 10/1/2026 | Immigration status/category detail from SAVE; refugee/asylee/parolee → emergency-only unless otherwise eligible; CHIPRA 214 exception; T-MSIS updates ([SHO 26-001](https://www.medicaid.gov/federal-policy-guidance/downloads/sho26001.pdf)). |
| 71110 | Emergency Medicaid at regular FMAP (not 90%) | 10/1/2026 | FMAP claiming category for emergency-only VIII-like people. |
| 71112 | Retro 1 month (VIII) / 2 months (others); CHIP retro ≤2 months | Applications ≥1/1/2027 | Group-dependent retro window keyed to the application date. |
| 71118 | 1115 budget neutrality certified by the OACT | 1/1/2027 | — |
| 71119 | Community engagement | 1/1/2027 (good-faith ≤12/31/2028; hold-harmless option ≤6/30/2027) | §5.1 above. |
| 71120 | Mandatory cost sharing for VIII >100% FPL, ≤$35/service, 5% family cap, exemptions (primary care, behavioral health, FQHC, RHC, CCBHC; AI/AN) | 10/1/2028 | Keep %FPL per person/month; cost-sharing flag to MMIS; 5% aggregate cap tracking. |
| 71121 | New §1915(c) HCBS waiver option | 7/1/2028 | — |

Source for all rows: [CIB 11/18/2025 App. A](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf).

---

## 6. Medicare-related programs

### 6.1 Medicare entitlement (SSA determines)

- **Part A:**
  - premium-free at 65 with 40 quarters (own or spouse's);
  - after 24 months of SSDI/RRB disability entitlement;
  - ESRD (dialysis or transplant);
  - ALS waives the 24-month wait.
- Premium Part A (Part A buy-in) for others 65+. **Part B** is voluntary, with enrollment periods.
- Sources: [42 CFR 406 subpart B](https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-B/part-406/subpart-B), [42 CFR 407](https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-B/part-407).
- The state receives entitlement data through **BENDEX** (Title II and Medicare entitlement data: payment status, benefit amounts, entitlement and termination dates, health-insurance data), **SDX** (SSI/Title XVI records) and **SVES/SOLQ** (SSN verification, real-time Title II/XVI). All run under signed SSA agreements ([POMS DX 00201.010](https://secure.ssa.gov/POMS.NSf/lnx/2400201010); [POMS GN 03314.155](https://secure.ssa.gov/POMS.NSF/lnx/0203314155); [BENDEX manual](https://www.ssa.gov/dataexchange/documents/BENDEX%20MANUAL%202016.pdf)).
- **Data model:** MBI and legacy HICN; Part A entitlement start/end and reason (age/disability/ESRD); premium-free-A flag; Part B enrollment start/end; Part D/LIS status; SSDI and SSI indicators.

### 6.2 Medicare Savings Programs (SSA §1905(p), §1902(a)(10)(E))

- **QMB:** ≤100% FPL; pays Parts A and B premiums and cost sharing.
- **SLMB:** 100–120% FPL; pays the Part B premium.
- **QI:** 120–135% FPL; pays the Part B premium. Block grant (SSA §1933), first come first served.
- **QDWI:** ≤200% FPL; pays the Part A premium for working disabled people who lost premium-free A.
- Resources: three times the SSI limit for QMB/SLMB/QI (CPI-indexed since 2010). QDWI uses 2× SSI ($4,000 / $6,000).
- Sources: [SSA §1905](https://www.ssa.gov/OP_Home/ssact/title19/1905.htm); [CIB 12/9/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib12092025.pdf).

**2026 federal limits** ([Medicare.gov](https://www.medicare.gov/medicare-savings-programs); [CIB 12/9/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib12092025.pdf)):

| Program | Monthly income, individual / couple | Resources, individual / couple |
|---|---|---|
| QMB | $1,350 / $1,824 | $9,950 / $14,910 |
| SLMB | $1,616 / $2,184 | $9,950 / $14,910 |
| QI | $1,816 / $2,455 | $9,950 / $14,910 |
| QDWI | $5,405 / $7,299 | $4,000 / $6,000 |

Medicare.gov's figures appear to include the $20 general income exclusion; AK and HI are higher. States may use §1902(r)(2) to disregard more or drop the asset test.

**Other MSP rules:**
- QMB is effective the month after the determination, with no retro coverage (CIB 11/18/2026 fn. 2).
- SSI recipients with Part A must be **auto-enrolled into QMB** (§435.909(b)(1), in force since 10/1/2024) ([eCFR §435.909](https://www.ecfr.gov/current/title-42/section-435.909)).
- **LIS leads:** SSA transmits LIS application data, which states must treat as an MSP application (SSA §1935(a)(4)). The 2023 regulatory refinements are suspended but the statute is not ([CIB 11/18/2025 App. E](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11182025.pdf)). Details in §6.2.1 (#215).
- QI continued funding beyond the current appropriation: [unverified] (no 2026 extension located).

#### 6.2.1 The LIS leads exchange (#215, research of 2026-12-18)

- **What and how.** SSA sends an "MSP application file" "Monday through Friday, excluding Federal holidays, once SSA has adjudicated the LIS application", to the agency that receives BENDEX, by ConnectDirect or Cyberfusion on existing dedicated lines, under each State's data exchange agreement with SSA ([SMDL #10-003, 2010-02-18](https://www.medicaid.gov/Federal-Policy-Guidance/downloads/SMD10003.PDF); [CMS Pub. 100-24 ch. 2 §2.4.2.5](https://www.cms.gov/files/document/chapter-2-data-exchange-processes.pdf); POMS [HI 00815.024](https://secure.ssa.gov/poms.nsf/lnx/0600815024)). No record is sent when the person is already deemed, the application is a duplicate, or LIS was denied for non-residence.
- **Layout, public.** SMDL #10-003 Appendix A: a fixed 1000-byte record with positions and COBOL types. Applicant and spouse SSN, HICN, name, DOB, burial exclusion; gender (applicant only); address and phone; subsidy approved, decision and effective dates, resource level, income as % FPL, premium subsidy %; up to four denial codes (`NAB`, `FTC`, `RES`, `INC`); **Application Date (489-496)**; the "YES on Question 3" flag (497); bank, investments, cash, real estate; household size; five unearned-income amounts; wages and self-employment for applicant and spouse. Figures are before SSI exclusions. SSA's 2025 "LIS Data For MSP" ([Wayback copy](http://web.archive.org/web/20260614102846/https://www.ssa.gov/dataexchange/documents/LIS%20record.pdf)) lists the same fields in words, without positions; subsidy % is only 0 or 100 since 2024. **Not public:** the data exchange agreements, current byte positions and number encoding, header/trailer records, the period of the wage fields, and any test file.
- **Objection.** SSA-1020 question 15: "No, do not send the information to the State." An objection means **no record is sent**; neither layout has a consent field. A person who answers question 3 (resources too high) and stops is still sent, with flag 497 = `Y` and no income or resources.
- **Processing (CMS).** Every lead must be adjudicated, LIS denials included; contact the person for what is missing; no wet signature; "States are not required to separately verify income and resources that are reported by SSA"; the LIS filing date is the application date for the effective date, but 1902(e)(8) bars protecting it for QMB (SMDL #10-003). Use the lead "to the maximum extent possible", ask only for what it lacks; a blank application or how-to-apply letter does not meet the statute ([CIB 2021-11-01](https://www.medicaid.gov/federal-policy-guidance/downloads/cib11012021.pdf), relying on 435.952(c), not suspended). CMS Pub. 100-24 ch. 1 §1.6.2.3 ([Transmittal 7, 2025-01-16](https://www.cms.gov/files/document/r7spmp.pdf)) lists seven steps due 2026-04-01; it rests on the suspended 435.911(e), and whether CMS withdrew it is unknown.
- **Matching** a lead to an existing person or case: no federal guidance found.
- **Built (#215):** [lis-leads.md](../architecture/lis-leads.md).
- **Rhode Island.** 210-RICR-40-05-1 §1.7.3(A)(2) ("SSA transmits data from the Extra Help application decision to the state to initiate an application for the MPPP") and §1.7.1(A)(2)(d) (Extra Help recipients "are automatically eligible for the MPPP"). No EOHHS procedures found.

### 6.3 Part D Low-Income Subsidy (Extra Help), 42 CFR 423 subpart P

- Since **1/1/2024 (Inflation Reduction Act), full LIS covers income below 150% FPL** with resources at or below the former "partial" limit (§423.773(b), (d)). The partial tier is eliminated ([eCFR §423.773](https://www.ecfr.gov/current/title-42/section-423.773)).
- **Deemed LIS:** full-benefit duals, SSI recipients and MSP (QMB/SLMB/QI) enrollees. Deemed for the rest of the year, or through the next year if deemed July–December (§423.773(c)).
- 2026 resource limits: $16,590 individual / $33,100 couple, or **$18,090 / $36,100 including the $1,500-per-person burial allowance** (adjustment 3.01%) ([CMS CY2026 LIS resource memo](https://www.cms.gov/files/document/cy2026-lis-resource-limits-memo.pdf); [POMS HI 03030.025](https://secure.ssa.gov/poms.nsf/lnx/0603030025)).
- 2026 income: $23,940/year individual ($1,995/month) ([Medicare.gov Extra Help](https://www.medicare.gov/extrahelp)).
- The state may take LIS applications (§423.774 [unverified section text]). SSA does most LIS determinations.

### 6.4 State buy-in and the MMA file

- **Buy-in** (SSA §§1843 Part B, 1818(g) Part A; Part A "group payer" alternative).
- States send accretion, deletion and change records to the CMS **Third Party System (TPS)**. TPS returns response files and a **monthly billing file**. TPS updates the CMS **Enrollment Database (EDB)** daily, and EDB/TPS exchange daily with SSA's **Master Beneficiary Record**.
- Rules include "Part B before Part A" for QMB accretions, buy-in states vs. group-payer states, SSA-initiated SSI accretions (code 1167), and closed-period buy-in.
- Sources: [State Buy-in Manual ch. 2](https://www.cms.gov/files/document/chapter-2-data-exchange-processes.pdf); [ch. 4 codes](https://www.cms.gov/files/document/chapter-4-code-descriptions.pdf).
- The CMS Interoperability rule (CMS-9115-F, [85 FR 25510](https://www.govinfo.gov/content/pkg/FR-2020-05-01/html/2020-05050.htm), effective 6/30/2020) made **daily** buy-in exchange and **daily** MMA updates mandatory, both from **4/1/2022**:
  - The MMA date is in the rule text itself ([42 CFR 423.910(d)(2)(ii)](https://www.ecfr.gov/current/title-42/section-423.910)): "For the period beginning April 1, 2022, States must submit the file at least monthly and must submit updates to that file on a daily basis".
  - For buy-in, [42 CFR 406.26(a)(1)(i)](https://www.ecfr.gov/current/title-42/section-406.26) and [407.40(c)(4)](https://www.ecfr.gov/current/title-42/section-407.40) carry no date. The date is in the preamble (85 FR 25513).
  - "Daily" is "every business day", and a day with nothing to send needs no file (85 FR 25571-25572).
  - Checked 2026-12-23 (#52). The earlier note that daily MMA began 4/1/2023 was wrong.
- **Built (#52):** the buy-in exchange, [buy-in.md](../architecture/buy-in.md), from CMS Pub. 100-24 ch. 1-4 (Rhode Island: agency codes `S41` and `410`, a Part A buy-in State, Part B group cash assistance and MSPs, ch. 1 Appendix 1.D).
- **MMA ("State Phase-Down") file:**
  - A monthly full file of all full and partial duals, plus daily change files and retro records.
  - Used for Part D auto-enrollment, LIS deeming, D-SNP eligibility and Clawback.
  - Layout in the [MAPD State User Guide](https://www.cms.gov/files/document/mapd-state-user-guide.pdf), v13.0 (11/19/2025), §7. It is public:
    - Every record is 180 bytes: a header (`MMA`, the State's code, the month and year), a `DET`/`PRO`/`LIS` record for each person and month, and a trailer (`TRL`, the count).
    - Each record is about one month. There is no start or end date: the end of dual status is an `N` record for the month.
    - CMS takes retroactive records up to 36 months back without the MMCO's approval (§5.2).
    - The response file is 4,000 bytes a record (§8).
  - Built in #52: [mma.md](../architecture/mma.md).
  - Source: [CMS MMCO technical instructions (10/3/2024)](https://www.cms.gov/Medicare-Medicaid-Coordination/Medicare-and-Medicaid-Coordination/Medicare-Medicaid-Coordination-Office/Downloads/MMCO_DualEligibleDefinition.pdf).

### 6.5 Dual-eligible codes (MMA / T-MSIS `DUAL-ELIGIBLE-CODE`)

| Code | Category | Full/partial |
|---|---|---|
| 00 | Not dual | — |
| 01 | QMB only | Partial |
| 02 | QMB Plus (QMB + full Medicaid) | Full |
| 03 | SLMB only | Partial |
| 04 | SLMB Plus | Full |
| 05 | QDWI | Partial |
| 06 | QI | Partial |
| 08 | Other full-benefit dual (e.g., medically needy, 300% special income) | Full |
| 09 | Other (CMS approval only) | — |
| 10 | Separate CHIP + Medicare | — |

**On the MMA file only 01-06 and 08 are valid** (MAPD State User Guide v13.0 §5.7): "Dual status codes 09/99 (unknown) are not valid codes to submit on the MMA Request file … A record should always contain a valid dual-status code (01, 02, 03, 04, 05, 06, and 08)". The guide also lists the full-benefit codes: "02, 04, and 08", and the partial ones, "01, 03, 05, and 06". The 09 and 10 above are T-MSIS codes.

Sources: [T-MSIS dual guidance](https://www.medicaid.gov/tmsis/dataguide/t-msis-coding-blog/cms-guidance-reporting-expectations-for-dual-eligible-beneficiaries-updated/); [MMCO definitions](https://www.cms.gov/Medicare-Medicaid-Coordination/Medicare-and-Medicaid-Coordination/Medicare-Medicaid-Coordination-Office/Downloads/MMCO_DualEligibleDefinition.pdf).

- T-MSIS eligibility groups: 23 QMB-only, 24 QDWI, 25 SLMB-only, 26 QI.
- `RESTRICTED-BENEFITS-CODE` 3 = partial dual.
- The MMA file and T-MSIS dual codes should reconcile (crosswalk in T-MSIS DD Appendix M).

**Design consequence:** dual code is **derived monthly** from the combination of MSP group + full-Medicaid group + Medicare entitlement. It must be emitted identically to the MMA file, the buy-in file and T-MSIS.

---

## 7. 2026 federal figures (reference table)

| Figure | 2026 value | Source |
|---|---|---|
| FPL, 48 states + DC | $15,960 (1); $21,640 (2); $27,320 (3); $33,000 (4); +$5,680 each additional | [91 FR 1797, 1/15/2026](https://www.govinfo.gov/content/pkg/FR-2026-01-15/html/2026-00755.htm) |
| FPL, Alaska / Hawaii (1 person) | $19,950 / $18,360 (+$7,100 / +$6,530) | same |
| SSI FBR | $994 individual / $1,491 couple | [CIB 4/27/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib04272026.pdf) |
| SSI resources | $2,000 / $3,000 | same |
| 300% special income level | $2,982 | same |
| SGA | $1,690 (blind $2,830) | same |
| Part B standard premium / deductible | $202.90 / $283 | [CMS fact sheet](https://www.cms.gov/newsroom/fact-sheets/2026-medicare-parts-b-premiums-deductibles); [90 FR (11/19/2025)](https://www.govinfo.gov/content/pkg/FR-2025-11-19/html/2025-20251.htm) |
| MSP resources (QMB/SLMB/QI) | $9,950 / $14,910 | [CIB 12/9/2025](https://www.medicaid.gov/federal-policy-guidance/downloads/cib12092025.pdf) |
| MSP income | see §6.2 | [Medicare.gov](https://www.medicare.gov/medicare-savings-programs) |
| LIS resources | $16,590 / $33,100 ($18,090 / $36,100 with burial) | [CMS memo](https://www.cms.gov/files/document/cy2026-lis-resource-limits-memo.pdf) |
| LIS income | <150% FPL ($1,995/month individual gross) | [Medicare.gov](https://www.medicare.gov/extrahelp) |
| Spousal impoverishment | CSRA $32,532–$162,660; MMMNA max $4,066.50; MMMNA min $2,705 (7/1/2026); housing $811.50 | [CIB 4/27/2026](https://www.medicaid.gov/federal-policy-guidance/downloads/cib04272026.pdf) |
| Home equity | $752,000–$1,130,000 (cap $1M from 2028) | same; CIB 11/18/2025 |
| CE income test | $580/month (federal min wage × 80) | [CMS fact sheet](https://cms.gov/newsroom/fact-sheets/medicaid-community-engagement-requirement-certain-individuals-interim-final-rule-comment-period-cms) |

The figures in this table, plus 2024, 2025 and 2027 values and Part A premiums, are encoded with exact citations in `api/params/federal/` (#24); see `api/params/README.md`. 2027: SSI FBR $1,029 / $1,544, Part B premium $209.40, CSRA $33,744 to $168,720, MSP resources $10,320 / $15,470 and LIS resources $17,210 / $34,340, each read on its primary source.

---

## 8. CMS system requirements for E&E systems

### 8.1 42 CFR 433.112: conditions for 90% enhanced FFP (DDI)

Source: [eCFR §433.112](https://www.ecfr.gov/current/title-42/section-433.112), retrieved 2026-12-09; last amended 89 FR 80069 (10/2/2024). 75% FFP for operations is under §433.116. Key conditions in (b):
- **(5)** the state owns software built with 90% FFP;
- **(6)** HHS has a royalty-free, non-exclusive, irrevocable license to reproduce, publish and use it;
- **(10)** a modular, flexible approach with open interfaces and exposed APIs, and **business rules separated from core code, available in human- and machine-readable formats**;
- **(11)** align to and advance in MITA maturity;
- **(12)** ONC (45 CFR 170), HIPAA, Section 508 / civil rights, ACA §1561, and Core Set reporting standards;
- **(13)** "**promote sharing, leverage, and reuse of Medicaid technologies and systems within and among States**";
- **(14)** accurate, timely determinations;
- **(15)** transaction data and reports for evaluation and transparency;
- **(16)** seamless coordination with the Marketplace, the **Federal Data Services Hub**, HIEs, public health and human services;
- **(17)** E&E MAGI functionality proven by performance testing;
- **(18)** mitigation plans;
- **(20)** documentation sufficient for operation by a variety of contractors;
- **(21)** minimize the cost of moving to alternate hardware/OS (i.e., avoid lock-in).

On open source: CMS reuse guidance lists "open source, license-free MES modules that are sharable with other states" as a reuse example ([SMD 18-005](https://www.medicaid.gov/federal-policy-guidance/downloads/smd18005.pdf), per search summary). CMS states it gives no preference to COTS over other MITA-compliant solutions such as open source (a 2016 SMD letter, likely [SMD 16-004](https://www.medicaid.gov/federal-policy-guidance/downloads/SMD16004.pdf) or [SMD 16-009](https://www.hhs.gov/guidance/sites/default/files/hhs-guidance-documents/CMS/smd16009.pdf), per search summary) [both secondary summaries; letter numbers unverified]. **Implication:** an open-source, rules-as-data E&E with documented APIs maps directly onto (b)(5), (6), (10), (13), (20) and (21).

### 8.2 Streamlined Modular Certification (SMC)

- SMC was introduced by [SMDL #22-001](https://www.medicaid.gov/federal-policy-guidance/downloads/smd22001.pdf) (4/2022) and replaced MEET/MECT.
- **Process:** APD (with CEFs + CMS-required outcomes + state outcomes + metrics) → Intake Form → **Operational Readiness Review** → **Certification Review** ([SMC process](https://cmsgov.github.io/CMCS-DSG-DSS-Certification/SMC%20Process)). Metrics are reported monthly while receiving 75% FFP.
- **ORR entry criteria:** go-live date, UAT completion, security assessment report, pen test, **Authority to Connect (ATC) to the CMS Hub letter (E&E)**, POA&M.
- **CR entry criteria:** Operational Report Workbook, System Acceptance Letter, T-MSIS Outcomes-Based Assessment compliance.

**CMS-required E&E outcomes, EE1–EE27** ([SMC E&E outcomes](https://cmsgov.github.io/CMCS-DSG-DSS-Certification/Outcomes%20and%20Metrics/Eligibility%20and%20Enrollment%20(EE))):

| ID | Outcome |
|---|---|
| EE1 | Multi-channel intake |
| EE2 | Dynamic online application |
| EE3 | Auto-enrollment (SSI 1634, deemed newborns) |
| EE4 | Correct MAGI and non-MAGI income and household computation |
| EE5 | Real-time electronic verification ("no touch") |
| EE6 | 45/90-day timeliness |
| EE7 | Reasonable opportunity period |
| EE8 | Enrollment pending SSN verification |
| EE9–10 | System-generated notices; preferred channel |
| EE11 | Prompt transmission to MMIS |
| EE12 | Presumptive eligibility |
| EE13–14 | Ex parte renewal; pre-populated forms |
| EE15–16 | Eligibility hierarchy to the most advantageous group; accurate category and FMAP |
| EE17 | Incarceration suspension |
| EE18 | Emergency Medicaid |
| EE19–20 | Retro coverage and effective dates |
| EE21 | Multi-benefit pend independence |
| EE22–25 | FFE/SBE account transfers and MEC check |
| EE26 | Accessibility and LEP |
| EE27 | Appeals |

- Evidence includes PERM results, attestations, test results and sub-production demos.
- **Gap to note:** EE19 still says "up to three months" retro and EE13 says "annual renewals". Both must be reconfigurable for the 2027 changes. CMS has not (in sources found) published CE-specific SMC outcomes [unverified whether added].

### 8.3 MITA 3.0 → MITA 4.0

- **MITA 3.0** (2012–2014) remains "the latest major release" ([MITA governance site](https://cmsgov.github.io/Medicaid-Information-Technology-Architecture-MITA)).
- Its Eligibility & Enrollment Management business area covers processes such as Determine Eligibility, Enroll Member, Disenroll Member, Inquire Member Eligibility, and Manage Applicant/Member Communication ([MITA 3.0 framework](https://www.medicaid.gov/medicaid/data-systems/medicaid-information-technology-architecture/medicaid-information-technology-architecture-framework/index.html)) [process list from prior knowledge; titles not re-verified].
- **MITA 4.0:** CMS's August 2025 MESC presentation shows drafting the "initial iteration of MITA 4.0 framework" from Q3 2025 to Q3 2026, a state pilot, a new maturity model (with the NextGen workgroup) and an updated State Self-Assessment ([MESC 2025 deck](https://cmsgov.github.io/Medicaid-Information-Technology-Architecture-MITA/presentations/MESC%202025%20Presentation_August_2025.pdf); [MITA 4.0 overview](https://cmsgov.github.io/Medicaid-Information-Technology-Architecture-MITA/MITA_4.0_Initiative_Overview.html)).
- A final published MITA 4.0 framework was **not found** as of this research [unverified whether released in late 2026].

### 8.4 T-MSIS: eligibility (ELG) file feed

- The E&E system (or the data warehouse fed by it) must populate the T-MSIS **Eligible file**: segments ELG00001–ELG00022 ([T-MSIS ELG layout](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/)).
- **ELG00002 Primary Demographics** ([layout](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/primary-demographics-eligibility/)): name, DOB, **date of death**, sex.
- **ELG00003 Variable Demographics** ([layout](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/variable-demographics-eligibility/)):
  - marital status;
  - **SSN + SSN-verification flag**;
  - income code;
  - veteran indicator;
  - **citizenship indicator + verification flag**;
  - **immigration status + verification flag + five-year-bar end date**;
  - English proficiency and preferred language;
  - **household size**;
  - pregnancy indicator;
  - **Medicare HICN and MBI**;
  - CHIP code;
  - **eligible FPL percentage**;
  - application signature date.
- **ELG00005 Eligibility Determinants** ([layout](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/eligibility-determinants/)):
  - **DUAL-ELIGIBLE-CODE**;
  - primary-eligibility-group indicator;
  - **ELIGIBILITY-GROUP** (a new segment whenever it changes);
  - level of care;
  - SSDI/SSI indicators and SSI status;
  - state-specific group;
  - conception-to-birth indicator;
  - termination reason;
  - **RESTRICTED-BENEFITS-CODE**;
  - TANF cash;
  - effective and end dates;
  - **redetermination date**;
  - eligibility extension code;
  - **continuous-eligibility code**;
  - income-standard code.
- Other segments: contact info (ELG00004), MFP, waivers, LTSS, **managed care** (ELG00014), race/ethnicity (ELG00015–16), disability (ELG00017), enrollment time spans (ELG00021) and identifiers (ELG00022).
- From 10/1/2026, states must report **who is an FFP-eligible noncitizen** and who is emergency-only. A Data Guide update is pending ([SHO 26-001](https://www.medicaid.gov/federal-policy-guidance/downloads/sho26001.pdf)). CE monitoring data goes under §435.562 through formats CMS specifies.

---

## 9. Master rule table: citations, dates, data-model and rules-engine implications

| # | Rule | Citation | Effective / compliance | Required data elements | Rules-engine implication |
|---|---|---|---|---|---|
| 1 | MAGI household | §435.603(f) | 1/1/2014 | Expected filer status per tax year; filing status; expected claimer and claimed list; relationships (spouse/parent/child/sibling incl. step/half/adopt); co-residence; custody/most-nights; age; FT student; pregnancy + expected children | Per-person household derivation; state options (age 19 vs. 21; pregnant-woman count) as configuration |
| 2 | MAGI income | §435.603(d)–(e),(h),(i) | 1/1/2014 | Income by IRS category incl. non-taxable SS, tax-exempt interest, foreign income; lump sums; scholarships; AI/AN exclusions; deductions; "expected to be required to file" | Current-month vs. projected-annual budgeting; dependent-income exclusion via filing thresholds by year; 36B fallback |
| 3 | 5% disregard | §435.603(d)(4) | 1/1/2014 | Family size, FPL table by year | Apply only at the highest-standard group test |
| 4 | Adult group | §435.119; §1902(a)(10)(A)(i)(VIII) | 2014; CE add-on 7/31/2026 | Age; pregnancy; Medicare A/B entitlement dates; other-group eligibility | Must exclude Medicare-entitled people; triggers CE and 6-month renewal |
| 5 | Child 12-month CE | §1902(e)(12); §§435.926, 457.342 | 1/1/2024 | CE start/end; exception reason | Suppress change-driven terminations except the 5 reasons |
| 6 | Non-MAGI SSI methods | §§435.601–.602; 20 CFR 416 K, L | ongoing | SSI income classes; ISM; deeming; resources by type/value/ownership | Second methodology; (r)(2) disregards as configuration |
| 7 | Medically needy | §§435.301, .811–.831 | ongoing; projected expenses option in force | MNIL; incurred/projected expenses; budget periods | Spend-down ledger; retro ≤2 months from 2027 |
| 8 | Spousal impoverishment | SSA §1924 | annual (1/1; MMMNA and housing 7/1) | Snapshot date; combined resources; CS income; shelter costs; dependents | CSRA/spousal share; CSMIA; excess shelter |
| 9 | Transfer penalty | SSA §1917(c) | ongoing | Transfers in 60 months; FMV; compensation; exempt reasons; penalty divisor | Penalty start/end; hardship |
| 10 | Home equity | SSA §1917(f); P.L. 119-21 §71108 | 2026: $752K–$1.13M; $1M cap from 1/1/2028 | Home FMV; encumbrances; ownership share; agricultural-zoning flag; spouse/child in home | Effective-dated thresholds by land type |
| 11 | PETI | §§435.725–.726, .832 | ongoing | PNA; allowances; incurred medical | Monthly patient liability to MMIS |
| 12 | Application | §435.907; §435.910 | IFR-restored text through 10/1/2034 | Channel; signature; SSN (applicants only); authorized representative | No interview for MAGI |
| 13 | Verification | §§435.940–.956; Hub §435.949 | ongoing; 2024 asset and ROP changes in force; §435.407 change suspended | Source, date and result per fact; reasonable-compatibility threshold; ROP start/end; SAVE case IDs | Data-first, reasonable-compatibility engine; verification plan as configuration |
| 14 | Timeliness | §435.912 | IFR text; sunset 10/1/2034 | App date; disability flag; notice date; delay reason | 45/90-day clocks; CE 30-day exception |
| 15 | Retro coverage | §435.915; SSA §1902(a)(34) as amended | ≤3 months (apps before 2027); 1 month VIII / 2 months others (apps ≥1/1/2027) | App date; service months; group per retro month | Window keyed to application date and group |
| 16 | Renewal | §435.916 (2023 text); SSA §1902(e)(14)(L) | 12 months; VIII 6 months for renewals scheduled ≥1/1/2027; SPA by 3/31/2027 | Period start/end; renewal initiation; scheduled-on date; ex parte result; 30-day form; 90-day reconsideration | Group-specific period length; Option 1/2 transition logic |
| 17 | Notices / hearings | §§431.206–.246; 435.917–.918 | ongoing | Notice type, dates, reasons, citations; hearing request date; aid-paid-pending | 10-day advance notice; 90-day / 7-working-day expedited decisions |
| 18 | Presumptive eligibility | §§435.1100–.1110 | ongoing | Qualified entity; PE date; full-app filed date | PE end = last day of next month or decision date |
| 19 | Address hygiene | SSA §1902(a)(88), (vv) | 1/1/2027 | Address history and source; NCOA/USPS/MCO feeds | In-state update options; out-of-state RFI → notice |
| 20 | DMF check | SSA §1902(a)(89) | Quarterly from Q1 2027 | DMF match; date of death; reversal | Auto-disenroll prospectively; reinstate retroactively if wrong |
| 21 | Interstate duplicates | §71103 | 10/1/2029 | SSN; enrollment spans | Monthly national match |
| 22 | Noncitizen FFP | SSA §1903(v)(5); §2107(e)(1)(R) | 10/1/2026 | Immigration status and category (LPR, Cuban/Haitian entrant, COFA, refugee, asylee, parolee, etc.); status history; entry date; 5-year-bar date; CHIPRA 214 election; emergency-only flag | Full vs. emergency-only benefit level; T-MSIS FFP-eligible flag |
| 23 | Community engagement | SSA §1902(xx); §§435.550–.563 | Eff. 7/31/2026; enforce 1/1/2027; hold-harmless ≤6/30/2027; good-faith ≤12/31/2028; 2028 documentation rules | See §5.1 CE data model | Monthly CE status; look-back 1–3 months; 30-day noncompliance; exemption hierarchy |
| 24 | Expansion cost sharing | SSA §1916(k) | 10/1/2028 | %FPL; service category; AI/AN; family 5% cap | Flag to MMIS |
| 25 | MSP | SSA §§1905(p), 1902(a)(10)(E); §435.909(b) | ongoing; SSI→QMB auto 10/1/2024 | Medicare A/B; MBI; income/resources (SSI method); LIS leads | QMB month-after effective date; QI funding cap |
| 26 | LIS | 42 CFR 423 subpart P; §423.773 | Full LIS <150% FPL since 1/1/2024 | Deemed status source | Deemed LIS for duals; leads → MSP application (§1935(a)(4)) |
| 27 | Buy-in / MMA | SSA §§1843, 1818(g); State Buy-in Manual; MAPD State User Guide | Daily exchanges | Accretion/deletion transactions; dual codes; billing reconciliation | Consistent dual-code derivation across MMA, buy-in and T-MSIS |
| 28 | Enhanced FFP | §433.112(b) | ongoing | — (architecture) | Modular, open APIs, rules separate from code, reuse, state-owned software |
| 29 | SMC | SMDL 22-001; SMC E&E outcomes | ongoing | Metrics (ex parte %, timeliness, notices, ATs) | Built-in metric instrumentation |
| 30 | T-MSIS | §1903(r); T-MSIS DD v4 | monthly | ELG segments (see §8.4) | Emit effective-dated eligibility segments |

---

## 10. Open questions / items to verify

1. Whether CMS published a final §435.915 rule before 1/1/2027 (the deck says it "intends to propose").
2. Whether CMS appealed *Massachusetts v. Oz* or issued a CE final rule. Also the status of *Taylor v. Kennedy* (D. Md.) ([Morgan Lewis](https://www.morganlewis.com/pubs/2026/11/medicaid-work-requirements-remain-on-track-despite-partial-vacatur)).
3. Contents of the 12/08/2026 CMS "Community Engagement & Inmates" deck and the 9/08/2026 Medical Frailty deck ([CMS CE resources page](https://www.medicaid.gov/resources-for-states/working-families-tax-cut-legislation/community-engagement)). Not reviewed.
4. T-MSIS Data Guide changes for FFP-eligible noncitizens and CE reporting (pending per SHO 26-001).
5. Final MITA 4.0 release status.
6. QI appropriation for 2027; 2026 Part A premium amounts; 2026 IRS filing thresholds.
7. Exact current text of §423.910(d) (daily MMA) and §435.1103.
