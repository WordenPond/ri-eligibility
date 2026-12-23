# Track 03: SNAP eligibility, federal rules and Rhode Island policy choices

Research date: 2026-12-11. Scope: what an open-source eligibility and enrollment (E&E) system for Rhode Island needs to implement SNAP intake, determination, benefit calculation, certification, recertification, and federal reporting.

**Conventions**
- Each factual claim carries a source URL. "[unverified]" means I could not confirm the claim against a primary source. "[secondary]" means the claim rests only on a press, advocacy, or third-party source.
- USDA renamed FNS the **Food and Nutrition Administration (FNA)** in 2026, and FNS URLs now redirect to `fna.usda.gov`. Both names appear below. Source: https://www.fna.usda.gov/snap/qc/per ; RI regulation amendment note, "Updated Food and Nutrition Service (FNS) acronym to Food and Nutrition Administration (FNA)" (https://rules.sos.ri.gov/regulations/Part/218-20-00-1).
- USDA now calls P.L. 119-21 (H.R.1, "One Big Beautiful Bill Act", OBBB) the **"Working Families Tax Cut Act"**. Its SNAP sections are 10101–10108. Source: https://www.fna.usda.gov/working-families-tax-cuts
- **eCFR caveat, important for implementers.** As of the 2026-12-09 eCFR, 7 CFR has **not** been conformed to P.L. 119-21. Examples: 273.24(c)(1) still exempts people aged "55 years of age or older", and 273.9(d)(6)(ii)(C) still lists internet as an allowable utility cost. The statute is self-executing and controls. Implement from the statute, FNA memos, and the RI regulation, and do not rely on 7 CFR text alone. Sources: https://www.ecfr.gov/current/title-7/section-273.24 ; https://www.ecfr.gov/current/title-7/section-273.9

**Primary RI source.** 218-RICR-20-00-1, *Supplemental Nutrition Assistance Program*. The active rule is the Direct Final Amendment **effective 10/25/2026**, which adopts the FY2027 COLA. Amendment history: emergency rules 10/29/2025 and 11/05/2025 (H.R.1 implementation), amendments 04/05/2026 and 10/25/2026. https://rules.sos.ri.gov/regulations/Part/218-20-00-1

---

## 0. Executive summary for system designers

