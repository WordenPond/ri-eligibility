# SNAP source check and review checklist (#117)

For the person reviewing Rhode Island SNAP policy. Every dated value in `api/params/snap/` and
every case in `api/golden/snap/` was compared with its primary source on **2026-12-12**. This was
an automated check, not a review: every entry stays `llm-draft` until a person approves it.

**How to use it:** take one batch at a time. Read the corrections and open questions that its
rows mention, tick each row you agree with, then sign the batch. After sign-off, change those
entries from `llm-draft` to `reviewed` as [parameters.md](parameters.md) describes.

**Results**
- **matches:** the figure, date and expectation were seen in the source.
- **fixed:** something differed from the source and was corrected here (D1 to D4, or a citation).
- **conflict:** it matches the cited source, but another source, or another section, disagrees.
- **partly not retrievable:** part of it could not be seen in any source.
- **new:** a case added with a correction.

Golden figures were worked out from the sources by hand or with a separate script, not by
running the rules.

## Corrections made

| | What was wrong | Source | Effect on households |
|---|---|---|---|
| D1 | The FY2027 minimum benefit was $24, worked out as 8% of the rounded $306 maximum | FNA FY2027 Minimum Allotments, table 1: $25; RICR 1.5.1(A)(7)(b)(2), 1.15(A)(6)(a). RICR 1.15.1(D)(4)(c) still says $24 | Households of one or two on the minimum got $1 a month too little |
| D2 | One- and two-person households eligible through a TANF-funded service had to pass the net income test | RICR 1.15(A)(6)(a): they "do not have to meet the net income standard in order to be eligible for the minimum monthly benefit" | They were denied instead of getting at least $25 a month |
| D3 | Income amounts were added with their cents and rounded once | RICR 1.15(C)(1): "each income information entry is rounded to a whole dollar amount" | Income could be off by a dollar or more when there are several amounts |
| D4 | The ABAWD extension allowed any three months | 7 CFR 273.24(e), RICR 1.11.9(G)(2): up to three *consecutive* months | Someone could get an extension month after the three-month run had ended |

Citation fixes: eCFR links for 273.2, 273.5 and 273.7 named the wrong subpart; five paragraph
references in `income_treatment.yaml`; and the sources of the age 65 and child under 14 cases.

## Questions for a person to decide

Nothing was changed for these.

