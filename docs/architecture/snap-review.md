# SNAP source check and review checklist (#117)

For the person who reviews Rhode Island SNAP policy. **Start with the
[instructions](../review/README.md).** This page lists every figure in `api/params/snap/` and every
case in `api/golden/snap/`. A test fails when a draft is missing here.

**The check was automated. It is not a review.** Every entry stays `llm-draft` until a person
approves it.

| Entries | Compared with the sources |
|---|---|
| The 36 values and 92 cases there were at #117 | December 12, 2026 |
| The 15 values added since (#113, #114) | December 13, 2026 |
| **The 118 cases added since (#113)** | **Not yet** |

**Results**
- **matches:** the figure, date and expectation were seen in the source.
- **fixed:** something differed from the source and was corrected (D1 to D4, or a citation).
- **conflict:** it matches the cited source, but another source, or another section, disagrees.
- **partly not retrievable:** part of it could not be seen in any source.
- **new:** a case added with a correction.
- **not compared:** written from the source it names, together with the rule, and not checked again.
  The working is copied from the case.

In the cases that were compared, the expected figures were worked out from the sources by hand or
with a separate script, not by running the rules.

**Short forms:** `allotment.counts` is the file `api/params/snap/allotment/counts.yaml`. RICR is
218-RICR-20-00-1 in its version of October 25, 2026, and 273.10 is a section of 7 CFR.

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
| C10 | Does the net test apply to service-eligible households of three or more? | RICR 1.15(E)(1) compares net income with Table II. RICR 1.5.1(A)(7)(b) pays whatever the normal calculation gives. 273.9(a), 273.2(j)(2)(xi)(B) and FNS Handbook 310 section 1061.3 say that no categorically eligible household has to meet the net limit | Apply the net test |

## Could not be retrieved

- **USDA guidance portal (`www.usda.gov`), 403 to automated requests:** the FY2027 utility
  allowance memo, the FY2027 cost-of-living memo, the revised ABAWD exceptions memo, ABAWD
  time-limit Q&A #1, the revised noncitizen memo (November 19, 2026) and noncitizen Q&A #1. A
  person should open these in a browser; they bear on C4 to C8.
- **eCFR web pages** send automated clients to an access form. The CFR text was read through
  eCFR's public API instead (as of 2026-12-10), so the links themselves were not opened.

## Rules not covered yet

The full list is in [snap-determination.md](snap-determination.md#not-covered-yet). This check found
four gaps. #113 closed three: the earnings of students under 18, an ineligible member's share of
shelter and dependent care costs, and categorical eligibility with a disqualified member. The fourth
is open: whether simplified reporters under the time limit have to report working less than 20 hours
(273.12(a)(5)(iii)(G)(2); #133).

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

| Golden case in [`allotment.yaml`](../../api/golden/snap/allotment.yaml) | Result | Source | Working or notes | OK |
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
| `excluded_resources` | 2026-10-25 | matches | RICR 1.5.5(D)(1)(c)(1), (d)(1)(AA); 273.8(e)(2) | One vehicle per adult, at most two; one burial lot per member. The exclusion doesn't say from what age someone is an adult. 18 is read from RICR 1.5.5(M)(4) | [ ] |
| `expense_averaging_months` | 2026-10-25 | matches | RICR 1.5.7(A)(3), (A)(5)(b); 273.10(d)(3) | The months between two bills | [ ] |
| `expense_treatment` | 2026-10-25 | matches | RICR 1.5.7(A)(6), (C); 273.9(d); P.L. 119-21 section 10104 | The statute excludes internet costs (7 U.S.C. 2014(e)(6)(E)). 273.9(d)(6)(iii) still lets a limited allowance include them | [ ] |
| `resource_treatment` | 2026-10-25 | matches | RICR 1.5.5(D), (F), (G)(36), (37), (J)(1); 273.8(c), (e) | Burial funds are asked about: 273.8(e)(2) excludes one funeral agreement per member, and RICR doesn't mention them | [ ] |
| `vehicle_value` | 2026-10-25 | matches | RICR 1.5.5(H)(6), (M)(1), (M)(5); 273.8(e)(3)(i)(G), (e)(18), (f)(1) | $4,650 and $1,500. At exactly $1,500 RICR disagrees with itself: (H)(6)(c) leaves out a return of "not more than" $1,500, but (M)(1)(a)(2)(CC) equity of "less than" $1,500. The rules leave it out | [ ] |

| Golden case in [`income.yaml`](../../api/golden/snap/income.yaml) | Result | Source | Working or notes | OK |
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

| Golden case in [`expenses.yaml`](../../api/golden/snap/expenses.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Rent, child care and a heating bill add up by kind | not compared | [218-RICR-20-00-1 section 1.5.7(A)(6), (C); 7 CFR 273.9(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Rent an ineligible parent pays from their own income counts less their share | not compared | [7 CFR 273.11(c)(2)(iii); 218-RICR-20-00-1 section 1.5.6(A)(1)(a)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | two of three shares | [ ] |
| The same rent counts in full when the ineligible parent has no income | not compared | [7 CFR 273.11(c)(2)(iii); 218-RICR-20-00-1 section 1.5.6(A)(1)(a)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| A household with a disabled member and no heating bill is asked about energy assistance | not compared | [P.L. 119-21 section 10103; 218-RICR-20-00-1 section 1.5.7(C)(2)(c)](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Verified energy assistance brings the allowance to a household with an elderly member | not compared | [P.L. 119-21 section 10103; 218-RICR-20-00-1 section 1.5.7(C)(2)(c)](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| A household without an elderly or disabled member is not asked about energy assistance | not compared | [P.L. 119-21 section 10103; 218-RICR-20-00-1 section 1.5.7(C)(2)(c)](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| A bill someone outside the household pays is not the household's expense | not compared | [7 CFR 273.11(d)(1); 218-RICR-20-00-1 section 1.5.6(C)(4)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| A homeless household that pays only for water has shelter costs | not compared | [218-RICR-20-00-1 section 1.5.7(A)(6)(e)(1)(AA), (DD); 7 CFR 273.9(d)(6)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Rent below the homeless shelter estimate raises the question whether they are homeless | not compared | [218-RICR-20-00-1 section 1.5.7(A)(6)(e)(1)(AA), (DD); 7 CFR 273.9(d)(6)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |

| Golden case in [`monthly_expense.yaml`](../../api/golden/snap/monthly_expense.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Monthly rent is taken as the household reports it | not compared | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Weekly rent is converted like weekly income, and the cents are kept | not compared | [7 CFR 273.10(d)(5), (e)(1)(ii); 218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 225 x 4.3333 = 974.9925 | [ ] |
| A heating bill has to be verified because it brings the utility allowance | not compared | [7 CFR 273.2(f)(1)(iii), (iv), (xii); 218-RICR-20-00-1 section 1.5.7(C)(2)(j)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |
| The household's word is enough for dependent care | not compared | [218-RICR-20-00-1 section 1.6.3(A)(4)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Verified medical costs of an elderly or disabled member count | not compared | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Anyone else's medical costs do not count, so nobody has to verify them | not compared | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A medical bill that could be either person's asks whose it is | not compared | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A yearly tax bill is averaged when the household chooses that | not compared | [7 CFR 273.10(d)(3); 218-RICR-20-00-1 section 1.5.7(A)(3), (A)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10) |  | [ ] |
| Until the household has chosen, a yearly bill stays open | not compared | [7 CFR 273.10(d)(3); 218-RICR-20-00-1 section 1.5.7(A)(3), (A)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10) |  | [ ] |
| A household that does not average says what is billed this month | not compared | [7 CFR 273.10(d)(3); 218-RICR-20-00-1 section 1.5.7(A)(3), (A)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10) |  | [ ] |
| Dependent care an ineligible member pays counts less the ineligible members' shares | not compared | [Wisconsin FoodShare Handbook 4.7.5, applying 7 CFR 273.11(c)(2)(iii)](https://www.emhandbooks.wisconsin.gov/fsh/policy_files/4/47/4.7.5.htm) | 275 x 3/5 | [ ] |
| Alimony paid is not an expense SNAP deducts | not compared | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Another utility has to be described, because internet service is never deducted | not compared | [7 U.S.C. 2014(e)(6)(E) as added by P.L. 119-21 section 10104](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |

| Golden case in [`resources.yaml`](../../api/golden/snap/resources.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Cash and bank accounts count, and are the liquid resources | not compared | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| The home, retirement savings, life insurance and one burial lot do not count | not compared | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Stocks count but are not liquid for expedited service | not compared | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| What is owed on something comes off its value | not compared | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Two adults keep their two most valuable vehicles out of the count | not compared | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | even if the third counted in full it is $2,500 | [ ] |
| One adult's second vehicle is asked about when it could matter | not compared | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Nothing a member who receives SSI or RI Works owns counts, but their cash is still liquid | not compared | [7 CFR 273.8(e)(17); 218-RICR-20-00-1 section 1.5.5(G)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) |  | [ ] |
| A shown half share of a joint account counts as half | not compared | [7 CFR 273.8(d); 218-RICR-20-00-1 section 1.5.5(J)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) |  | [ ] |
| A half share nobody has shown keeps the count open when it decides the limit | not compared | [7 CFR 273.8(d); 218-RICR-20-00-1 section 1.5.5(J)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) |  | [ ] |
| An account the member has shown they cannot get at does not count | not compared | [7 CFR 273.8(d); 218-RICR-20-00-1 section 1.5.5(J)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) |  | [ ] |
| Everything an ineligible member owns counts | not compared | [7 CFR 273.11(c)(2)(i); 218-RICR-20-00-1 section 1.5.6(A)(1)(a)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| An ineligible student is not a member, so what they own does not count | not compared | [7 CFR 273.11(d)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| Land worth less than the higher limit needs no questions in an elderly member's household | not compared | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| The same land is asked about where the lower limit applies | not compared | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A second car that would bring $1,500 or less does not count | not compared | [218-RICR-20-00-1 section 1.5.5(H)(6), (M)(1), (M)(5); 7 CFR 273.8(e)(3)(i)(G), (f)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A second car counts for its value over $4,650 when that is more than what it would bring | not compared | [218-RICR-20-00-1 section 1.5.5(H)(6), (M)(1), (M)(5); 7 CFR 273.8(e)(3)(i)(G), (f)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 7,000 - 4,650, not the 2,000 it is worth after the loan | [ ] |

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
| `child_earnings` | 2026-10-25 | matches | RICR 1.5.3(A)(14); 273.9(c)(7) | Under 18. RICR asks for at least half-time enrollment, 273.9(c)(7) doesn't. See [the interpretations](snap-determination.md#interpretations-to-confirm) | [ ] |
| `income_conversion` | 2026-10-25 | matches | RICR 1.5.4(D)(1), 1.6.8(C)(5); 273.10(c)(2) | 4.3333, 2.1666 and 12 are stated. That pay twice a month counts twice is only implied | [ ] |

| Golden case in [`household.yaml`](../../api/golden/snap/household.yaml) | Result | Source | Working or notes | OK |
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
| A spouse in a nursing home is not in the household | not compared | [7 CFR 273.1(b)(7)(vi); 218-RICR-20-00-1 section 1.2.8(A)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |

| Golden case in [`monthly_income.yaml`](../../api/golden/snap/monthly_income.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Weekly pay counts 4.3333 times | not compared | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 500 x 4.3333 = 2,166.65 | [ ] |
| Biweekly pay counts 2.1666 times | not compared | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 980.40 x 2.1666 = 2,124.13 | [ ] |
| Pay twice a month is doubled and 50 cents rounds up | not compared | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,500.50 | [ ] |
| An hourly wage is multiplied by the weekly hours first | not compared | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 16 x 25.5 = 408; x 4.3333 = 1,767.99 | [ ] |
| An hourly wage with no weekly hours asks for them | not compared | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Pay nobody has verified leaves the amount provisional | not compared | [7 CFR 273.2(f)(1)(i); 218-RICR-20-00-1 section 1.6.8(C)(4)(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |
| Self-employment counts after the costs of the business | not compared | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A business that loses money counts as nothing, not as a negative amount | not compared | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A year of self-employment is spread over twelve months | not compared | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 18,000 / 12 | [ ] |
| Self-employment with no costs recorded asks for them | not compared | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Income that comes once a quarter needs a monthly amount from the household | not compared | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A lump sum is a resource, not income, so nobody has to verify it here | not compared | [7 CFR 273.9(c)(8); 218-RICR-20-00-1 section 1.5.5(L)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| The earnings of a 17-year-old in high school who lives with a parent do not count | not compared | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| At 18 the same earnings count | not compared | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) | 150 x 4.3333 = 649.995 | [ ] |
| The earnings of a 17-year-old who is not in school count | not compared | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| A working 17-year-old who may be in school is asked about it | not compared | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| A child's benefits count even though the child is in school | not compared | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 4. Members: immigration status, students, disability and Social Security numbers

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `federal_minimum_wage` | 2009-07-24 | matches | 29 U.S.C. 206(a)(1)(C) | $7.25 | [ ] |
| `noncitizen.lpr_thresholds` | 2003-10-01 | matches | 8 U.S.C. 1612(a)(2)(B), (I), (J); RICR 1.4.2(D)(4) | 40, 18, 65 | [ ] |
| `noncitizen.lpr_without_conditions` | 2026-10-25 | matches | RICR 1.4.2(D)(2), (3) | See C8 | [ ] |
| `noncitizen.qualified_months` | 2003-04-01 | matches | 8 U.S.C. 1612(a)(2)(L) | 60 months | [ ] |
| `noncitizen.status_treatment` | 2025-07-04 | matches | P.L. 119-21 section 10108; RICR 1.4.2 |  | [ ] |
| `student.limits` | 2019-06-14 | matches | 273.5(b)(1), (5), (8) to (10) | Link corrected (subpart C) | [ ] |
| `disability_income_from_age` | 2026-10-25 | matches | 20 CFR 404.350(a)(5); 38 CFR 3.57(a)(1), 3.356(a) | 18. It decides only who is asked | [ ] |
| `ssn_good_cause_months` | 2026-10-25 | matches | RICR 1.4.12(C)(3); 273.6(d) | One month after the month of application | [ ] |
| `total_disability_rating` | 2026-10-25 | **fixed** | RICR 1.4.11(A)(6); 271.2; 38 CFR 4.22, 4.29 | The citation named only 38 CFR 4.15, which doesn't give the percentage. 4.22 and 4.29 do: "total (100 percent)" | [ ] |

| Golden case in [`immigration.yaml`](../../api/golden/snap/immigration.yaml) | Result | Source | Working or notes | OK |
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

| Golden case in [`student.yaml`](../../api/golden/snap/student.yaml) | Result | Source | Working or notes | OK |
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
| Receiving disability benefits shows that a student is unfit for work | not compared | [7 CFR 273.5(b)(2), 273.2(f)(1)(xi)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |

| Golden case in [`member.yaml`](../../api/golden/snap/member.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A citizen with a number, no disqualification and a full-time job can take part | not compared | [218-RICR-20-00-1 section 1.2.5(A)(2); 7 CFR 273.11(c)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Someone disqualified for an intentional violation cannot | not compared | [7 CFR 273.16(b), 273.11(c)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-F/section-273.16) |  | [ ] |
| Someone who refuses to give or apply for a Social Security number cannot | not compared | [7 CFR 273.6(c); 218-RICR-20-00-1 section 1.4.12](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) |  | [ ] |
| Someone who has applied for a number can take part while they wait | not compared | [7 CFR 273.6(b)(2); 218-RICR-20-00-1 section 1.4.12(C)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) |  | [ ] |
| Nobody is certified before the disqualification records are checked | not compared | [7 CFR 273.16(i)(4)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-F/section-273.16) |  | [ ] |
| A status that does not qualify settles it, so nothing else is asked | not compared | [218-RICR-20-00-1 section 1.2.5(A)(2); 7 CFR 273.11(c)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| With two reasons both are given and the disqualification decides how income counts | not compared | 7 CFR 273.11(c)(1) counts all of a disqualified person's income, whatever else is true of them |  | [ ] |
| A student who has also used up the time limit is barred by the time limit first | not compared | 7 CFR 273.11(d)(1) leaves out the income only of nonhousehold members not mentioned in 273.11(c) |  | [ ] |
| A student with no exemption and no other bar is not a household member | not compared | [7 CFR 273.1(b)(7)(i), 273.5(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| A fleeing felon cannot take part | not compared | [7 CFR 273.11(n), 273.1(b)(7)(ix)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| Someone with good cause for not having applied for a number can take part for one more month | not compared | [7 CFR 273.6(d); 218-RICR-20-00-1 section 1.4.12(C)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) |  | [ ] |
| Out of months, hours that have not been verified leave it open whether someone can | not compared | [7 CFR 273.2(f)(1)(xiv)(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |

| Golden case in [`disability.yaml`](../../api/golden/snap/disability.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Someone who receives SSI is disabled | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| A Social Security disability finding has to be verified | not compared | [7 CFR 273.2(f)(1)(viii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |
| A veteran rated 100 percent is disabled | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| A veteran rated 70 percent is asked about other benefits | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Saying one is disabled is not enough without a benefit the regulation lists | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Someone who has no such benefit is not disabled for SNAP | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| A railroad disability annuity makes a person disabled | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Someone with Social Security who has not said what it is for is asked | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Survivors' benefits do not make a person disabled | not compared | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 5. Work registration and the ABAWD time limit

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `abawd.clock_start` | 2023-09-01 | partly not retrievable | RI DHS notice, 7/29/2026 | The notice gives only the end, August 31, 2026. The start is worked out as 36 months earlier | [ ] |
| `abawd.clock_start` | 2026-09-01 | matches | RI DHS notice, 7/29/2026 | The 2026-09-01 start is stated | [ ] |
| `abawd.limits` | 2025-07-04 | conflict | 7 U.S.C. 2015(o)(2), (3); RICR 1.11.9 | Figures match RICR. Age and child wording differ from the statute (C5, C6) | [ ] |
| `work.registration` | 2025-01-17 | matches | 273.7(b)(1); RICR 1.11.1(A) | Link corrected (subpart C) | [ ] |

| Golden case in [`work_registration.yaml`](../../api/golden/snap/work_registration.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| An unemployed 30-year-old must register for work | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A 60-year-old is exempt | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A 17-year-old head of household not in school must register | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A 17-year-old who is not the head of household is exempt | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| Earning the minimum wage for 30 hours exempts a worker on fewer hours | matches | [7 CFR 273.7(b)(1)(vii): $7.25 x 30 = $217.50](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| A parent caring for a child under 6 is exempt | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |
| Unknown age leaves registration undecided | matches | [7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1(A)](https://www.ecfr.gov/current/title-7/section-273.7) |  | [ ] |

| Golden case in [`abawd.yaml`](../../api/golden/snap/abawd.yaml) | Result | Source | Working or notes | OK |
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
| Work without pay counts toward the 20 hours like paid work | not compared | [7 CFR 273.24(a)(2); RICR 1.11.9(D)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Receiving disability benefits shows that someone is unfit for work | not compared | [7 CFR 273.24(c)(2)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-G/section-273.24) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 6. Certification, reporting, hearings and expedited service

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `certification.periods` | 2026-10-25 | conflict | RICR 1.8(A), 1.13.1, 1.13.2, 1.24.2, 1.24.6 | Figures match. RICR sections disagree on who joins ESAP (C9) | [ ] |
| `expedited.days` | 2020-07-14 | matches | 273.2(i)(3)(i); RICR 1.3.9(B)(2) | 7 days. Link corrected (subpart A) | [ ] |
| `expedited.limits` | 2020-07-14 | matches | 273.2(i)(1); RICR 1.3.9(A) | $150 and $100. Link corrected (subpart A) | [ ] |
| `certification.deadlines` | 2026-10-25 | matches | RICR 1.7(A)(3)(c), 1.13.2(B)(2), (3); 273.14(c)(2) | Form in month 5, report by the 5th, new application by the 15th | [ ] |
| `expedited.liquid_resources` | 2026-10-25 | matches | 273.2(i)(1)(i); RICR 1.3.9(A)(1) | Stocks and bonds are liquid in 273.8(c)(1), but not in this list. The list also has lump sums, which the form doesn't ask about as a resource | [ ] |
| `hearing.days` | 2026-10-25 | matches | 273.15(c)(1), (g); RICR 1.23(D)(1), (3) | 90 and 60 | [ ] |
| `reporting.days` | 2026-10-25 | matches | RICR 1.13.1(A)(1), (A)(2)(a); 273.12(a)(2) | 10 and 10 | [ ] |
| `reporting.unearned_income_change` | 2026-10-25 | matches | RICR 1.13.1(A)(1)(d)(3) | $150. 273.12(a)(1)(i)(A) says $100, adjusted every year ((D)). The adjusted federal figure was not looked up | [ ] |

| Golden case in [`certification.yaml`](../../api/golden/snap/certification.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A working parent is a simplified reporter certified for 12 months | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An elderly couple on Social Security join ESAP for 36 months | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A grandmother raising a grandchild with no earnings still qualifies for ESAP | conflict | [218-RICR-20-00-1 section 1.24.2: all adult members elderly or disabled](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Follows RICR 1.24.2 (C9) | [ ] |
| Any earnings rule out ESAP | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A household with a farmworker reports changes and is certified for 24 months | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An adult of unknown age leaves ESAP undecided | matches | [218-RICR-20-00-1 sections 1.8(A), (B), 1.13.1(A)(2), 1.13.2, 1.24.2, 1.24.6](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |

| Golden case in [`expedited.yaml`](../../api/golden/snap/expedited.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| No income and $40 in cash gets benefits within seven days | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| Income of $149 with $101 in cash is not expedited on the first test | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| Income and cash below rent and the utility allowance | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| A destitute farmworker household with $100 is expedited | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |
| Unknown cash leaves the screening open | matches | [7 CFR 273.2(i)(1), (3)(i); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/section-273.2) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 7. Whole households

From the facts on record to the allotment and the certification period. They rest on the figures of
all the other batches, so do this one last.

| Golden case in [`eligibility.yaml`](../../api/golden/snap/eligibility.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Worked example A: a working single parent of two who rents and pays for heat | not compared | docs/research/03-snap.md section 3.6, example A (RICR 1.5.7, 1.15; FNS FY2027 tables) | 2,000 - 400 - 217 - 300 = 1,083; less $769; 808 - 95; 713 x 13/30 = 308.97; applied after the 15th | [ ] |
| Worked example B: an elderly woman alone whose energy assistance brings the utility allowance | not compared | docs/research/03-snap.md section 3.6, example B (RICR 1.5.7, 1.15, 1.24; FNS FY2027 tables) | nobody has to be asked about farm work; 1,400 - 217 - 183 = 1,000; shelter 1,774 - 500, uncapped; 306 x 29/30 = 295.8 | [ ] |
| A citizen mother and child keep benefits when the father's status does not qualify | not compared | [218-RICR-20-00-1 section 1.5.6(A)(1)(a); 7 CFR 273.11(c)(2), (3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | two of three shares of 1,800; 1,200 - 240 - 217 = 743; rent 600.50 - 371.50 = 229; 562 - 155 | [ ] |
| An ineligible student's wages do not count for the rest of the household | not compared | [7 CFR 273.1(b)(7)(i), 273.11(d)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | and nobody has to verify what Ben earns; 1,000 - 200 - 217; 306 - 175 | [ ] |
| Income over every limit is denied | not compared | [218-RICR-20-00-1 section 1.15(E), Tables I, II and IV](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | over 130% ($1,729) and over 185% ($2,461) | [ ] |
| Between the limits, a TANF-funded service would decide it, so that is asked | not compared | [218-RICR-20-00-1 sections 1.5.1(A)(7), 1.15(E)(1)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| With the service authorized the same household is eligible | not compared | [218-RICR-20-00-1 sections 1.5.1(A)(7), (E)(2), 1.15(E)(1)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | with no resource test, so nothing to verify; 306 - 137 | [ ] |
| The service does not help a household with someone disqualified for an intentional violation | not compared | [218-RICR-20-00-1 section 1.5.1(G)(1)(a); 7 CFR 273.2(j)(2)(vii)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | net 1,223 is within $1,330 | [ ] |
| Nor does it help a household with a fleeing felon | not compared | [7 CFR 273.2(j)(2)(vii)(D), 273.11(n)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |
| Savings over the limit are denied when no service was authorized | not compared | [218-RICR-20-00-1 section 1.5.5(B)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A household where nobody can take part is denied | not compared | [218-RICR-20-00-1 sections 1.2.5(A)(2)(a), 1.4.2](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A resident of a nursing home is denied without being asked anything else | not compared | [7 CFR 273.1(b)(7)(vi)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) |  | [ ] |
| What the application form asks is not enough, and the rest is listed | not compared | [7 CFR 273.2(f), (i)(1)(i), (i)(3)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | and it still gets benefits within seven days | [ ] |
| Wages nobody has verified hold the decision, with a provisional allotment | not compared | [7 CFR 273.2(f)(1)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,000 - 200 - 217 = 583; 306 - 175 | [ ] |
| Someone out of work who has used three months in the clock cannot take part | not compared | [7 U.S.C. 2015(o) as amended by P.L. 119-21 section 10102; 218-RICR-20-00-1 section 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Everyone on SSI meets the limits outright and is not asked for a Social Security number | not compared | [7 CFR 273.2(j)(2)(i), (v); 218-RICR-20-00-1 section 1.5.1(A)(2), (E)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 994 - 217; 306 - 234 | [ ] |
| A bill nobody has verified holds the decision, and the amounts with and without it are given | not compared | [7 CFR 273.2(f)(3)(ii); 218-RICR-20-00-1 section 1.5.7(C)(4)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,400 - 217 - 183 = 1,000; rent 900 - 500; 306 - 180; 1,400 - 217 = 1,183; rent 900 - 591.50 = 309; 306 - 263 | [ ] |
| Told so, the household is decided without the bill, which can still be verified | not compared | [7 CFR 273.2(f)(3)(ii); 218-RICR-20-00-1 section 1.5.7(C)(4)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A bill too small to be deducted does not hold the decision | not compared | [7 CFR 273.2(f)(1)(iv): costs are verified before a deduction is allowed](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | only costs over $35 count | [ ] |
| A household that would get nothing without the bill waits for it, whatever it was told | not compared | [7 CFR 273.2(f)(3)(ii), last sentence, and (h)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 2,000 - 217 = 1,783 is over the net limit of $1,330 | [ ] |
| A mother whose permanent residence is not verified holds the decision | not compared | [7 CFR 273.2(f)(1)(ii); 218-RICR-20-00-1 sections 1.4.2(D)(6), 1.5.6(A)(1)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,200 - 240 - 217 = 743; rent 900 - 371.50 = 529; 808 - 65; her children alone, as below | [ ] |
| Told so, her children are certified, with her income counted less her share | not compared | [7 CFR 273.2(f)(1)(ii); 218-RICR-20-00-1 sections 1.4.2(D)(6), 1.5.6(A)(1)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | two of three shares of 1,200; 800 - 160 - 217 = 423; rent 600 - 211.50 = 389; 562 - 11 | [ ] |
| A family that pays for electricity is asked whether it runs heat or air conditioning | not compared | [218-RICR-20-00-1 section 1.5.7(C)(2)(a), (f); 7 CFR 273.9(d)(6)(iii)(D)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| When it does, the standard allowance takes the place of the electric bill | not compared | [218-RICR-20-00-1 section 1.5.7(C)(2)(a), (f); 7 CFR 273.9(d)(6)(iii)(D)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,000 - 400 - 217 = 1,383; 900 + 874 - 691.50 is over the cap; 1,383 - 769; 808 - 185 | [ ] |
| When it does not, the bill itself counts | not compared | [218-RICR-20-00-1 section 1.5.7(C)(2)(a), (f); 7 CFR 273.9(d)(6)(iii)(D)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,020 - 691.50 = 329; 808 - 317 | [ ] |
| A bill the ineligible father pays counts less his share, the electric bill like the rent | not compared | [218-RICR-20-00-1 sections 1.5.6(A)(1)(a)(3)(AA), 1.5.7(A)(6)(e)(1)(DD)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,200 - 240 - 217 = 743; 700 - 371.50 = 329; 562 - 125 | [ ] |
| A father in college whom the family's RI Works grant covers can take part | not compared | [218-RICR-20-00-1 sections 1.4.13(A)(4), 1.5.1(A)(1); 7 CFR 273.5(b)(3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 721 - 217 = 504; rent 1,000 - 252 = 748 | [ ] |
| A grant paid to an ineligible mother with nothing of her own counts in full, and so does her rent | not compared | [218-RICR-20-00-1 section 1.5.6(A)(1)(a)(2)(BB), (3)(EE)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 554 - 217 = 337; rent 200 - 168.50 = 32; 562 - 92 | [ ] |
| A disqualified husband's age keeps the medical and uncapped shelter deductions for his wife | not compared | [7 CFR 273.11(c)(1)(i); 218-RICR-20-00-1 section 1.5.6(A)(1)(b)(1)(AA)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | within 130% for one ($1,729), which applies: she is 55; 1,700 - 217 - 365 = 1,118; 1,200 + 874 - 559 = 1,515 | [ ] |
| A mother on SSI does not make up for a son who refuses to give his number | not compared | [7 CFR 273.2(j)(2)(ix); 218-RICR-20-00-1 section 1.5.1(J)(1), which leave out others who cannot take part, but not him](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | he would have to receive assistance too | [ ] |
| Good cause for having no Social Security number yet lasts through the next month | not compared | [7 CFR 273.6(d); 218-RICR-20-00-1 section 1.4.12(C)(3), (5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) |  | [ ] |
| Out of months, a husband whose work program hours are not verified is left out until they are | not compared | [7 CFR 273.2(f)(1)(xiv)(A), 273.24(a)(1), 273.11(c)(2)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,000 - 200 - 217 = 583; 306 - 175; 562 - 175 | [ ] |
| He is not left out while nobody has said in which months he has used the time limit | not compared | [7 CFR 273.2(f)(1)(xiv)(A), 273.24(a)(1), 273.11(c)(2)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | with a month left he needs no hours | [ ] |
| Someone of 45 whose Social Security puts them over the gross limit is asked if it is for a disability | not compared | [7 CFR 271.2 (elderly or disabled member, (2)), 273.9(a); 218-RICR-20-00-1 section 1.4.11(A)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | the limit is $1,729, but not for a disabled member | [ ] |
| If it is, there is no gross limit, and they are eligible | not compared | [7 CFR 271.2 (elderly or disabled member, (2)), 273.9(a); 218-RICR-20-00-1 section 1.4.11(A)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,750 - 217 = 1,533; 1,400 - 766.50 = 634; 306 - 270 | [ ] |
| If it is not, they are over the limit | not compared | [7 CFR 271.2 (elderly or disabled member, (2)), 273.9(a); 218-RICR-20-00-1 section 1.4.11(A)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A veteran's rating that is not verified is not left out before anyone asks what their Social Security is for | not compared | [7 CFR 273.2(f)(1)(viii), 273.9(d)(6)(ii); 218-RICR-20-00-1 section 1.6.7(F)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,200 - 217 = 983; 1,400 - 491.50 = 909; 306 - 23 | [ ] |
| Once it is known not to be for a disability, the limit on shelter costs applies until the rating is verified | not compared | [7 CFR 273.2(f)(1)(viii), 273.9(d)(6)(ii); 218-RICR-20-00-1 section 1.6.7(F)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | at most 769 of 909: 983 - 769 = 214; 306 - 65 | [ ] |

Reviewed by: ____________  Date: __________