1. **RI uses BBCE for all households, with no asset test.** The gross limit is 185% FPL, or 200% FPL when the household has an elderly or disabled member (RI Tables IV and V). BBCE is conferred by the "RI DHS TANF Information Publication". Sources: https://www.fna.usda.gov/snap/broad-based-categorical-eligibility ; https://rules.sos.ri.gov/regulations/Part/218-20-00-1 (§1.5.1, §1.15)
2. **Reporting:** RI uses **simplified reporting** with 12-month certification and an Interim Report in month 6 for most households. Households that are all elderly or disabled with no earned income (ESAP) are **change reporters** with **36-month** certification and no recertification interview. Migrant and seasonal farmworker households are change reporters with 24-month certification. Source: RI §1.8, §1.13 (URL above).
3. **Utilities:** RI is a mandatory **HCSUA-only** state. It has no BUA/LUA, plus a Standard Telephone Allowance. Values: **SUA $844 (FY2026) → $874 (FY2027); TUA $27 → $28.** Since **Nov 1, 2025**, households without an elderly or disabled member must show an actual heating or cooling bill, and LIHEAP receipt alone no longer qualifies them (H.R.1 §10103). Sources: FNA FY26 SUA table https://www.fna.usda.gov/sites/default/files/resource-files/2026-05-21-SUA-Table-FY26.xlsx ; RI §1.5.7(C); https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates
4. **RI Standard Medical Deduction (SMD) is $183.** Elderly and disabled households with more than $35 in verified medical costs get $183. They may claim actual costs instead if those exceed $218. Source: RI §1.5.7(B).
5. **FY2027 federal values (Oct 1, 2026):** maximum allotment $306 for 1 person and $1,023 for 4; standard deduction $217/$217/$217/$229/$268/$308; shelter cap $769; homeless shelter deduction $205.66; minimum benefit $24 (corrected in #34: 7 CFR 273.10(e)(2)(ii)(C) sets it at 8% of the one-person maximum, rounded to the nearest dollar, so $24.48 → **$24**, as RICR §1.15.1(D)(4)(c) says; RICR §1.5.1(A)(7)(b)(2) still says $25); resource limits $3,000/$4,750. Source: https://www.fna.usda.gov/snap/allotment/cola
6. **H.R.1 in RI:**
   - ABAWD expansion (ages 18–64, dependent child under 14, loss of the veteran, homeless, and former-foster-youth exemptions) took effect in RI on **March 1, 2026**. A new fixed **36-month clock runs Sep 1, 2026 – Aug 31, 2029**.
   - The noncitizen narrowing hit cases from **Feb 1, 2026**.
   - The SUA/LIHEAP change took effect **Nov 1, 2025**.
   - The state share of administrative costs rose to **75% on Oct 1, 2026**.
   - Benefit cost-share starts in **FY2028**. It is based on the lower of the FY2025 and FY2026 payment error rates (PER).

   Sources: RI DHS SNAP Updates and ABAWD pages; CRS IN12723.
7. **RI payment error rate:** **12.42% in FY2025** and 12.29% in FY2024, against a national FY2025 rate of 10.62%. A rate of 10% or more means a **15% benefit cost share**. WPRI cites DHS for roughly **$51M/yr** exposure. A rate of 13.33% or more delays the cost share by a year. Accuracy is a first-class system requirement. Sources: https://www.fna.usda.gov/sites/default/files/resource-files/snap-qcfy25-per.pdf ; https://www.fna.usda.gov/newsroom/usda-0082.26 ; https://www.wpri.com/target-12/rhode-island-could-save-51m-by-failing-to-fix-snap/amp/

---

## 1. Household composition: SNAP vs. Medicaid MAGI

### 1.1 SNAP household rules (7 CFR 273.1; RI §1.2)

| Rule | Content | Citation |
|---|---|---|
| General definition | A household is one of: (1) an individual living alone; (2) an individual living with others who customarily purchases food and prepares meals separately; (3) a group who live together and customarily purchase and prepare meals together. | 7 CFR 273.1(a) https://www.ecfr.gov/current/title-7/section-273.1 ; RI §1.2.1 |
| Mandatory combinations | These people must be in the same household even if they buy and cook separately: (i) **spouses**; (ii) a person **under 22** living with their natural, adoptive, or step **parent(s)**; (iii) a child under 18 (not a foster child) under the parental control of a household member other than a parent. | 273.1(b)(1) |
| Elderly/disabled separate household | A person aged 60+ who cannot purchase and prepare meals because of a permanent disability (SSA-defined, or a non-disease-related severe permanent disability) may be a separate household, with their spouse. Not allowed if the others' income (excluding the person and spouse) exceeds **165% FPL**. FY2027 165% table: $2,195 for 1 person … $7,662 for 8. | 273.1(b)(2); FY27 table https://www.fna.usda.gov/snap/allotment/cola ; RI §1.2.3, §1.15 Table III |
| Boarders | Boarders cannot participate independently. They may join the providing household only at that household's request. Reasonable compensation is at least the maximum allotment (more than 2 meals/day) or 2/3 of it (2 or fewer meals). Residents of a commercial boarding house are ineligible. | 273.1(b)(3) |
| Foster care | Foster individuals are treated as boarders. They are included only at the household's option. | 273.1(b)(4) |
| Roomers, live-in attendants | May be separate households. People covered by the mandatory combinations are excluded from this. | 273.1(b)(5)–(6) |
| Institution residents | Ineligible if the institution provides more than 50% of 3 meals a day. Exceptions: federally subsidized elderly housing, drug or alcohol treatment centers, group living arrangements for disabled or blind people, battered-women shelters, homeless shelters. | 273.1(b)(7)(vi)–(vii) ; RI §1.2.8, §1.2.12 |
| Ineligible members (cannot be their own household or part of any household) | Ineligible noncitizens and students (273.4, 273.5); people disqualified for work-rule noncompliance (273.7), no SSN (273.6), or IPV (273.16); certain drug felons and fleeing felons. | 273.1(b)(7) |

### 1.2 Treatment of excluded and ineligible members (7 CFR 273.11(c))

The member is always excluded from household size for the allotment, standard deduction, and income and resource limits. Their income and expenses are counted in one of two ways, depending on the reason for exclusion.

| Reason excluded | Income | Resources | Expenses | Citation |
|---|---|---|---|---|
| IPV, felony drug, fleeing felon, work-requirement sanction (273.7), workfare sanction | **All** counted | All counted | All deductions apply | 273.11(c)(1) https://www.ecfr.gov/current/title-7/section-273.11 ; RI §1.5.6 |
| No SSN, **ABAWD time-limit ineligible**, child-support disqualification | **Pro-rata share** counted: income ÷ all members (including the ineligible one), and every share except the ineligible member's is counted. The 20% earned income deduction applies to the prorated earnings. | All counted | Shelter, dependent care, and child support paid by the ineligible member are prorated the same way | 273.11(c)(2) |
| Ineligible noncitizen | State option under 273.4(c): pro-rata, or full income minus a per-capita share | All counted | Prorated | 7 CFR 273.4(c) https://www.ecfr.gov/current/title-7/section-273.4 |
| Rule | No household's allotment may increase because a member is excluded. | | | 273.11(c)(1)(ii) |

**Design implication.** An "ineligible member" is still part of the SNAP household for budgeting. The data model must hold a per-person **participation status** (eligible, ineligible-full-count, ineligible-prorate, non-member). This is separate from membership in the household.

### 1.3 Contrast with Medicaid MAGI household (42 CFR 435.603(f))

| Dimension | SNAP (7 CFR 273.1) | Medicaid MAGI (42 CFR 435.603(f)) |
|---|---|---|
| Unit basis | **Physical co-residence plus shared food purchasing and preparation**, overridden by mandatory relationships (spouse; child under 22 with parent). | **Tax filing relationships.** Tax filer: self + spouse + claimed dependents. Non-filer: spouse plus children under 19 (state option under 21) and their parents and siblings living together. https://www.ecfr.gov/current/title-42/section-435.603 |
| One household per case? | One SNAP household per group. Everyone in it shares **one** household size and **one** allotment. | **Each applicant has their own household** and their own household size. Two people in the same home can have different MAGI households (for example, a child claimed by a non-custodial parent). |
| Age cutoffs | Under 22 with a parent is mandatory. Under 18 under parental control. | Children under 19 (or under 21 by option). Dependents per IRS rules. |
| Unrelated adults living together | Separate if they buy and cook separately. | Always separate unless a tax dependency exists. |
| Pregnant women | Counted as 1 [no unborn counting in SNAP]. Source: 273.1 has no unborn-child rule. | The pregnant woman counts as 1 + number of expected children for her own household. 435.603(b) |
| Income counted | Gross income of all members, from any source unless excluded (7 CFR 273.9). Uses **monthly** anticipated income. | MAGI (AGI + untaxed foreign income + tax-exempt interest + non-taxable SS), with specific exclusions. **Current monthly** income for applicants. 435.603(e), (h) |
| Child support received | Countable unearned income. | Not MAGI income (not taxable). |
| Excluded members | Ineligible members stay in the budget, counted fully or pro-rata (273.11(c)). | No analog. Ineligible noncitizens are still counted in household size. |
| Elderly/disabled | Separate household option (165% test). Special deductions and limits. | MAGI excludes most aged, blind, and disabled (ABD) groups. Non-MAGI ABD rules are covered in the Medicaid track. |

**Recommended people-centric model** (shared with the Medicaid track):
- `Person`: demographics, SSN, citizenship and immigration status, disability, student status, pregnancy.
- `Residence` with `Occupancy(person, address, from, to)`.
- `Relationship(personA, personB, type)`: spouse, parent/child (natural, adoptive, step), sibling, other relative, unrelated; plus `parental_control` flag.
- `TaxHousehold(year)` with `TaxClaim(filer, dependent, relationship)` and `expects_to_file`.
- `FoodGroup(residence, members, purchase_prepare_together)`: an attestation per person-pair or group.
- `ProgramUnit` is **derived** per program, per benefit month:
  - `SNAPHousehold` = closure over FoodGroup + mandatory combinations − ineligibles/boarders(opt).
  - `MAGIHousehold(person)` = 435.603(f) rules, one per applicant.
  - Each `ProgramUnitMember` carries `role` (member, excluded-prorate, excluded-full, non-member) and `reason_code`.
- Store attestations with source and verification status so each program can re-derive its unit when facts change.

---

## 2. Eligibility

### 2.1 Income tests

| Test | Who | FY2027 limits (48 states + DC; eff. Oct 1, 2026–Sep 30, 2027) | Citation |
|---|---|---|---|
| Gross 130% FPL | Households that are not categorically eligible and have no elderly or disabled member | 1 $1,729; 2 $2,345; 3 $2,960; 4 $3,575; 5 $4,191; 6 $4,806; 7 $5,421; 8 $6,037; +$616 each | https://www.fna.usda.gov/snap/allotment/cola ; RI §1.15 Table I |
| Net 100% FPL | All non-categorically-eligible households. Elderly/disabled households face the net test only. | 1 $1,330; 2 $1,804; 3 $2,277; 4 $2,750; 5 $3,224; 6 $3,697; 7 $4,170; 8 $4,644; +$474 each | same ; RI Table II |
| 165% FPL | Others in the home when an elderly or disabled person applies for separate household status | 1 $2,195 … 8 $7,662; +$781 each | same ; RI Table III |
| **RI BBCE 185%** | All households except elderly/disabled | 1 $2,461; 2 $3,337; 3 $4,212; 4 $5,088; 5 $5,964; 6 $6,839; 7 $7,715; 8 $8,591; +$877 each | RI §1.15 Table IV (eff. 10/1/26) |
| **RI BBCE 200%** | Households with an elderly or disabled member | 1 $2,660; 2 $3,608; 3 $4,554; 4 $5,500; 5 $6,448; 6 $7,394; 7 $8,340; 8 $9,288; +$948 each | RI §1.15 Table V |

FY2026 reference (Oct 1, 2025–Sep 30, 2026): net 1 $1,305, 4 $2,680; gross 130% 1 $1,696, 4 $3,483. Source: https://www.fna.usda.gov/sites/default/files/resource-files/snap-fy26-incomeEligibilityStandards.pdf

**Categorical eligibility (7 CFR 273.2(j); RI §1.5.1).** The following are categorically eligible:
- households where **all** members receive RI Works (TANF), SSI, or GPA;
- households where RI Works or SSI is suspended or recouped, or the RI Works grant is under $10;
- households "authorized to receive a TANF-funded service" (BBCE).

RI BBCE details:
- BBCE households must meet Table IV (185%) or Table V (200%).
- They get a benefit if the normal calculation is positive.
- 3+ person households with a zero benefit are denied.
- **1–2 person categorically eligible households get at least the minimum benefit** ($24 in FY2027; RICR §1.5.1 still says $25, see #34).
- There is no resource test.
- Elderly/disabled households over 200% lose BBCE and face the resource test and the net test.

Note the discrepancy: the FNA BBCE chart (Nov 2026) lists RI at 185% for "All households are eligible (publication)". The RI regulation adds a 200% tier for elderly/disabled households. Implement both per the RI regulation and confirm with DHS. Sources: https://www.fna.usda.gov/snap/broad-based-categorical-eligibility ; https://www.fna.usda.gov/sites/default/files/resource-files/snap-BBCEstatesChart-Nov2026.pdf ; RI §1.5.1, §1.15(E)

### 2.2 Resources (7 CFR 273.8; RI §1.5.5)

| Item | Value | Citation |
|---|---|---|
| Limit, general | $3,000 (FY2026 and FY2027) | https://www.fna.usda.gov/snap/allotment/cola ; RI §1.13 |
| Limit, household with member 60+ or disabled | **$4,750 FY2027** (FY2026 $4,500 [unverified: inferred from RI amendment note "Updated resource limit for elderly/disabled"]) | same |
| BBCE households | **No resource test** in RI | FNA BBCE chart |
| Vehicles (RI) | FMV over $4,650 counts; equity value counts if $1,500 or more; the greater of the two counts. Many households are exempt via BBCE. | RI §1.5.5 |

### 2.3 Citizenship and noncitizen eligibility (7 CFR 273.4; FNA Act §6(f) as amended by P.L. 119-21 §10108)

**Post-H.R.1 eligible groups:**
- U.S. citizens and nationals;
- lawful permanent residents (LPRs), with the existing waiting period and qualifying conditions;
- Cuban/Haitian entrants;
- COFA citizens.

Refugees, asylees, people granted withholding of deportation, trafficking victims, Iraqi/Afghan SIVs, certain Afghan and Ukrainian parolees, Amerasians, and others are **no longer eligible based on that status alone**. Sources: RI DHS SNAP Updates (2/17/2026) https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates ; FNA OBBB page https://www.fna.usda.gov/working-families-tax-cuts

**LPRs exempt from the 5-year wait (per RI DHS):**
- LPRs who adjusted from refugee, asylee, withholding, CHE, Amerasian, American Indian born abroad, Hmong/Highland Lao, SIV, certain Afghan or Ukrainian parolee, or trafficking-victim status;
- LPRs under 18;
- blind or disabled LPRs;
- LPRs lawfully residing and 65+ on 8/22/1996;
- LPRs with a military connection.

Source: RI DHS SNAP Updates (URL above).

**Implementation timing:**
- Existing participants are re-evaluated at **next recertification**. People found ineligible are removed then and are not subject to an overissuance claim [secondary]. Sources: https://immpolicytracking.org/policies/usda-issues-memo-on-the-implementation-of-snap-eligibility-following-the-one-big-beautiful-bill-act/ ; NC policy: https://policies.ncdhhs.gov/wp-content/uploads/FNS-227-Non-citizen-Requirements.pdf
- RI says impacts were "expected to occur on February 1, 2026". https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates
- A court reportedly held parts of the Oct 31, 2025 FNS memo contrary to law. The issue was humanitarian immigrants who later adjusted to LPR status [unverified].
- FNA has issued "Alien SNAP Eligibility Q&A #1". https://www.fna.usda.gov/working-families-tax-cuts

**Verification:**
- Noncitizen status must be verified before certification (273.2(f)(1)(ii)). https://www.ecfr.gov/current/title-7/section-273.2
- Use SAVE [unverified for RI specifics].

**Ineligible noncitizens stay in the budget** per 273.4(c) (see §1.2).

### 2.4 Students (7 CFR 273.5; RI §1.4.13)

A person aged 18–49 enrolled at least half-time in higher education is ineligible unless an exemption applies. Exemptions:
- under 18 or 50+; physically or mentally unfit;
- works an average of 20 hours/week paid at least federal minimum wage × 20;
- receives RI Works;
- cares for a child under 6;
- full-time single parent of a child under 12;
- cares for a child aged 6–11 without adequate child care;
- participates in state or federal work-study;
- enrolled through certain E&T, WIOA, or TAA programs, among others.

Sources: https://www.ecfr.gov/current/title-7/section-273.5 ; RI §1.4.13.

### 2.5 SSN (7 CFR 273.6; RI §1.4.12)

Each member applying must provide an SSN, or proof of having applied for one. A member who refuses without good cause is ineligible and handled under 273.11(c)(2) (pro-rata). Non-applying members, such as ineligible noncitizens, do not have to provide an SSN. Sources: https://www.ecfr.gov/current/title-7/section-273.6 ; RI §1.4.12. The SSN is also a NAC matching element (§7.2).

### 2.6 General work requirements (7 CFR 273.7; RI §1.11)

- **Scope:** non-exempt members aged 16–59 must register for work, accept suitable work, not voluntarily quit or reduce hours below 30/week, and comply with E&T if required.
- **RI general work exemptions (§1.11.1):**
  - under 16 or 60+; a 16–17-year-old who is not head of household, or who is in school or training at least half-time;
  - physically or mentally unfit;
  - RI Works work-rule compliance;
  - caring for a child under 6 or an incapacitated person;
  - receiving or applying for UI;
  - in drug/alcohol treatment;
  - employed 30+ hours/week or earning at least min wage × 30;
  - student at least half-time.

  Sources: RI §1.11.1 ; https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/supplemental-nutrition-3
- **E&T is voluntary in RI.** The regulation says: "for Federal Fiscal Year (FFY) 2011 forward … participation in an employment and training program is voluntary" (RI §1.11). The FY2026 E&T plan projects 0 mandatory participants. https://dam-fna.usda.gov/sites/default/files/microsite/snapet-rify26stateplan/index.html
- **Sanctions** (voluntary quit and failure to comply): 1 / 3 / 6 months, or until compliance. Source: 273.7(f) https://www.ecfr.gov/current/title-7/section-273.7 [RI durations unverified; see RI §1.11.5].

### 2.7 ABAWD time limit (7 CFR 273.24 as modified by P.L. 119-21 §10102; RI §1.11.9)

| Element | Pre-H.R.1 | Post-H.R.1 (current) | Source |
|---|---|---|---|
| Age band | 18–54 (FRA 2023 phase-in) | **18–64** | RI §1.11.9(A)(1)(a) ; RI ABAWD page |
| Dependent-child exemption | Household member under 18 | **Under 14** (parent of, or household with, a child under 14) | RI §1.11.9(F)(1)(c),(e) ; NKH summary https://www.bestpractices.nokidhungry.org/sites/default/files/2026-07/Summary%20of%20Changes%20to%20SNAP%20and%20Implementation%20Timeline_SOS.pdf |
| Veterans, homeless, former foster youth under 24 | Exempt (FRA 2023) | **Exemptions removed** | RI DHS SNAP Updates (10/14/2025) |
| New exemption | none | Indians, Urban Indians, and California Indians eligible for IHS | RI §1.11.9(F)(1)(g) |
| General-work-exempt people | Exempt from ABAWD | Still exempt, but RI says "for a reason other than age". A person aged 60–64 is **not** ABAWD-exempt just because they are age-exempt from general work registration. | RI DHS SNAP Updates (1/9/2026) |
| Waivers | Labor-surplus areas and other criteria | Only areas with unemployment of **10% or more**. Special criteria for AK and HI. No waiver longer than 12 months. | NKH summary ; FNA OBBB page |
| Work requirement | 80 hrs/month of work, work program, or workfare | unchanged | 273.24(a) |
| Clock | RI **fixed statewide clock**. New 36-month clock **Sep 1, 2026 – Aug 31, 2029** | | RI §1.11.9(A)(3) ; https://dhs.ri.gov/sites/g/files/xkgbur426/files/2026-07/abawd%20update%202026.final_.pdf |
| RI start date | | DHS "extending the start date of this change to **March 1**" (2026) | RI DHS SNAP Updates (1/9/2026) |
| Regaining eligibility | 80 hrs in 30 days. Then up to 3 more consecutive months once per 36 months. | unchanged | RI §1.11.9(G) |
| RI forms | ABAWD-1 Community Partner Exemption Request; ABAWD-2 Client Request Exemption (rev. 3/2026); ABAWD-3 Combined Activity Reporting Form; ABAWD Medical Verification Form | | RI DHS ABAWD page |

**Litigation.** Ballotpedia reports that the District of Rhode Island stayed USDA's early termination of existing waivers. USDA guidance on Feb 26, 2026 reversed the November 2025 terminations, and RI let ABAWDs continue through April 30 [secondary/unverified]. https://news.ballotpedia.org/2026/04/02/usda-guidance-in-response-to-litigation-reinstates-snap-benefits-for-some-abawds/ . RI's FY26 E&T plan lists "1,500 [ABAWDs] in waived areas" [as of plan date]. https://dam-fna.usda.gov/sites/default/files/microsite/snapet-rify26stateplan/index.html . Current RI waiver status after Sep 2026: [unverified].

**Design implications:**
- Model the **countable-month ledger per person**, including months used in other states.
- Model the fixed clock window, the exemption reason codes with effective dates, and the activity hours per month.
- Model the "regained eligibility" flag and the 3-month extension.
- Rule versions must be effective-dated, because exemptions changed between 2023, 2025 and 2026.

---

## 3. Benefit computation

### 3.1 Order of operations (7 CFR 273.10(e); RI §1.15(D))

1. Total gross income = earned + unearned − exclusions. Round each income entry to the dollar (RI §1.15(C)).
2. −20% earned income deduction (273.9(d)(2)).
3. −Standard deduction by household size.
4. −Excess medical: elderly/disabled members only, costs over $35. **RI: SMD $183, or actual minus $35 if actual exceeds $218.**
5. −Dependent care (actual, no cap).
6. −Legally obligated child support paid (273.9(d)(5)). [RI uses a deduction, not an exclusion: unverified.]
7. = Adjusted income. Shelter excess = shelter costs − 50% × adjusted income. Capped at $769 unless the household has an elderly or disabled member (then uncapped).
8. Net income = adjusted income − excess shelter. Must be ≤ 100% FPL (except categorically eligible households).
9. Allotment = maximum allotment(size) − 30% × net income. Round 30% up, or do not round and round the allotment down (273.10(e)(2)(ii)(A)). 1–2 person households get at least the minimum.

Sources: https://www.ecfr.gov/current/title-7/section-273.10 ; https://www.ecfr.gov/current/title-7/section-273.9 ; RI §1.15(D).

### 3.2 Parameters by fiscal year (48 states + DC; RI)

| Parameter | FY2026 (10/1/25–9/30/26) | **FY2027 (10/1/26–9/30/27)** | Source |
|---|---|---|---|
| Max allotment 1 / 2 / 3 / 4 | $298 / $546 / $785 / $994 | **$306 / $562 / $808 / $1,023** | FY26 https://www.fna.usda.gov/sites/default/files/resource-files/snap-fy26maximumAllotments-deductions.pdf ; FY27 https://www.fna.usda.gov/snap/allotment/cola |
| Max allotment 5 / 6 / 7 / 8 | $1,183 / $1,421 / $1,571 / $1,789 | **$1,217 / $1,463 / $1,616 / $1,841** | same |
| Each additional person | $218 | **$225** (9–17). The FNA page and RI table show "18+ $3,887". | same ; RI §1.15.1 table |
| Minimum benefit (1–2 persons) | $24 | **$24** (8% of $306, rounded; not $25) | https://www.fna.usda.gov/sites/default/files/resource-files/snap-fy26MinimumAllotments.pdf ; FY27 COLA page |
| Standard deduction 1–3 / 4 / 5 / 6+ | $209 / $223 / $261 / $299 | **$217 / $229 / $268 / $308** | same ; RI §1.5.7 |
| Earned income deduction | 20% | 20% | 7 CFR 273.9(d)(2) |
| Excess shelter cap | $744 | **$769** | same ; RI §1.5.7 |
| Homeless shelter deduction | $198.99 | **$205.66** | same ; RI §1.5.7 |
| Medical threshold | $35 | $35 | 273.9(d)(3) |
| **RI SMD** | $183 (applied from 1/1/2026 per a hearing decision [secondary]) | **$183**; actual-cost option above **$218** | RI §1.5.7(B) ; https://eohhsdocs.ri.gov/eohhs/docs/2026/26-1091_Redacted.pdf |
| **RI HCSUA** | **$844** | **$874** | FNA FY26 SUA table ; RI §1.5.7(C)(2)(i) |
| RI BUA/LUA | none ($0 in FNA table) | none | FNA FY26 SUA table |
| **RI Telephone Standard (TUA)** | **$27** | **$28** | FNA FY26 SUA table ; RI §1.5.7(C)(1)(c) |
| RI SMD offset built into SUA | $7 (FNA: "SMD offsets have been taken out of the HCSUA amount") | [unverified for FY27] | FNA FY26 SUA table |
| Resource limit general / elderly-disabled | $3,000 / $4,500 [see §2.2] | $3,000 / **$4,750** | FY27 COLA page ; RI §1.13 |

Note: FNA's "SNAP – Simplified Process for FY2027 SUA Values" memo is dated **Aug 24, 2026**. The usda.gov PDF returned HTTP 403, so the RI FY27 SUA ($874) and TUA ($28) come from the RI regulation effective 10/25/2026, not from the FNA FY27 table. https://www.usda.gov/sites/default/files/guidance-documents/fna.snap-sua2027.pdf [not retrieved]

### 3.3 Utility allowance rules in RI after H.R.1 (P.L. 119-21 §10103, §10104)

- **SUA eligibility, two paths (RI §1.5.7(C)(2)(c)):**
  1. **Households with an elderly or disabled member** that received a LIHEAP or similar payment over $20 in the application month or the prior 12 months automatically get the SUA, even if heat is included in rent.
  2. **Other households must show actual billed heating or cooling costs.** LIHEAP alone no longer qualifies them. Effective for benefits **Nov 1, 2025**. https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates
- **Without the SUA:** a household uses actual non-heat utilities paid separately (electric, water, and so on) plus rent, or the $28 TUA if it has only a phone bill. RI §1.5.7(C)(1).
- **Internet costs** may not be deducted or included in any SUA (§10104, effective on enactment, July 4, 2025). FNS told states not to change FY2026 SUAs for this. NKH timeline (URL above) ; FNA OBBB page lists "Restrictions on Internet Expenses … Q&As #1". The RI SUA definition lists no internet component (RI §1.5.7(C)(2)(b)). The eCFR still mentions internet (see the conventions note).
- **Shared utilities:** a household sharing with non-participants gets the full SUA if it verifies incurred heating or cooling costs (RI §1.5.7(C)(2)(h)).
- **SUA redetermination:** entitlement is redetermined when the household moves (RI §1.5.7(C)(2)(j)(3)).

### 3.4 Thrifty Food Plan (P.L. 119-21 §10101)

- Future TFP re-evaluations must be **cost-neutral**.
- Annual adjustments are by CPI-U only, using the June cost of the TFP for a 4-person reference family.
- The FY2027 COLA used this method.

Sources: NKH summary (URL above) ; FNA OBBB page lists "Section 10101 – Re-evaluation of the Thrifty Food Plan" ; https://www.fna.usda.gov/snap/allotment/cola

### 3.5 Proration and initial month (7 CFR 273.10(a); RI §1.15.1(A))

- **Formula:** prorated benefit = full allotment × (31 − application day) ÷ 30, using a standard 30-day month. The 31st counts as the 30th. Round down to the dollar.
- **No issuance under $10** in the initial month.
- **RI combined issuance:** applications filed **after the 15th** get the prorated initial month plus the first full month as a combined allotment.

Sources: https://www.ecfr.gov/current/title-7/section-273.10 ; RI §1.15.1(A)(1)(a)–(b), (4).

### 3.6 Worked examples (FY2027, RI)

**Example A: working single parent, 3-person household, renting, pays heat (BBCE, simplified reporter)**

Facts: one adult and two children (ages 4 and 7). Earnings $2,000/month gross. No unearned income. Child care $300/month. Rent $1,500. Heating bill billed to the household, so the HCSUA applies. No elderly or disabled member.

| Step | Calculation | Amount |
|---|---|---|
| Gross income | | $2,000 |
| Gross test | BBCE 185% for size 3 = $4,212 (RI Table IV). Also under 130% ($2,960). | Pass |
| −20% earned | $2,000 × 0.20 = $400 | $1,600 |
| −Standard deduction (size 3) | $217 | $1,383 |
| −Dependent care | $300 | **$1,083 adjusted income** |
| Shelter costs | Rent $1,500 + SUA $874 | $2,374 |
| Half of adjusted income | $1,083 × 0.5 | $541.50 |
| Excess shelter | $2,374 − $541.50 = $1,832.50 → capped at **$769** (no elderly/disabled member) | $769 |
| Net income | $1,083 − $769 | **$314** (net limit size 3 = $2,277: pass) |
| 30% of net | $94.20 → $95 (round-up option) | $95 |
| Allotment | $808 − $95 | **$713/month** |

- **FY2026 comparison** (std $209, SUA $844, cap $744, max $785): net $347; 30% = $105 (rounded up); allotment $680. The FY2027 COLA adds **+$33**.
- **H.R.1 SUA sensitivity:** suppose rent is $900, heat is included, and the household has only a phone bill. Shelter = $900 + $28 TUA = $928. Excess = $928 − $541.50 = $386.50. Net = $696.50. 30% = $208.95 → $209. Allotment **$599**. Before Nov 2025, LIHEAP receipt ("heat and eat") would have conferred the $874 SUA. Shelter would then hit the $769 cap, for an allotment of **$713**. Losing the LIHEAP path costs this household **$114/month**.
- **Proration:** if this household applied **Nov 18, 2026**, the initial month = $713 × (31 − 18)/30 = $308.97 → **$308**. Because the application came after the 15th, RI issues a combined Nov + Dec allotment of **$1,021**.

**Example B: elderly person living alone, ESAP (change reporter, 36-month certification)**

Facts: age 70. Social Security $1,400/month. Rent $900 with heat included. Received LIHEAP over $20 in the last 12 months, so the SUA applies via the elderly/disabled path. Out-of-pocket medical costs $100/month (Medicare Part D premium and copays).

| Step | Calculation | Amount |
|---|---|---|
| Gross | BBCE 200% size 1 = $2,660 (Table V) | $1,400, pass |
| −Standard deduction | $217 | $1,183 |
| −SMD | Medical over $35 → **$183** (RI standard) | $1,000 |
| Shelter | $900 + $874 SUA = $1,774. Half adjusted = $500. Excess = $1,274, **uncapped** (elderly). | $1,274 |
| Net | $1,000 − $1,274 → $0 | $0 |
| Allotment | $306 − $0 | **$306** (maximum) |

---

## 4. Process: application, certification, reporting, recertification

### 4.1 Application, interview, timeliness

| Requirement | Federal | RI implementation | Sources |
|---|---|---|---|
| Filing date | An application is filed when the office receives a form with name, address, and signature | Same. Joint RI Works/GPA/SNAP application allowed. | 273.2(c) https://www.ecfr.gov/current/title-7/section-273.2 ; RI §1.3.2, §1.5.1(B) |
| Normal processing | Opportunity to participate within **30 days** | "no later than thirty (30) days after an application is filed" | 273.2(g)(1) ; RI §1.3.1(C) |
| Interview | Required at initial certification and at least every 12 months. May be by phone. | **Telephone by default** if the household expresses no preference; face-to-face on request. ESAP households have no recertification interview. | 273.2(e) ; RI §1.3.4 ; §1.24.4 |
| Missed interview | Notice of missed interview (NOMI) | The household must be notified, and rescheduling is the household's responsibility | 273.2(e)(3) ; RI §1.3.4(A)(1) |
| Expedited service | Benefits by the **7th calendar day** if: gross under $150 and liquid assets ≤ $100; OR income + liquid assets < rent/mortgage + utilities; OR a destitute migrant household | Same. Interview by day 6. Postpone verification except identity. | 273.2(i) ; RI §1.3.9 |
| Verification at least 10 days | Households get at least 10 days to provide verification | | 273.2(f) |

### 4.2 Verification (7 CFR 273.2(f); RI §1.6)

| Element | When | Citation |
|---|---|---|
| Gross nonexempt income | Mandatory, before certification | 273.2(f)(1)(i) |
| Noncitizen status | Mandatory | 273.2(f)(1)(ii) |
| Utility expenses (if they would change the deduction); SUA eligibility (heating or cooling bill; elderly/disabled LIHEAP receipt) | Mandatory when claimed | 273.2(f)(1)(iii) ; RI §1.5.7(C)(2)(j) |
| Medical expenses (elderly/disabled) | Verify that costs exceed $35 for the SMD. Verify the actual amount only if claiming over $218. Recertification uses self-declaration unless questionable. | 273.2(f)(1)(iv) ; RI §1.5.7(B) |
| SSN (via SSA), residency, identity | Mandatory | 273.2(f)(1)(v)–(vii) |
| Disability | Mandatory when claimed for E/D status | 273.2(f)(1)(viii) |
| Household size | When questionable | 273.2(f)(2) |
| Legal child support obligation and payments | Mandatory | 273.2(f)(1)(xi) |
| ABAWD hours and exemptions | Per 273.24(b)(6) | 273.24 |
| NAC query | After verifying SSN, residency, and identity, at application, recertification, and member add | 272.18(c)(2) |

Sources: https://www.ecfr.gov/current/title-7/section-273.2 ; RI §1.6.

**Computer matches:**
- SAVE, SSA (SSN, SSI/SS benefits), IEVS/SWICA/UI, NDNH;
- prisoner verification and SSA Death Master File (reported annually in the "Annual State Report on Verification of SNAP Participation");
- eDRS for disqualifications.

Sources: Fed. Reg. info collection 2026-11918 https://public-inspection.federalregister.gov/2026-11918.pdf ; 7 CFR 272.8, 272.13, 272.14 [unverified section-by-section].

### 4.3 Certification periods and reporting (RI §1.8, §1.13)

| Household type | Certification period | Reporting system | Mid-period requirement |
|---|---|---|---|
| **ESAP:** all adults elderly (60+) and/or disabled, **no earned income** | **36 months** | Change reporter (report within 10 days) | No interim report. A short ESAP renewal form. No recertification interview unless requested, info is questionable, or the household is being denied. |
| Migrant/seasonal farmworker | 24 months | Change reporter | Reminder letter in month 12 |
| **All others** | **12 months** | **Simplified reporter** | **Interim Report** mailed in month 5, due the **5th of month 6**. Warning notice, then 10 days, then closure at the end of month 6 if not returned. |
| RI Works/GPA households | Aligned with the PA redetermination date | | |

**Simplified reporters** must report only two things:
1. Income going over the **gross income limit for their size**, by the 10th of the following month.
2. **Lottery or gambling winnings** equal to or above the elderly/disabled resource limit ($4,750).

ABAWDs must also report work hours falling below 20/week (273.12(a)(5)(v); 273.24(b)(7)).

**Change reporters** report within 10 days:
- job or income source changes;
- wage rate changes;
- unearned income changes over **$150** (raised from $125 in the 10/25/2026 amendment);
- composition changes;
- address and shelter changes;
- vehicles;
- resources reaching the limit;
- child support obligation changes;
- lottery winnings.

Sources: RI §1.8, §1.13.1, §1.13.2, §1.24 ; RI amendment notes (rules.sos.ri.gov URL above) ; https://www.ecfr.gov/current/title-7/section-273.12

### 4.4 Recertification (7 CFR 273.14; RI §1.7) (researched further 2026-12-17 for #45)

- **Notice of expiration:**
  - Federal floor (7 CFR 273.14(b)(1)(i)): "before the first day of the last month of the certification period, but not before the first day of the next-to-the-last month." A household certified for one month, or in the second month of a two-month certification, gets it "at the time of certification" instead.
  - RI (218-RICR-20-00-1 §1.7(C)(1)): "prior to the start of the last month of the household's certification period" — **no exact day or specific month**, if anything vaguer than the federal floor (RI's wording could be read to require the notice earlier than the federal "next-to-last month" window allows, since it does not name that window). **RI's regulation does not give a numeric anchor; 7 CFR 273.14(b)(1)(i) is the only sourced one.** A human should confirm whether RI DHS has an internal operational standard beyond the regulation text. Source: https://dhs.ri.gov/media/8911/download?language=en (also https://rules.sos.ri.gov/regulations/Part/218-20-00-1).
  - RI gives exact numbers for *other* notices: the migrant/farmworker Mid-Certification Reminder Letter, "on or about the fifteenth (15th) day of the twelfth (12th) month" (§1.7(C)(3)); the ESAP combined notice, "within sixty (60) days prior to redetermination due date" (§1.7(C)(4)).
- **Timely filing:** RI's regulation does not hardcode "the 15th of the last month" as *the* deadline. §1.7(A)(1) ties the deadline to whatever date the notice of expiration itself states. §1.7(A)(4)(c) says filing by the 15th of the last month *guarantees* a decision (eligibility or denial) before the certification period ends — a consequence of timely filing, not the deadline's definition. The prior "RI §1.7" citation in this doc was imprecise; the correct cite for the decided-before-the-period-ends guarantee is **§1.7(A)(4)(c)**.
- **Interview:** at least every 12 months for certification periods of 12 months or less (unchanged from federal floor; RI's ESAP/migrant variants in §4.3 above still apply).
- **Decision:** approve or deny before the end of the period, for an application filed by the §1.7(A)(4)(c) deadline.
- **Late filing — RI has no 30-day federal-style grace period.**
  - Federal (7 CFR 273.14(e)(3)): a household that files "within 30 days after the end of the certification period" is still treated as a recertification, with benefits prorated per 273.10(a).
  - RI (218-RICR-20-00-1 §1.7(A)(2)): "If an application for recertification is submitted after the household's certification period has expired, that application is considered an initial application and benefits for that month must be pro-rated." **There is no RI grace window at all** — the moment the certification period ends, the next filing is a new *initial* application, full stop. This cross-references §1.15.1(A)(1)(c)(2), which defines "initial month" to include "the first month for which an allotment is issued to a household following any period in which such household was not participating in the SNAP after the expiration of a certification period."
  - **The proration is the same formula already documented for initial applications** (full allotment × (31 − application day) ÷ 30, §1.15.1(A)(1)), applied using the new application's own filing date — not a distinct "late recertification" formula. RI is stricter/simpler than the federal 30-day grace rule here, which states may lawfully be on this point (unlike Medicaid's one-way-more-generous-only rule).

**Implementation implication:** a RI SNAP "recertification filed after the certification period ended" needs no new rule or proration logic distinct from a first-time application — it *is* a first-time application by RI's own text, linked to the prior case for continuity (ADR 0008) but decided by the existing initial-application rule. Only a recertification filed *before or during* the final month of the certification period is a true "recertification" in RI's sense, and that path decides as an ordinary recertification (interview, no initial-month proration).

Sources: https://www.ecfr.gov/current/title-7/section-273.14 ; https://dhs.ri.gov/media/8911/download?language=en (218-RICR-20-00-1 §1.7, §1.15.1).

### 4.5 Notices (7 CFR 273.10(g), 273.13; RI §1.14)

- Notice of eligibility or denial, with the benefit computation.
- **Notice of adverse action**, at least 10 days before a reduction or termination. Exceptions (273.13(b)): mass changes, IPV disqualification, a household-signed change, interim report-based changes, and others.
- RI must offer Spanish and Portuguese materials. DHS publishes SNAP materials in both.

Sources: https://www.ecfr.gov/current/title-7/section-273.13 ; RI DHS SNAP Updates (multilingual notices).

### 4.6 Fair hearings (7 CFR 273.15; RI §1.23)

- **Request window:** within **90 days** of the action, or at any time during the certification period to dispute the current benefit level.
- **Decision deadline:** decision and notice within **60 days** of the request. Increases are reflected within 10 days of the decision.
- **Continued benefits:** benefits continue if the household requests a hearing within the notice period and has not waived continuation.
- **RI specifics:** an optional "Adjustment Conference". Households are told about Rhode Island Legal Services.

Sources: https://www.ecfr.gov/current/title-7/section-273.15 ; RI §1.23.

### 4.7 Claims, overpayments, IPV (7 CFR 273.16, 273.18; RI §1.9, §1.18)

- **Claim types:** IPV, inadvertent household error (IHE), agency error (AE). 273.18(b) https://www.ecfr.gov/current/title-7/section-273.18
- **Threshold:** the state may decline to establish claims of $125 or less unless the household is participating or the error was found in QC. 273.18(b)(2)
- **Recoupment from the allotment:**
  - IPV: the greater of $20 or 20%.
  - IHE/AE: the greater of $10 or 10%.

  273.18(g)(1)
- **IPV disqualification:**
  - 1 year for the first violation, 2 years for the second, permanent for the third;
  - permanent for trafficking of $500 or more, or for firearms/ammunition/explosives trades.

  RI: the Office of Internal Audit handles administrative disqualification hearings and referrals. If the case is not pursued as IPV, it becomes an IHE claim. Sources: https://www.ecfr.gov/current/title-7/section-273.16 ; RI §1.9.
- **Lost benefits** are restored (RI §1.19). Claims are offset against restored benefits (RI §1.18.5).

### 4.8 EBT issuance (7 CFR 274; RI §1.16)

- **Issuance:** benefits post on the **1st of the month** from 5:00 a.m. RI does not use staggered issuance. RI §1.16(A)(5)
- **Card and account:** one RI EBT card holds separate SNAP and RI Works cash accounts. Networks are NYCE/QUEST. RI §1.16
- **Lost or stolen benefits:** benefits accessed with the card and PIN **are not replaced** by RI. RI §1.16(A)(7)
- **Skimming:**
  - Federal replacement of skimmed benefits covered thefts from 10/1/2022 to **12/20/2024**. Thefts on or after 12/21/2024 cannot be replaced with federal funds. https://www.fns.usda.gov/snap/sunset-stolen-benefits-replacement-plan
  - RI stopped replacing [secondary]. https://www.yahoo.com/news/ri-mass-no-longer-giving-235556145.html
  - RI saw about 1,800 households lose roughly $500K in a skimming wave in early 2025 [secondary]. https://www.browndailyherald.com/article/2025/03/ebt-card-theft-robs-1800-rhode-islanders-of-500000-in-food-benefits
  - A former RI DHS supervisor pleaded guilty in 2026 to accessing EBT card data and changing PINs. That makes an internal-threat control (audit logging of PIN and balance actions) a design requirement. https://www.justice.gov/usao-ri/pr/rhode-island-department-human-services-supervisor-pleads-guilty-scheme-defraud
  - RI chip-card plans: [unverified]. None found.
- **D-SNAP, P-SNAP, SUN Bucks:** RI §1.17, §1.20, §1.21.

---

## 5. P.L. 119-21 (H.R.1, July 4, 2025) SNAP changes: effective dates and RI status

| § | Provision | Federal effective | RI implementation | Sources |
|---|---|---|---|---|
| 10101 | TFP re-evaluations must be cost-neutral; inflation-only COLA | Enactment; first relevant FY2027 COLA | FY27 COLA adopted 10/1/2026 (RI rule eff. 10/25/2026) | FNA OBBB page https://www.fna.usda.gov/working-families-tax-cuts ; NKH timeline |
| 10102 | ABAWD age 18–64. Child exemption only for a child under 14. Veteran, homeless, and former-foster-youth exemptions removed. IHS-eligible Indian exemption added. Waivers only at 10% or more unemployment (AK/HI special). Waivers no longer than 12 months. Good-faith exemptions expire by Dec 31, 2028. | Enactment, 7/4/2025. FNA ABAWD exceptions memo; revised memo exists. | Notices before Nov 1, 2025. **RI start March 1, 2026.** New fixed clock 9/1/2026–8/31/2029. | RI DHS SNAP Updates ; RI ABAWD page ; FNA OBBB page ; search snippet re good-faith exemptions [unverified] |
| 10103 | SUA via LIHEAP ("heat and eat") only for households with an elderly or disabled member | Enactment. FNS Aug 29, 2025 energy-assistance memo. | **Nov 1, 2025** benefit impact | RI DHS SNAP Updates ; https://www.fns.usda.gov/snap/admin/energy-assistance-payments |
| 10104 | Internet costs excluded from the shelter deduction and SUAs | Enactment. FY26 SUAs not recalculated. | No internet in RI SUA. TUA is phone only. | NKH ; RI §1.5.7 |
| 10105 | State **benefit** match by PER: under 6% → 0%; 6–7.99% → 5%; 8–9.99% → 10%; 10% or more → 15%. Delay if PER ≥ 13.33% (FY25 → FY2029 start; FY26 → FY2030). | **FY2028 (Oct 1, 2027)**, using the lower of the FY25 and FY26 PER. FY2029 onward uses the PER from 3 years prior. | RI FY25 PER **12.42%**, under the 13.33% delay threshold and in the 15% tier. **~$51M/yr** if FY26 is also 10–13.33%. DHS says "Sustained progress through Sept. 30, 2026 … will determine future federal cost-sharing exposure." | CRS IN12723 https://www.everycrsreport.com/files/2026-08-04_IN12723_fe2f6d0ac5dc47b3d7a15e77bc92ae8f7dee6f99.pdf ; WPRI (URL above) ; FNA PER table |
| 10106 | State share of **administrative** costs rises from 50% to **75%** | **Oct 1, 2026 (FY2027)** | RI expects more than $13M in shifted admin/IT costs; FFIS puts total exposure at about $67.3M | CRS IN12723 ; WPRI |
| 10107 | SNAP-Ed eliminated | FY2026 (Oct 1, 2025); FY25 funds may be spent out | RI SNAP-Ed closeout | NKH ; FNA OBBB page |
| 10108 | Noncitizen eligibility limited to citizens/nationals, LPRs, CHEs, and COFA | Enactment. FNS memo Oct 31, 2025. Apply at recertification. | Impacts **Feb 1, 2026**. Documents requested from affected households. | RI DHS SNAP Updates (2/17/2026) ; immpolicytracking (URL above) |
| QC hold-harmless | 120-day variance exclusion, to about Nov 1, 2025 | A Nov 19, 2026 memo reportedly extends the exclusion for §§10102, 10103, 10108 to **Apr 2, 2027** [unverified] | | NKH timeline ; search snippet |

**Pending legislation.** On July 31, 2026, Senate Agriculture Chair Boozman released a farm bill draft that would delay benefit cost-sharing to FY2029 and raise the top tier to 20% from FY2031. The House-passed H.R. 7567 has no such provision. Status as of Dec 2026: [unverified]. https://www.everycrsreport.com/files/2026-08-04_IN12723_fe2f6d0ac5dc47b3d7a15e77bc92ae8f7dee6f99.pdf

**Caseload effect.** Between May 2025 and May 2026, the number of Rhode Islanders on SNAP fell by **20,267 people (−14%)** and more than 10,700 households. DHS attributes part of the drop to the H.R.1 changes. https://www.wpri.com/target-12/rhode-island-could-save-51m-by-failing-to-fix-snap/amp/

**Federal shutdown (Oct 1 – Nov 12, 2025):**
- RI declared an emergency on Oct 28, 2025. Executive Order 25-02 moved $3M in TANF funds on Nov 1 and planned another $3M on Nov 15 for partial EBT payments to families with children.
- RI SNAP serves about **145,000 residents** at roughly **$29M/month**.

Sources: https://governor.ri.gov/executive-orders/executive-order-25-02 ; https://www.oceanstatemedia.org/news-and-culture/rhode-island-declares-state-of-emergency-as-federal-snap-food-aid-halts-amid-government-shutdown?p=45

*RI State Council of Churches v. Rollins* (D.R.I.):
- Judge McConnell ordered full November benefits on Nov 6, 2025.
- The Supreme Court issued an administrative stay.
- The government withdrew its application when the shutdown ended.

https://www.scotusblog.com/cases/case-files/rollins-v-rhode-island-state-council-of-churches/

RI's monthly PER spiked to **21.6% in Dec 2025**, which officials partly blamed on the shutdown. https://www.wpri.com/target-12/rhode-island-could-save-51m-by-failing-to-fix-snap/amp/

**System-design lessons:**
- support partial and supplemental issuance at a configurable percentage, by benefit month;
- support state-funded issuance from a different funding source code, restricted to a subset of households (for example, TANF-eligible families with children);
- support court-ordered re-issuance.

---

## 6. Rhode Island specifics

### 6.1 RI policy options

| Option | RI choice | Source |
|---|---|---|
| BBCE | **Yes.** All households; conferred by the "RI DHS TANF Information Publication". Gross limit **185%** (non-E/D) and **200%** (E/D). **No asset test.** | FNA BBCE chart (Nov 2026) ; RI §1.5.1, §1.15 |
| Reporting system | **Simplified reporting**, Interim Report in month 6. ESAP and migrant households are change reporters. | RI §1.13 |
| Certification periods | 12 months standard; 24 for migrant households; 36 for ESAP | RI §1.8 |
| Elderly Simplified Application Project (ESAP) | **Yes.** Short application, 36-month certification, recertification interview waived, data-match verification | RI §1.24 ; DHS ESAP page (nav) https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates |
| Combined Application Project (CAP, with SSA) | **No CAP found** in the RI regulation. ESAP serves the elderly/disabled population. [unverified that RI has no CAP] | RI reg text search |
| SUA type | **Mandatory HCSUA**, single statewide value. **No BUA/LUA.** Separate Telephone Standard. | FNA FY26 SUA table ; RI §1.5.7(C) |
| Standard Medical Deduction | **Yes, $183**; actual-cost option above $218 | RI §1.5.7(B) |
| Interview mode | Telephone by default, face-to-face on request | RI §1.3.4 |
| Proration | Standard 30-day month. Combined allotment after the 15th. | RI §1.15.1(A) |
| Issuance | All on the 1st of the month | RI §1.16 |
| ABAWD clock | Fixed statewide, 36 months (current 9/1/2026–8/31/2029) | RI §1.11.9 ; DHS ABAWD notice |
| E&T | **Voluntary**, statewide, intermediary model (LISC Rhode Island overseeing about 20 providers). Components: job search training, supervised job search, basic skills, career/technical, ESL, work readiness, job retention, internships. Participant reimbursements budget $402K. Total budget ~$4.1M. | https://dam-fna.usda.gov/sites/default/files/microsite/snapet-rify26stateplan/index.html |
| Mini-simplified SNAP | **Yes.** The SNAP value counts toward RI Works work-experience hour calculations. | RI §1.10 |
| Joint RI Works/GPA/SNAP applications; PA-aligned certification | Yes | RI §1.5.1(B), §1.8.1 |
| Simplified reporting change threshold | Gross income above the household's gross limit, and lottery winnings at or above $4,750 | RI §1.13.1 |
| Change reporter unearned threshold | $150 | RI §1.13.1 |
| RI regulation citation | **218-RICR-20-00-1**. The current amendment is effective 10/25/2026. | https://rules.sos.ri.gov/regulations/Part/218-20-00-1 |

### 6.2 RIBridges integration and breach

**Integration:**
- **RIBridges** is RI's integrated eligibility system for SNAP, Medicaid, RI Works, CCAP, and GPA. Deloitte is the vendor [Deloitte role per press].
- The E&T plan says RIBridges produces work-registrant counts for the annual October 1 count and quarterly FNS-583 reporting. A defect in that calculation was fixed in April 2025. https://dam-fna.usda.gov/sites/default/files/microsite/snapet-rify26stateplan/index.html
- The customer portal is **healthyrhode.ri.gov**, with a HealthyRhode mobile app, DHS Alerts by text, document drop boxes, and scanning centers. https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates

**Breach:**
- Deloitte notified the state on **Dec 5, 2024** of a cyberattack. About **650,000 people** had personal data exposed. https://governor.ri.gov/press-releases/governor-mckee-issues-update-cybersecurity-breach-ribridges-system ; https://www.bostonglobe.com/2024/12/23/metro/ri-650000-people-data-stolen-cyberattack-benefits/
- No benefits were terminated in December 2024. Applications were taken by phone, mail, and in person while the portal was down. https://governor.ri.gov/press-releases/governor-mckee-provides-update-ribridges-data-breach
- Third-party findings released in May 2025 showed that some affected people were neither applicants nor customers. Their data was in files shared with federal agencies for verification. https://governor.ri.gov/press-releases/third-party-findings-ribridges-data-breach-released
- The ransomware group: [unverified].

**Design lessons:**
- minimize retention of verification-exchange files;
- encrypt at rest by field (SSN, DOB, immigration numbers);
- keep an offline continuity mode for intake;
- give NAC "vulnerable individual" handling and similar flags first-class status.

### 6.3 Medicaid interplay

- RI has asked to delay Medicaid community engagement (work) requirements to July 2027. Other Medicaid changes take effect Jan 1, 2027. https://dhs.ri.gov/programs-and-services/supplemental-nutrition-assistance-program-snap/snap-updates (DHS alert banner)
- SNAP ABAWD rules (18–64, child under 14, 80 hrs/month) and Medicaid CE rules (expansion adults, P.L. 119-21 §71119) **differ** in exemptions and age bands. Use a shared "activity hours" and "exemption evidence" store, but evaluate each program separately. [Medicaid details: see the Medicaid track.]

---

## 7. Quality control and federal reporting the system must produce

### 7.1 SNAP QC (7 CFR 275)

- **Active-case reviews** of a federal sample produce the **payment error rate**: overpayments plus underpayments above the error tolerance threshold, divided by issuance. **Negative-case reviews (CAPER)** check denials and terminations. https://www.ecfr.gov/current/title-7/part-275 ; https://www.fna.usda.gov/snap/qc/per
- **FY2025 PER:** RI **12.42%** (over 11.63, under 0.79); national 10.62%. FY2024 RI was 12.29%. https://www.fna.usda.gov/sites/default/files/resource-files/snap-qcfy25-per.pdf ; https://www.fna.usda.gov/sites/default/files/resource-files/snap-fy24QC-PER.pdf ; https://www.fna.usda.gov/newsroom/usda-0082.26
- **Data the system must retain so QC reviewers can reconstruct the sample-month budget.** The FNS-380-1 QC review worksheet elements below are [unverified field-by-field]:
  - case ID, sample month, and household composition with member-level age, relationship, citizenship status, SSN, work registration and ABAWD status, disability, and student status;
  - every income source by person, with amount, frequency, verification source and date, and the budgeting method (anticipated, averaged, converted: Rhode Island uses weekly × 4.3333 and biweekly × 2.1666, RICR §1.6.8(C)(5));
  - resources, or the BBCE flag and basis;
  - each deduction with amount and verification (dependent care, child support, medical, SMD election, rent, SUA basis, TUA);
  - reporting type, certification dates, last action date, and interim report receipt;
  - allotment issued vs. computed;
  - notices sent.
- **Rule-version traceability.** For every determination, store the **rule-set version** (for example, FY2027 COLA, RI rule eff. 10/25/2026) and the computed intermediate values. QC variance exclusions and hold-harmless periods depend on implementation dates.
- **Cost-share sensitivity.** Each percentage point of PER matters (see §5). Build pre-QC "second-party review" queues and automated variance checks:
  - SUA eligibility basis for households without an E/D member;
  - ABAWD countable months;
  - noncitizen category;
  - income conversion factors.

### 7.2 National Accuracy Clearinghouse (7 CFR 272.18), required of all states

- **Upload:** daily, for every active participant. Data: name, SSN, DOB, state participant ID, and a vulnerable-individual flag. A computer matching agreement with FNA is required.
- **Query timing:** at application, recertification, and member add, **after** verifying SSN, residency, and identity.
- **Positive match:** initiate action within **10 days** and notify the other state.
  - Adverse action requires verification and a notice of match results with at least **10 days** to respond.
  - Notices must never reveal the location of the other match.
  - Share the resolution with the other state.
  - Normal processing timeliness standards still apply.

Source: https://www.ecfr.gov/current/title-7/section-272.18

### 7.3 Required federal reports

| Report | Content | Frequency | Source |
|---|---|---|---|
| **FNS-388** | Statewide issuance and participation: estimates for the current and prior month, actuals for the second preceding month. March and September reports add a project-area breakdown (Jan, Jul). | Monthly | 7 CFR 274.4 https://www.law.cornell.edu/cfr/text/7/274.4 ; Fed. Reg. 2026-11918 https://public-inspection.federalregister.gov/2026-11918.pdf |
| **FNS-388A** | Benefits and participation by project area (RI counties/offices) | Semi-annual | same |
| **FNS-366A** | Budget Projection Statement: projected federal costs by major function | Annual (submitted with the State Plan) | same; 7 CFR 272.2(c) |
| **FNS-366B** | Program Activity Statement: applications and recertifications approved, denied and approved late; expedited service; hearings; fraud investigations, disqualifications and prosecutions. Not applications received, nor claims ([07 §2.1](07-reporting-requirements.md)) | Quarterly | same ; https://www.fna.usda.gov/form/fns-366B |
| FNS-583 | E&T program activity, work registrants, ABAWDs | Quarterly (and Oct 1 count) | RI E&T plan |
| FNS-209 | Status of claims against households [unverified current form number] | Annual/quarterly | 7 CFR 273.18(m) |
| Annual State Report on Verification of SNAP Participation | eDRS, prisoner, and Death Master File match usage | Annual | Fed. Reg. 2026-11918 |
| SF-425 / FNS-778 | Federal financial reports (admin costs, now at 75% state share) | Quarterly | same |
| QC case data (FNS-380 series) | Sample reviews | Monthly sample | 7 CFR 275 |

OMB control: 0584-0083 (operating guidelines and forms); FPRS submission 0584-0594. https://public-inspection.federalregister.gov/2026-11918.pdf

---

## 8. Data elements

### 8.1 Per person

- **Identity:** legal name, aliases, DOB, sex, SSN (or SSN-applied date or good-cause flag), participant ID; identity verification source.
- **Relationships:** to every other co-resident (spouse, natural/adoptive/step parent-child, sibling, other relative, unrelated); `under_parental_control`; foster child; boarder, roomer, or live-in attendant status and the amount paid.
- **Food group:** purchases and prepares with whom; separate E/D household request and the inability-to-prepare evidence.
- **Citizenship/immigration:** citizen/national; LPR with adjustment date and prior status (refugee, asylee, etc.); CHE; COFA; USCIS document type, number, and expiry; SAVE case number and result; 40-quarters or military connection; date of entry; under-18, blind, or disabled exception.
- **Age-derived flags:** 60+ elderly; 16–59 general work band; 18–64 ABAWD band; 18–49 student band; 50+ student exemption.
- **Disability:** type (SSI, SSDI, VA, RSDI, Medicaid disability, other per 7 CFR 271.2); verification; permanent flag.
- **Student:** institution, enrollment level (half-time or more), exemption reason.
- **Work:** work registration date; exemption reason with start and end; E&T participation; voluntary quit and reduction-of-hours events; sanction history.
- **ABAWD:** status; exemption code and evidence; monthly hours (work, volunteer, training); countable-month ledger with clock window and state-of-use; regained-eligibility flag; community-partner exemption form.
- **Pregnancy:** due date (ABAWD exemption).
- **IHS-eligible Indian status:** ABAWD exemption.
- **Income** (one record per source): type (earned, self-employment, unearned: SS, SSI, UI, child support received, RI Works, and so on); employer; gross amount; frequency; pay dates; hours; verification type and date; budgeting method; exclusion code.
- **Expenses paid by the person:** medical (for E/D), dependent care, child support paid (with legal obligation evidence).
- **Disqualifications:** IPV (count and periods), drug felony, fleeing felon, eDRS match result.
- **Participation status per benefit month:** eligible member, excluded-full-count, excluded-prorate, non-member, with reason.
- **NAC:** vulnerable-individual flag; query results, match ID, resolution, and dates.
- **Contact and accessibility:** language (English, Spanish, Portuguese), notice preferences, alert opt-in.

### 8.2 Per household (SNAP case)

- Case ID; head of household; authorized representative(s) for application, EBT, and meals.
- Address; residency verification; homeless flag (to qualify for the $205.66 homeless shelter deduction); institution or shelter type.
- Application date and channel; expedited screening answers (gross under $150, liquid assets, rent + utilities); expedited flag and the 7-day due date; interview date, mode, and NOMI.
- **Categorical status:** all on RI Works, SSI, or GPA; BBCE (185% or 200% tier); the TANF Information Publication delivery record.
- Resources (if not categorically eligible): liquid accounts, vehicles (FMV and equity), other assets.
- **Shelter:** rent/mortgage, taxes, insurance, condo fees; heating/cooling bill evidence; utility types billed; LIHEAP receipt date and amount (counts for the SUA only with an E/D member); phone bill; shared-utility arrangement; unoccupied-home costs.
- **Computed budget snapshot per month:** every intermediate value in §3.1, plus the rule-set version.
- Certification period (start, end, length), reporting type (simplified or change), interim report due, sent, and received dates, recertification due date, ESAP flag.
- Issuance history: month, amount, type (regular, prorated, combined, supplemental, restored, state-funded, D-SNAP), EBT account, card status.
- Notices: type, date, language, content version.
- Fair hearings: request date, continued-benefits flag, decision and date.
- Claims: type (IPV, IHE, AE), amount, discovery date, recoupment rate, TOP referral.
- QC sample flags and review results.
- Linked program cases (Medicaid MAGI units, RI Works, CCAP, GPA), for joint processing and PA-aligned certification.

---

## 9. Open items and unverified points

1. The RI FY2027 SUA ($874) and TUA ($28) are confirmed only from the RI regulation. The FNA FY27 SUA memo (Aug 24, 2026) and FY27 table could not be retrieved (HTTP 403).
2. RI's elderly/disabled resource limit for FY2026 ($4,500) is inferred.
3. The FNA BBCE chart shows only 185% for RI. The RI regulation adds 200% for E/D households. Confirm with DHS which tier the system should enforce.
4. Status of the court decision on the Oct 31, 2025 FNS noncitizen memo, and of the revised memo (`fna.snap-obbbAlienEligibility.pdf`).
5. Current RI ABAWD waiver status after Sep 2026. Size of RI's discretionary exemption allotment for FY2027.
6. The QC variance exclusion extension to Apr 2, 2027 (Nov 19, 2026 memo), seen only in a search snippet.
7. RI EBT chip-card plans and any state-funded replacement of stolen benefits.
8. Field-level layouts of the FNS-366B and FNS-380-1. Obtain them from the FNA Partner Web or FPRS documentation.
9. Whether RI rounds 30% of net income up or uses the no-rounding option. Both give the same result in Example A.
10. Final enactment status of the 2026 farm bill (cost-share delay to FY2029).