| | Question | What the sources say | What the rules do now |
|---|---|---|---|
| C1 | Is the homeless amount ($205.66) a deduction or an estimate of shelter cost? | 7 U.S.C. 2014(e)(6)(D), 7 CFR 273.9(d)(6)(i) and 273.10(e)(1)(i)(G) subtract it from income. RICR 1.5.7(A)(6)(e)(1)(AA) calls it a "standard shelter expense estimate" | Follow RICR. In the golden case net income is $369; under the statute it would be about $177, so the allotment would be higher |
| C2 | Is the shelter total rounded before it is compared with half of income? (#103) | RICR 1.15(C) settles income rounding. It says shelter and medical costs "are not rounded until totaled", not what happens next | Keep the cents until the deduction is rounded. The other reading can change it by $1 |
| C3 | Is there a 200% gross limit for households with an elderly or disabled member? (#55) | RICR 1.15(E)(1) and Table V: yes. RICR 1.15(A)(6) and FNA's November 2026 categorical eligibility chart: 185% only | Use 200% |
| C4 | Are $874 (utilities) and $28 (telephone) approved for FY2027? (#56) | RICR 1.5.7. FNA's public page lists only FY2026 ($844 and $27) | Use RICR's figures |
| C5 | Does the ABAWD exception start at 65 or after 65? (#109) | 7 U.S.C. 2015(o)(3)(A): "over 65". RICR 1.11.9 and a USDA paper of October 22, 2025: through 64 | 65 is excepted |
| C6 | Does any child under 14 in the household except an adult? (#109) | The statute requires "responsibility for a dependent child". RICR 1.11.9(F)(1)(c), (e) excepts every member of the household | Follow RICR |
| C7 | Are people aged 60 to 64 subject to the time limit? (#109) | The statute's exception covers 2015(d)(2), not the age limit in (d)(1). The USDA paper and California's ACL 25-93 agree. RICR refers to 1.11.1 as a whole | Subject |
| C8 | Which permanent residents skip the five-year wait? (#105) | RICR 1.4.2(D)(2). A federal court order (D. Or., 6:25-cv-02186, September 17, 2026) supports it for former refugees, asylees, people with deportation withheld and certain Afghan and Ukrainian parolees. USDA's revised memo could not be opened | Follow RICR |
| C9 | Can a household with a child be in ESAP? | RICR 1.24.2: "all adult members". RICR 1.8(A)(1): "entirely"; 1.13.1(A)(1)(a)(1): "all members" | Adults only |
| C10 | Does the net test apply to service-eligible households of three or more? | RICR 1.15(E)(1) compares net income with Table II. RICR 1.5.1(A)(7)(b) and 7 CFR 273.2(j)(2) pay whatever the normal calculation gives | Apply the net test |

## Could not be retrieved

- **USDA guidance portal (`www.usda.gov`), 403 to automated requests:** the FY2027 utility
  allowance memo, the FY2027 cost-of-living memo, the revised ABAWD exceptions memo, ABAWD
  time-limit Q&A #1, the revised noncitizen memo (November 19, 2026) and noncitizen Q&A #1. A
  person should open these in a browser; they bear on C4 to C8.
- **eCFR web pages** send automated clients to an access form. The CFR text was read through
  eCFR's public API instead (as of 2026-12-10), so the links themselves were not opened.

## Rules not covered yet

Found while checking; these are missing features, not wrong values.
- Earnings of students under 18 are not excluded (273.9(c)(7), RICR 1.5.3).
- An ineligible member's share of shelter and dependent care costs is not prorated
  (273.11(c)(2)(iii), RICR 1.5.6(A)(1)(a)(3)).
- A household with a member disqualified for a program violation can't be categorically eligible
  (273.2(j)(2)(vii)); the rules don't check this.
- Simplified reporters subject to the ABAWD limit must report falling below 20 hours
  (273.12(a)(5)(iii)(G)(2)).

## Checklist

### Batch 1. Allotments

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `allotment.counts` | 2026-10-25 | matches | 273.10(a)(1), (e)(2); RICR 1.15(A)(6)(a), 1.15.1 | Size 2, 30 days, day 15 | [ ] |
| `allotment.maximum` | 2025-10-01 | matches | FNS table 1; FY2027 also RICR 1.15.1(D)(4)(d) | Sizes 9 to 18+ are listed for FY2027 only | [ ] |
| `allotment.maximum` | 2026-10-01 | matches | FNS table 1; FY2027 also RICR 1.15.1(D)(4)(d) | Sizes 9 to 18+ are listed for FY2027 only | [ ] |
| `allotment.minimum` | 2025-10-01 | **fixed** | FNA Minimum Allotments, table 1; 7 U.S.C. 2017(a) | New file. Replaces 8% of the rounded maximum, which gave $24 for FY2027. See D1 | [ ] |
| `allotment.minimum` | 2026-10-01 | **fixed** | FNA Minimum Allotments, table 1; 7 U.S.C. 2017(a) | New file. Replaces 8% of the rounded maximum, which gave $24 for FY2027. See D1 | [ ] |
| `allotment.minimum_initial_issuance` | 2025-01-17 | matches | 273.10(e)(2)(ii)(B); RICR 1.15.1(C)(3)(c) | $10 | [ ] |
| `allotment.shares` | 2025-01-17 | **fixed** | 273.10(e)(2)(ii)(A); RICR 1.15.1(D)(2) | 30% matches. The 8% share was removed. See D1 | [ ] |

| Golden case in `allotment.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Example A: working parent of two, rent and heating, shelter deduction capped | matches | [Worked by hand from 218-RICR-20-00-1 sections 1.5.7, 1.15(D), 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,083 - 769 = 314; 94.2 up to 95; 808 - 95 = 713 | [ ] |
| Example A with heat included and only a phone: no utility allowance | matches | [Worked by hand from 218-RICR-20-00-1 sections 1.5.7, 1.15(D), 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 928 - 541.50 = 386.50, 387; 696; 208.8 up to 209; 599 | [ ] |
| Example A applying on November 18: prorated, issued with December | matches | [Worked by hand from 218-RICR-20-00-1 sections 1.5.7, 1.15(D), 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 713 x 13 / 30 = 308.97, 308 | [ ] |
| Applying on the 31st counts as the 30th | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 713 / 30 = 23.77, 23 | [ ] |
| Example B: elderly woman alone gets the maximum | matches | [Worked by hand from 218-RICR-20-00-1 sections 1.5.7, 1.15(D), 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,400 - 217 - 183 = 1,000; 1,774 - 500 = 1,274; net 0; 306 | [ ] |
| A one-person household gets at least the $25 minimum benefit | **fixed** | [USDA FNA, SNAP FY2027 Minimum Allotments, Table 1 ($25); 7 U.S.C. 2017(a)](https://www.fna.usda.gov/sites/default/files/resource-files/snap-fy27MinimumAllotments.pdf) | Expected $24 before. Net 1,023; 306.9 up to 307. See D1 | [ ] |
| A woman alone, categorically eligible but over the net limit, gets the $25 minimum | new | [218-RICR-20-00-1 sections 1.5.1(A)(7)(b)(2), 1.15(A)(6)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,400 - 217 = 2,183; 654.9 up to 655; minimum $25. See D2 | [ ] |
| A household of three, all on assistance, entitled to nothing is denied | matches | [7 CFR 273.10(e)(2)(iii)(A); 218-RICR-20-00-1 section 1.15.1(D)(4)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Applying on the 28th gets three days of the maximum | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An initial month under $10 issues nothing, though the monthly allotment is $71 | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A household that fails the income tests gets no allotment | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 2. Income limits, deductions and resources

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `deduction.amounts` | 2026-10-01 | conflict | RICR 1.5.7(A)(6), (B), (C); FNA tables 3 and 4 | All seven figures match RICR; $769 and $205.66 also match FNA. $874 and $28 were seen only in RICR (C4). How $205.66 is used is in conflict (C1) | [ ] |
| `deduction.shares` | 2025-01-17 | matches | 273.9(d)(2), (d)(6)(ii) | 20% and 50% | [ ] |
| `deduction.standard` | 2026-10-01 | matches | RICR 1.5.7 table; FNA table 2 | 217, 217, 217, 229, 268, 308 | [ ] |
| `income_limit.bbce_185` | 2026-10-01 | matches | RICR 1.15(E) Table IV | All 16 sizes and the increment | [ ] |
| `income_limit.bbce_200` | 2026-10-01 | conflict | RICR 1.15(E) Table V | Figures match RICR; whether the tier exists is in conflict (C3) | [ ] |
| `income_limit.gross_130` | 2025-10-01 | matches | FNS table 2; FY2027 also RICR Table I |  | [ ] |
| `income_limit.gross_130` | 2026-10-01 | matches | FNS table 2; FY2027 also RICR Table I |  | [ ] |
| `income_limit.net_100` | 2025-10-01 | matches | FNS table 1; FY2027 also RICR Table II |  | [ ] |
| `income_limit.net_100` | 2026-10-01 | matches | FNS table 1; FY2027 also RICR Table II |  | [ ] |
| `resource_limit` | 2026-10-01 | matches | RICR 1.5.5(B)(1); FNA asset limits | $4,750 and $3,000 | [ ] |

| Golden case in `income.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A worker with rent and heating costs, shelter deduction capped | matches | [218-RICR-20-00-1 sections 1.5.7, 1.15(E); 7 CFR 273.10(e)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,500 - 300 - 217 = 983; 1,674 - 491.50 over cap; 983 - 769 = 214 | [ ] |
| Gross income over 130% fails without categorical eligibility | matches | [FNS FY2027 Income Eligibility Standards Table 2: $1,729 for one](https://fns-prod.azureedge.us/sites/default/files/resource-files/snap-fy27-incomeEligibilityStandards.pdf) | 1,800 > 1,729 | [ ] |
| The same household qualifies through a TANF-funded service, with no resource test | matches | [218-RICR-20-00-1 section 1.15(E)(1)(b), Table IV ($2,461 for one)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,800 <= 2,461; 1,223 - 769 = 454 | [ ] |
| An elderly woman gets the standard medical deduction and uncapped shelter costs | matches | [218-RICR-20-00-1 section 1.5.7(A)(6)(c), (e), (B), (C)(2)(c)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,500; 1,574 - 750 = 824; 676 | [ ] |
| Medical costs over $218 are deducted as actual costs over $35 | matches | [218-RICR-20-00-1 section 1.5.7(B)(3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 300 - 35 = 265; 1,418 - 865 = 553 | [ ] |
| Resources over $3,000 fail a household with no elderly or disabled member | matches | [218-RICR-20-00-1 section 1.5.5(B)(1)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 3,001 > 3,000 | [ ] |
| Net income over 100% fails even when gross income passes | matches | [FNS FY2027 Table 1: $1,330 for one](https://fns-prod.azureedge.us/sites/default/files/resource-files/snap-fy27-incomeEligibilityStandards.pdf) | 1,700 - 217 = 1,483 > 1,330 | [ ] |
| One person eligible through a service need not meet the net test | **fixed** | [218-RICR-20-00-1 sections 1.15(A)(6)(a), 1.5.1(A)(7)(b)(2), 1.15(E) Table V ($2,660 for one)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Expected a denial before. 2,600 - 217 = 2,383. See D2; also relies on the 200% tier (C3) | [ ] |
| A household where everyone gets SSI or RI Works meets the tests outright | matches | [7 CFR 273.2(j)(2)(i); 218-RICR-20-00-1 section 1.5.1](https://www.ecfr.gov/current/title-7/section-273.2) | 273.2(j)(2)(i). $5,000 wages with SSI is not a realistic household | [ ] |
| A member without an SSN has all but their share of income counted | matches | [7 CFR 273.11(c)(2)(ii); 218-RICR-20-00-1 section 1.5.2](https://www.ecfr.gov/current/title-7/section-273.11) | 500 + 1,000 / 2 = 1,000; 20% = 200 | [ ] |
| Child support paid is excluded from income; the 20% still applies to all earnings | matches | [218-RICR-20-00-1 section 1.5.3; 7 CFR 273.10(e)(1)(i)(B)](https://www.ecfr.gov/current/title-7/section-273.10) | 1,500 - 300 = 1,200; less 300 and 217 = 683 | [ ] |
| Each income amount is rounded to a whole dollar before they are added | new | [218-RICR-20-00-1 section 1.15(C)(1); 7 CFR 273.10(e)(1)(ii)(A)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 501 + 11 = 512. See D3 | [ ] |
| A homeless household with shelter costs uses the homeless shelter estimate | conflict | [218-RICR-20-00-1 section 1.5.7(A)(6)(e)(1)(AA): $205.66](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | RICR: 205.66 - 191.50 = 14.16, net 369. Statute: 600 - 217 - 205.66 = net 177. See C1, C2 | [ ] |

Reviewed by: ____________  Date: __________

### Batch 3. Household and income treatment

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `child_support_paid` | 2026-10-25 | matches | RICR 1.5.3 | Exclusion | [ ] |
| `household.ages` | 2019-06-14 | matches | 273.1(b)(1)(ii), (iii), (b)(2); RICR 1.2.2 | 22, 18, 60 | [ ] |
| `household.elderly_disabled_separate_income_limit` | 2025-10-01 | matches | FNS table 3; FY2027 also RICR Table III |  | [ ] |
| `household.elderly_disabled_separate_income_limit` | 2026-10-01 | matches | FNS table 3; FY2027 also RICR Table III |  | [ ] |
| `income_treatment` | 2025-01-17 | **fixed** | 273.9(b), (c) | Treatments match. Five paragraph references in the comments were wrong or missing and are corrected. Gains on business equipment are earned income ((b)(1)(ii)), but `capital_gains` is excluded: record them as self-employment | [ ] |
| `ineligible_noncitizen_income` | 2026-10-25 | matches | RICR 1.5.2, 1.5.6(A)(1)(a) | Prorated. The second section is added to the citation | [ ] |

| Golden case in `household.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Adult siblings who buy and cook together are one household | matches | [7 CFR 273.1(a)(3)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| Roommates who buy and cook separately are separate households | matches | [7 CFR 273.1(a)(2)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| Spouses are one household even if they buy food separately | matches | [7 CFR 273.1(b)(1)(i)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A 21-year-old living with a parent must be included | matches | [7 CFR 273.1(b)(1)(ii)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A 22-year-old who buys and cooks separately is a separate household | matches | [7 CFR 273.1](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A grandchild under 18 in a grandparent's parental control is included | matches | [7 CFR 273.1(b)(1)(iii)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A boarder paying reasonable board is not in the household unless asked | matches | [7 CFR 273.1(b)(3)(ii)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A boarder cannot take part on their own | matches | [7 CFR 273.1(b)(3)(ii)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A foster child joins the household at its request | matches | [7 CFR 273.1(b)(4)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A live-in attendant who eats with the family is still separate | matches | [7 CFR 273.1(b)(6)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| An elderly man unable to cook is separate when the others' income is under 165% | matches | [7 CFR 273.1(b)(2); FNS FY2027 Income Eligibility Standards Table 3 ($2,976 for two)](https://fns-prod.azureedge.us/sites/default/files/resource-files/snap-fy27-incomeEligibilityStandards.pdf) |  | [ ] |
| Separate status is refused when the others' income is over 165% | matches | [7 CFR 273.1(b)(2)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A nursing home resident cannot take part | matches | [7 CFR 273.1(b)(7)(vi)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A homeless shelter resident is a separate household | matches | [7 CFR 273.1(b)(7)(vi)(E)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| Ineligible members stay for budgeting but not in the size | matches | [7 CFR 273.11(c)(1)-(3), (d); 218-RICR-20-00-1 section 1.5.2](https://www.ecfr.gov/current/title-7/section-273.11) |  | [ ] |
| A household nobody can take part in | matches | [7 CFR 273.1(b)(7)(iii)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 4. Immigration status and students

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `federal_minimum_wage` | 2009-07-24 | matches | 29 U.S.C. 206(a)(1)(C) | $7.25 | [ ] |
| `noncitizen.lpr_thresholds` | 2003-10-01 | matches | 8 U.S.C. 1612(a)(2)(B), (I), (J); RICR 1.4.2(D)(4) | 40, 18, 65 | [ ] |
| `noncitizen.lpr_without_conditions` | 2026-10-25 | matches | RICR 1.4.2(D)(2), (3) | See C8 | [ ] |
| `noncitizen.qualified_months` | 2003-04-01 | matches | 8 U.S.C. 1612(a)(2)(L) | 60 months | [ ] |
| `noncitizen.status_treatment` | 2025-07-04 | matches | P.L. 119-21 section 10108; RICR 1.4.2 |  | [ ] |
| `student.limits` | 2019-06-14 | matches | 273.5(b)(1), (5), (8) to (10) | Link corrected (subpart C) | [ ] |

| Golden case in `immigration.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A citizen can take part | matches | [7 U.S.C. 2015(f) as rewritten by P.L. 119-21 section 10108](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| A Cuban and Haitian entrant can take part without further conditions | matches | [7 U.S.C. 2015(f) as rewritten by P.L. 119-21 section 10108](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| A refugee who has not become a permanent resident cannot take part | matches | [7 U.S.C. 2015(f) as rewritten by P.L. 119-21 section 10108](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| A permanent resident who was a refugee needs no further condition | matches | [218-RICR-20-00-1 section 1.4.2(D)(2)(g); 8 U.S.C. 1612(a)(2)(A)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A permanent resident four years in status with no other condition cannot take part | matches | [8 U.S.C. 1612(a)(2)](https://www.govinfo.gov/content/pkg/USCODE-2024-title8/html/USCODE-2024-title8-chap14-subchapI-sec1612.htm) |  | [ ] |
| Five years in a qualified status, counted to the benefit month | matches | [8 U.S.C. 1612(a)(2)](https://www.govinfo.gov/content/pkg/USCODE-2024-title8/html/USCODE-2024-title8-chap14-subchapI-sec1612.htm) |  | [ ] |
| Forty quarters of work qualify a recent permanent resident | matches | [8 U.S.C. 1612(a)(2)](https://www.govinfo.gov/content/pkg/USCODE-2024-title8/html/USCODE-2024-title8-chap14-subchapI-sec1612.htm) |  | [ ] |
| A permanent resident child under 18 can take part | matches | [8 U.S.C. 1612(a)(2)](https://www.govinfo.gov/content/pkg/USCODE-2024-title8/html/USCODE-2024-title8-chap14-subchapI-sec1612.htm) |  | [ ] |
| Someone 65 or older and lawfully here on August 22, 1996 can take part | matches | [8 U.S.C. 1612(a)(2)](https://www.govinfo.gov/content/pkg/USCODE-2024-title8/html/USCODE-2024-title8-chap14-subchapI-sec1612.htm) |  | [ ] |
| A permanent resident's unknown history leaves the decision open | matches | [8 U.S.C. 1612(a)(2)](https://www.govinfo.gov/content/pkg/USCODE-2024-title8/html/USCODE-2024-title8-chap14-subchapI-sec1612.htm) |  | [ ] |
| Unknown status leaves the decision open | matches | [7 U.S.C. 2015(f) as rewritten by P.L. 119-21 section 10108](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |

| Golden case in `student.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Someone not enrolled in higher education is not affected | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| A 20-year-old full-time student with no exemption cannot take part | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| Working 20 paid hours a week exempts a student | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| A self-employed student must also earn the minimum wage for 20 hours | matches | [7 CFR 273.5(b)(5); 29 U.S.C. 206(a)(1)(C): 20 x $7.25 = $145](https://www.ecfr.gov/current/title-7/section-273.5) |  | [ ] |
| A student aged 50 is exempt | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| Caring for a child under 6 exempts a student | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| A child of 8 exempts a student only without adequate child care | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| A full-time single parent of a child of 8 is exempt whatever the child care | matches | [7 CFR 273.5(b)(10); 218-RICR-20-00-1 section 1.4.13(A)(6)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Whether child care is adequate is asked when it matters | matches | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 5. Work registration and the ABAWD time limit

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `abawd.clock_start` | 2023-09-01 | partly not retrievable | RI DHS notice, 7/29/2026 | The notice gives only the end, August 31, 2026. The start is worked out as 36 months earlier | [ ] |
| `abawd.clock_start` | 2026-09-01 | matches | RI DHS notice, 7/29/2026 | The 2026-09-01 start is stated | [ ] |
| `abawd.limits` | 2025-07-04 | conflict | 7 U.S.C. 2015(o)(2), (3); RICR 1.11.9 | Figures match RICR. Age and child wording differ from the statute (C5, C6) | [ ] |
| `work.registration` | 2025-01-17 | matches | 273.7(b)(1); RICR 1.11.1(A) | Link corrected (subpart C) | [ ] |

| Golden case in `work_registration.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| An unemployed 30-year-old must register for work | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A 60-year-old is exempt | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A 17-year-old head of household not in school must register | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A 17-year-old who is not the head of household is exempt | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| Earning the minimum wage for 30 hours exempts a worker on fewer hours | matches | [7 CFR 273.7(b)(1)(vii): $7.25 x 30 = $217.50](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A parent caring for a child under 6 is exempt | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| Unknown age leaves registration undecided | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |

| Golden case in `abawd.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A 40-year-old with no work and no months used is within the limit, and the month counts | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Three countable months in this clock end eligibility | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Months counted in the previous clock do not count | matches | [RI DHS notice of 7/29/2026: new 36-month clock from September 1, 2026](https://dhs.ri.gov/sites/g/files/xkgbur426/files/2026-07/abawd%20update%202026.final_.pdf) |  | [ ] |
| A 64-year-old is subject to the limit after P.L. 119-21 | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| A 65-year-old is excepted | conflict | [218-RICR-20-00-1 section 1.11.9(F)(1)(a); 7 U.S.C. 2015(o)(3)(A) says over 65; see #109](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | RICR 18 to 64; statute "over 65" (C5). Source now cites RICR | [ ] |
| Living with a 14-year-old no longer excepts a parent | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Living with a 13-year-old excepts an adult | conflict | [218-RICR-20-00-1 section 1.11.9(F)(1)(c), (e); 7 U.S.C. 2015(o)(3)(C) requires responsibility for the child; see #109](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | RICR: anyone in the household; statute: responsibility (C6). Source now cites RICR | [ ] |
| Working 20 hours a week meets the requirement and the month does not count | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Someone exempt from work registration is excepted | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Eighty hours in 30 days regains eligibility | matches | [7 CFR 273.24(d); RICR 1.11.9(G)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Losing the work that regained eligibility allows three more months, once | **fixed** | [7 CFR 273.24(e); RICR 1.11.9(G)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Same outcome. The old facts listed one month as both countable and extended. See D4 | [ ] |
| The three more months run in a row from the first, even if one went unused | new | [7 CFR 273.24(e); RICR 1.11.9(G)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | First extension month February; ends after April. See D4 | [ ] |
| A 62-year-old is exempt from work registration but subject to the time limit | conflict | [7 U.S.C. 2015(d)(1)(A), (d)(2), (o)(3)(D) (P.L. 119-21 section 10102); see #109](https://www.govinfo.gov/content/pkg/USCODE-2024-title7/html/USCODE-2024-title7-chap51-sec2015.htm) | 2015(d)(1) against (d)(2); see C7 | [ ] |
| Twelve hours of work and eight in a work program meet the requirement together | matches | [7 CFR 273.24(a)(1)(iii)](https://www.ecfr.gov/current/title-7/section-273.24) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 6. Certification and expedited service

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `certification.periods` | 2026-10-25 | conflict | RICR 1.8(A), 1.13.1, 1.13.2, 1.24.2, 1.24.6 | Figures match. RICR sections disagree on who joins ESAP (C9) | [ ] |
| `expedited.days` | 2020-07-14 | matches | 273.2(i)(3)(i); RICR 1.3.9(B)(2) | 7 days. Link corrected (subpart A) | [ ] |
| `expedited.limits` | 2020-07-14 | matches | 273.2(i)(1); RICR 1.3.9(A) | $150 and $100. Link corrected (subpart A) | [ ] |

| Golden case in `certification.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A working parent is a simplified reporter certified for 12 months | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An elderly couple on Social Security join ESAP for 36 months | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A grandmother raising a grandchild with no earnings still qualifies for ESAP | conflict | [218-RICR-20-00-1 section 1.24.2: all adult members elderly or disabled](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Follows RICR 1.24.2 (C9) | [ ] |
| Any earnings rule out ESAP | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A household with a farmworker reports changes and is certified for 24 months | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An adult of unknown age leaves ESAP undecided | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |

| Golden case in `expedited.yaml` | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| No income and $40 in cash gets benefits within seven days | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| Income of $149 with $101 in cash is not expedited on the first test | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| Income and cash below rent and the utility allowance | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| A destitute farmworker household with $100 is expedited | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| Unknown cash leaves the screening open | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |

Reviewed by: ____________  Date: __________
