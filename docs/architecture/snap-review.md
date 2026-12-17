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
| The 118 cases added since (#113) | December 13, 2026 (#141) |
| The 7 cases added with corrections D5 to D8 (#141), the 15 with D9 (#142), the 23 with D10 and the 3 with D11 (#145), the 10 with D12 (#160), the 5 for a status the household chose not to give (#126), the 1 with #192, the 2 with #186, the 5 for foster care and guardianship payments (#164), the 5 for readings that bring the household more (#152), the 2 for different information that makes no difference (#153), the 2 more with #204, the 2 for proof of each answer (#155), the 4 for a denial for what was not given (#159), the 3 for the month of application after the household's delay (#132), the 2 for someone who still gets SNAP in another household (#182), and the 17 for what a resource is used for, with 3 values (#183) | Only when they were written |

**Results**
- **matches:** the figure, date and expectation were seen in the source.
- **fixed:** something differed from the source and was corrected (D1 to D12, a citation, or facts of
  the case that contradicted each other).
- **conflict:** it matches the cited source, but another source, or another section, disagrees.
- **partly not retrievable:** part of it could not be seen in any source.
- **new:** a case added with a correction. Nothing has checked it a second time.

The expected figures were worked out from the sources by hand or with a separate script, not by
running the rules. The 118 cases were worked out a second time from the law alone, without seeing
the rules or what the cases expect. Every difference was then settled in the text of the law.

**Short forms:** `allotment.counts` is the file `api/params/snap/allotment/counts.yaml`. RICR is
218-RICR-20-00-1 in its version of October 25, 2026, and 273.10 is a section of 7 CFR.

## Corrections made

| | What was wrong | Source | Effect on households |
|---|---|---|---|
| D1 | The FY2027 minimum benefit was $24, worked out as 8% of the rounded $306 maximum | FNA FY2027 Minimum Allotments, table 1: $25; RICR 1.5.1(A)(7)(b)(2), 1.15(A)(6)(a). RICR 1.15.1(D)(4)(c) still says $24 | Households of one or two on the minimum got $1 a month too little |
| D2 | One- and two-person households eligible through a TANF-funded service had to pass the net income test | RICR 1.15(A)(6)(a): they "do not have to meet the net income standard in order to be eligible for the minimum monthly benefit" | They were denied instead of getting at least $25 a month |
| D3 | Income amounts were added with their cents and rounded once | RICR 1.15(C)(1): "each income information entry is rounded to a whole dollar amount" | Income could be off by a dollar or more when there are several amounts |
| D4 | The ABAWD extension allowed any three months | 7 CFR 273.24(e), RICR 1.11.9(G)(2): up to three *consecutive* months | Someone could get an extension month after the three-month run had ended |
| D5 | A household in the Elderly Simplified Application Project had to prove its heating and cooling bills | RICR 1.24.5(B)(1): "Shelter and utility costs will be verified only if they are questionable" | It waited for a decision, or was decided without the utility allowance |
| D6 | Its word was enough that someone had applied for a Social Security number, or had good cause not to | 273.6(b)(2)(ii): "proof of application from SSA will be required prior to certification"; 273.6(d) | That person could take part without the proof |
| D7 | A household over a limit with or without an unverified bill waited for the proof | 273.2(f)(3)(ii): it waits if it "would be ineligible unless the expense is allowed"; RICR 1.5.7(C)(4) | It waited up to 30 days for a denial that was certain |
| D8 | A fact that another source contradicts was passed over when it made no difference as reported | 273.2(f)(4)(iv): the household gets "a reasonable opportunity to resolve the discrepancy prior to a determination"; RICR 1.6.3(A)(1)(b) | It was decided without that chance, and could get less than it was entitled to |
| D9 | A match in the disqualification records, a warrant, a conviction or a work sanction counted before anyone had verified it | 273.2(f)(11)(ii): no "adverse action to terminate, deny, suspend, or reduce benefits" over a match "unless the match information has been independently verified"; 273.2(o)(3), (4); 273.11(n) | Someone could be left out, or their household denied, over a record that turns out to be wrong |
| D10 | Some facts were taken as reported although another source contradicted them: an immigration status that doesn't qualify, school, where and with whom someone lives, family ties, birth dates, whom the RI Works grant covers, a TANF-funded service, who owns something, and the months used under the time limit | 273.2(f)(4)(iv) and RICR 1.6.3(A)(1)(b), as for D8 | Someone could be left out, or their household denied or approved, over something that turns out to be wrong |
| D11 | Some households were denied although an answer or a proof could have made them eligible: someone from 60 to 64 whose disability benefit lifts the time limit, a boarder about whom nobody knew where they live, a couple whose eligibility through assistance turned on a status still to be verified, and people whom nobody had asked whether an RI Works grant covers them, although someone on the application has one or another source knows of one | 7 CFR 273.24(c)(2)(i); 273.1(b)(3), (b)(7)(vi); 273.2(f)(1)(ii), (j)(2)(ix). A random search over made-up households found them (#145) | They were turned down at once |
| D12 | Nobody asked a household whether it wants to include a foster child or a boarder, and that counted as a "no". And a foster child for whom nobody pays board counted as a member, although the household had not asked for that | 273.1(b)(3)(ii), (4): they may take part "only at the request of the household". (b)(4) makes a foster child a boarder with no condition about payment; RICR 1.2.6(A)(1)(a), (b) | It could be denied without learning that it had a choice, or have a foster child's income counted against its wishes |

Citation fixes: eCFR links for 273.2, 273.5 and 273.7 named the wrong subpart; five paragraph
references in `income_treatment.yaml`; and the sources of the age 65 and child under 14 cases.

Facts of a case: a student barred by the time limit, from which RICR exempts students; and someone
who had two ages.

## Questions for a person to decide

Where the sources disagree, the rules follow the reading that brings the household more (#152). Nothing else was changed for these. C11 to C19 are also in #143.

| | Question | What the sources say | What the rules do now |
|---|---|---|---|
| C1 | Is the homeless amount ($205.66) a deduction or an estimate of shelter cost? | 7 U.S.C. 2014(e)(6)(D), 7 CFR 273.9(d)(6)(i) and 273.10(e)(1)(i)(G) subtract it from income. RICR 1.5.7(A)(6)(e)(1)(AA) calls it a "standard shelter expense estimate" | Follow the statute (#152): subtract the homeless shelter deduction from income, unless the excess shelter deduction is larger. In the golden case net income is $177; under RICR it would be $369 |
| C2 | Is the shelter total rounded before it is compared with half of income? (#103) | RICR 1.15(C)(1) settles income rounding: procedure (A) of 7 CFR 273.10(e)(1)(ii), in its words. RICR 1.15(C)(2)(a) says shelter and medical costs "are not rounded until totaled". Read as settled: 273.10(e)(1)(ii) offers only rounding each cost, or including "the cents associated with each individual shelter cost in the computation of the shelter deduction" and rounding "the final shelter deduction amount" (likewise medical). Not rounding each cost is the second election, so the total keeps its cents until the deduction is rounded | Keep the cents until the deduction is rounded |
| C3 | Is there a 200% gross limit for households with an elderly or disabled member? (#55) | RICR 1.15(E)(1)(d), (e) and Table V: yes, for these households by name. RICR 1.15(A)(6) and FNA's November 2026 categorical eligibility chart: 185% only. Read as settled for 200%: (E)(1)(d), (e) are the specific provisions, (A)(6) the general one, and 7 CFR 273.2(j)(2)(i)(C), (ii)(B) let a TANF-funded service confer categorical eligibility with a limit up to 200% of poverty. The chart summarizes and may simplify. Left to confirm: that the DHS TANF Information Publication, which confers it, says 200% for these households | Use 200% |
| C4 | Are $874 (utilities) and $28 (telephone) approved for FY2027? (#56) | RICR 1.5.7. FNA's public page lists only FY2026 ($844 and $27). The FY2027 table is linked under "Could not be retrieved" below | Use RICR's figures |
| C5 | Does the ABAWD exception start at 65 or after 65? (#109) | 7 U.S.C. 2015(o)(3)(A): "over 65". RICR 1.11.9 and a USDA paper of October 22, 2025: through 64 | 65 is excepted |
| C6 | Does any child under 14 in the household except an adult? (#109) | The statute requires "responsibility for a dependent child". RICR 1.11.9(F)(1)(c), (e) excepts every member of the household | Follow RICR |
| C7 | Are people aged 60 to 64 subject to the time limit? (#109) | The statute's exception covers 2015(d)(2), not the age limit in (d)(1). The USDA paper and California's ACL 25-93 agree. RICR refers to 1.11.1 as a whole | Subject |
| C8 | Which permanent residents skip the five-year wait? (#105) | RICR 1.4.2(D)(2). A federal court order (D. Or., 6:25-cv-02186, September 17, 2026) supports it for former refugees, asylees, people with deportation withheld and certain Afghan and Ukrainian parolees. USDA's revised memo could not be opened | Follow RICR |
| C9 | Can a household with a child be in ESAP? | RICR 1.24.2: "all adult members". RICR 1.8(A)(1): "entirely"; 1.13.1(A)(1)(a)(1): "all members" | Adults only |
| C10 | Does the net test apply to service-eligible households of three or more? | RICR 1.15(E)(1) compares net income with Table II. RICR 1.5.1(A)(7)(b) pays whatever the normal calculation gives. 273.9(a), 273.2(j)(2)(xi)(B) and FNS Handbook 310 section 1061.3 say that no categorically eligible household has to meet the net limit | No net test for any size (#152). RICR 1.5.1(A)(7)(b)(1) still denies a household of three or more whose benefit comes to nothing |
| C11 | Does a bill count in full when the ineligible member who pays it has no income? | RICR 1.5.6(A)(1)(a)(3)(EE): yes. 273.11(c)(2)(iii) divides every bill such a member pays, with no exception | Count it in full |
| C12 | Does the cash of a member on SSI or RI Works count toward the $100 limit for expedited service? | 273.2(i)(1)(i) and RICR 1.3.9(A)(1) count cash and accounts and leave nobody's out. RICR 1.5.5(D)(1)(a)(1) calls what such a member owns "exempt for SNAP purposes", and 1.3.9(A)(1), (D)(4) send expedited service to 1.5.5 | Leave it out (#152), so benefits can come within seven days |
| C13 | How much of a joint account counts when the member owns a part but can draw on all of it? | RICR 1.5.5(J)(5)(d): the part they own or can get at. 273.8(d) goes by access alone: all of it | The part they own |
| C14 | Is a disability finding by Social Security enough without the benefit? | 271.2, 273.2(f)(1)(viii)(A)(1) and RICR 1.6.7(F)(1)(c)(1) go by receiving it. RICR 1.4.11(A)(2) adds "or is certified to receive" | Yes, once verified |
| C15 | Do the earnings of a child count who is in school less than half time? | RICR 1.5.3(A)(14)(a) leaves out the earnings only of students "at least half-time". 273.9(c)(7) doesn't ask for half time, and covers GED classes | Leave them out (#152), at any hours. GED classes are recorded as elementary or high school |
| C16 | Is a college student who meets no student exemption still exempt from the work rules? | RICR 1.11.1(A)(9)(a): yes, like anyone in school at least half time. 273.7(b)(1)(viii): in higher education only if they meet 273.5 | Exempt. They can't take part either way, but as a student their income doesn't count for the others |
| C17 | Does a member who refuses to give a Social Security number keep the others from being eligible through SSI or RI Works? | FNS Handbook 310 (Change 1, October 27, 2025) section 846 lists "Individuals disqualified for failure to provide or apply for an SSN" among those "prohibited from being included as CE household members", so the others can be categorically eligible without them, like 273.2(j)(4)(iv)(C) for general assistance. 273.2(j)(2)(ix) and RICR 1.5.1(J)(1) list whom to leave out, and don't name them | No (#143), the reading that brings the household more. In the golden case a mother on SSI gets $72 a month instead of a denial |
| C18 | Does energy assistance bring the utility allowance if it came at an earlier address? | 273.9(d)(6)(iii)(D)(3)(vi): yes, "regardless of changes in residence or address". RICR 1.5.7(C)(1)(a): "at its current address" | At any address (#152), still only for a household with an elderly or disabled member. Version 2 of the `energy_assistance` fact asks it that way |
| C19 | Does every household within 185% of poverty (200% with an elderly or disabled member) have a TANF-funded service? | Probably. The service is DHS's information publication, and DHS compares only the income to see who may have it (RICR 1.5.1(A)(7), (H)(1)(a)). [USDA's chart](https://www.fna.usda.gov/sites/default/files/resource-files/snap-BBCEstatesChart-Nov2026.pdf) of November 2026 says "All households are eligible (publication)", and the [Congressional Research Service](https://www.congress.gov/crs_external_products/R/PDF/R42054/R42054.48.pdf) said so in 2018. Neither says how DHS gives it to them | Ask the worker. After a "no", the limits of 130%, of net income and of resources apply, and the household can be denied |
| C20 | When the five years in a qualified status end mid-month, does the person take part that month? (#105) | 8 U.S.C. 1612(a)(2)(L): "for a period of 5 years or more beginning on the date of the alien's entry". 7 CFR 273.4 and RICR 1.4.2 say nothing on the month; USDA's noncitizen guidance could not be opened | From the month after the anniversary. Counting the anniversary month would bring one more month |

## Could not be retrieved

- **USDA guidance portal (`www.usda.gov`), 403 to automated requests:** the FY2027 utility
  allowance memo, the FY2027 cost-of-living memo, the revised ABAWD exceptions memo, ABAWD
  time-limit Q&A #1, the revised noncitizen memo (November 19, 2026) and noncitizen Q&A #1. A
  person should open these in a browser; they bear on C4 to C8. For C4 the FY2027 table is
  <https://www.usda.gov/sites/default/files/guidance-documents/fna.snap-sua2027.pdf> (still 403 to
  automated requests on 2026-12-17, #56): Rhode Island's heating and cooling allowance should
  read $874 and its telephone allowance $28.
- **eCFR web pages** send automated clients to an access form. The CFR text was read through
  eCFR's public API instead (as of 2026-12-10), so the links themselves were not opened.

## Rules not covered yet

The full list is in [snap-determination.md](snap-determination.md#not-covered-yet). The first
comparison found four gaps. #113 closed three: the earnings of students under 18, an ineligible
member's share of shelter and dependent care costs, and categorical eligibility with a disqualified
member. The fourth is open: whether simplified reporters under the time limit have to report working
less than 20 hours (273.12(a)(5)(iii)(G)(2); #133).

The second one (#141) found five more. Since #142 a disqualification has to be verified before it
counts (D9), and since #145 a fact that another source contradicts has to be settled first (D10). The
other three are open:
- three disability benefits count only if more is shown than the benefit itself;
- the shelter estimate doesn't apply to a homeless household with free shelter all month;
- with one RI Works grant for the whole household, the certification ends with the RI Works
  redetermination.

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
| Applying on November 18 and late with proof on day 30, nothing for November and nothing issued with December | new | [7 CFR 273.2(h)(2)(ii); 218-RICR-20-00-1 section 1.3.8(C)(1)(b), (d)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | The household's delay: from the next month, in full. The federal rule, not RICR's "from the date the household provides" (#132) | [ ] |
| Proof still missing on day 30 costs a later month nothing | new | [7 CFR 273.2(h)(2)(ii); 218-RICR-20-00-1 section 1.3.8(C)(1)(b), (d)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Only the month of application is lost (#132) | [ ] |
| Applying on the 31st counts as the 30th | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 713 / 30 = 23.77, 23 | [ ] |
| Example B: elderly woman alone gets the maximum | matches | [Worked by hand from 218-RICR-20-00-1 sections 1.5.7, 1.15(D), 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,400 - 217 - 183 = 1,000; 1,774 - 500 = 1,274; net 0; 306 | [ ] |
| A one-person household gets at least the $25 minimum benefit | **fixed** | [USDA FNA, SNAP FY2027 Minimum Allotments, Table 1 ($25); 7 U.S.C. 2017(a)](https://www.fna.usda.gov/sites/default/files/resource-files/snap-fy27MinimumAllotments.pdf) | Expected $24 before. Net 1,023; 306.9 up to 307. See D1 | [ ] |
| A woman alone, categorically eligible but over the net limit, gets the $25 minimum | new | [218-RICR-20-00-1 sections 1.5.1(A)(7)(b)(2), 1.15(A)(6)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,400 - 217 = 2,183; 654.9 up to 655; minimum $25. See D2 | [ ] |
| A household of three, all on assistance, entitled to nothing is denied | matches | [7 CFR 273.10(e)(2)(iii)(A); 218-RICR-20-00-1 section 1.15.1(D)(4)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Applying on the 28th gets three days of the maximum | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An initial month under $10 issues nothing, though the monthly allotment is $71 | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A household that fails the income tests gets no allotment | matches | [218-RICR-20-00-1 section 1.15.1(C), (D) (version effective 10/25/2026)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A family of three eligible through a service gets benefits with net income over the limit | new | [7 CFR 273.9(a); 218-RICR-20-00-1 section 1.5.1(A)(7)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Contribution 727, allotment 81. See C10 (#152) | [ ] |

Reviewed by: ____________  Date: __________

### Batch 2. Income limits, deductions and resources

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `deduction.amounts` | 2026-10-01 | conflict | RICR 1.5.7(A)(6), (B), (C); FNA tables 3 and 4 | All seven figures match RICR; $769 and $205.66 also match FNA. $874 and $28 were seen only in RICR (C4). How $205.66 is used is in conflict (C1) | [ ] |
| `deduction.shares` | 2025-01-17 | matches | 273.9(d)(2), (d)(6)(ii) | 20% and 50% | [ ] |
| `deduction.standard` | 2026-10-01 | matches | RICR 1.5.7 table; FNA table 2 | 217, 217, 217, 229, 268, 308 | [ ] |
| `income_limit.bbce_185` | 2026-10-01 | matches | RICR 1.15(E) Table IV | All 16 sizes and the increment | [ ] |
| `income_limit.bbce_200` | 2026-10-01 | conflict | RICR 1.15(E) Table V; 7 CFR 273.2(j)(2)(i)(C), (ii)(B) | Figures match RICR. The tier is read as RICR's specific rule for these households, within the federal 200% ceiling; confirm with the TANF publication (C3) | [ ] |
| `income_limit.gross_130` | 2025-10-01 | matches | FNS table 2; FY2027 also RICR Table I |  | [ ] |
| `income_limit.gross_130` | 2026-10-01 | matches | FNS table 2; FY2027 also RICR Table I |  | [ ] |
| `income_limit.net_100` | 2025-10-01 | matches | FNS table 1; FY2027 also RICR Table II |  | [ ] |
| `income_limit.net_100` | 2026-10-01 | matches | FNS table 1; FY2027 also RICR Table II |  | [ ] |
| `resource_limit` | 2026-10-01 | matches | RICR 1.5.5(B)(1); FNA asset limits | $4,750 and $3,000 | [ ] |
| `excluded_resources` | 2026-10-25 | matches | RICR 1.5.5(D)(1)(c)(1), (d)(1)(AA); 273.8(e)(2) | One vehicle per adult, at most two; one burial lot per member. The exclusion doesn't say from what age someone is an adult. 18 is read from RICR 1.5.5(M)(4) | [ ] |
| `expense_averaging_months` | 2026-10-25 | matches | RICR 1.5.7(A)(3), (A)(5)(b); 273.10(d)(3) | The months between two bills | [ ] |
| `expense_treatment` | 2026-10-25 | matches | RICR 1.5.7(A)(6), (C); 273.9(d); P.L. 119-21 section 10104 | The statute excludes internet costs (7 U.S.C. 2014(e)(6)(E)). 273.9(d)(6)(iii) still lets a limited allowance include them | [ ] |
| `resource_treatment` | 2026-10-25 | matches | RICR 1.5.5(D), (F), (G)(36), (37), (J)(1); 273.8(c), (e) | Burial funds are asked about: 273.8(e)(2) excludes one funeral agreement per member, and RICR doesn't mention them | [ ] |
| `resource_use` | 2026-10-25 | new | RICR 1.5.5(D)(1)(b)(4), (c)(1), (d)(1)-(7), (E), (F), (G)(36), (H)(5), (J), (M)(4), (N); 273.8(e)(2), (e)(3)(i), (e)(8), (f)(2) | How each use counts (#183). Read from the text, nothing else to compare with. A vehicle used as the home is left out licensed or not: RICR (D)(1)(d)(1)(BB)(v) extends it to unlicensed ones on reservations, 273.8(e)(3)(i)(D) names licensed ones | [ ] |
| `vehicle_equity_exempt` | 2026-10-25 | new | RICR 1.5.5(M)(4)(a)(2) and its table; 273.8(f)(2)(ii) | One licensed vehicle per adult "regardless of the use". Read as one more besides the vehicles left out per adult (RICR (D)(1)(d)(1)(AA)), which brings the household more. Federal rules have no per-adult exclusion, only this one, so they don't settle it. See "Interpretations to confirm" in snap-determination.md | [ ] |
| `funeral_agreements` | 2026-10-25 | new | 273.8(e)(2) | "The value of one funeral agreement per household member", with no dollar limit. RICR doesn't mention them | [ ] |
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
| A homeless household with shelter costs subtracts the homeless shelter deduction from its income | **fixed** | [218-RICR-20-00-1 section 1.5.7(A)(6)(e)(1)(AA): $205.66](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Statute: 600 - 217 - 205.66 = net 177. RICR: 205.66 - 191.50 = 14.16, net 369. See C1, C2 (#152) | [ ] |
| A homeless household whose actual shelter costs bring more takes the excess shelter deduction instead | new | [7 U.S.C. 2014(e)(6)(D); 7 CFR 273.9(d)(6)(i)](https://www.govinfo.gov/content/pkg/CFR-2025-title7-vol4/xml/CFR-2025-title7-vol4-sec273-9.xml) | 600 - 217 = 383; 500 - 191.50 = 308.50, so 309 instead of 205.66; net 74. See C1 (#152) | [ ] |
| Three people eligible through a service need not meet the net test either | new | [7 CFR 273.9(a); 273.2(j)(2)(xi)](https://www.govinfo.gov/content/pkg/CFR-2025-title7-vol4/xml/CFR-2025-title7-vol4-sec273-9.xml) | Net 2,423 is over the net limit for three. See C10 (#152) | [ ] |

| Golden case in [`expenses.yaml`](../../api/golden/snap/expenses.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Rent, child care and a heating bill add up by kind | matches | [218-RICR-20-00-1 section 1.5.7(A)(6), (C); 7 CFR 273.9(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Rent an ineligible parent pays from their own income counts less their share | matches | [7 CFR 273.11(c)(2)(iii); 218-RICR-20-00-1 section 1.5.6(A)(1)(a)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | two of three shares | [ ] |
| The same rent counts in full when the ineligible parent has no income | conflict | [7 CFR 273.11(c)(2)(iii); 218-RICR-20-00-1 section 1.5.6(A)(1)(a)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | RICR counts it in full when that member has no income. 273.11(c)(2)(iii) has no such exception and would give 1,000. See C11 | [ ] |
| A household with a disabled member and no heating bill is asked about energy assistance | matches | [P.L. 119-21 section 10103; 218-RICR-20-00-1 section 1.5.7(C)(2)(c)](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Verified energy assistance brings the allowance to a household with an elderly member | matches | [P.L. 119-21 section 10103; 218-RICR-20-00-1 section 1.5.7(C)(2)(c)](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) | if it came at an earlier address, see C18 | [ ] |
| A household without an elderly or disabled member is not asked about energy assistance | matches | [P.L. 119-21 section 10103; 218-RICR-20-00-1 section 1.5.7(C)(2)(c)](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) | 273.9(d)(6)(iii)(D)(3) still says otherwise; the statute prevails | [ ] |
| A bill someone outside the household pays is not the household's expense | matches | [7 CFR 273.11(d)(1); 218-RICR-20-00-1 section 1.5.6(C)(4)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| A homeless household that pays only for water has shelter costs | matches | [218-RICR-20-00-1 section 1.5.7(A)(6)(e)(1)(AA), (DD); 7 CFR 273.9(d)(6)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Shelter costs raise the question whether the household is homeless | **fixed** | [218-RICR-20-00-1 section 1.5.7(A)(6)(e)(1)(AA), (DD); 7 CFR 273.9(d)(6)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |

| Golden case in [`monthly_expense.yaml`](../../api/golden/snap/monthly_expense.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Monthly rent is taken as the household reports it | matches | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Weekly rent is converted like weekly income, and the cents are kept | matches | [7 CFR 273.10(d)(5), (e)(1)(ii); 218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 225 x 4.3333 = 974.9925 | [ ] |
| A heating bill has to be verified because it brings the utility allowance | matches | [7 CFR 273.2(f)(1)(iii), (iv), (xii); 218-RICR-20-00-1 section 1.5.7(C)(2)(j)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |
| In the Elderly Simplified Application Project its word is enough for the heating bill | new | [218-RICR-20-00-1 sections 1.24.2(A), 1.24.5(B)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | See D5 | [ ] |
| The household's word is enough for dependent care | matches | [218-RICR-20-00-1 section 1.6.3(A)(4)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Verified medical costs of an elderly or disabled member count | matches | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Anyone else's medical costs do not count, so nobody has to verify them | matches | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A medical bill that could be either person's asks whose it is | matches | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A yearly tax bill is averaged when the household chooses that | matches | [7 CFR 273.10(d)(3); 218-RICR-20-00-1 section 1.5.7(A)(3), (A)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10) |  | [ ] |
| Until the household has chosen, a yearly bill stays open | matches | [7 CFR 273.10(d)(3); 218-RICR-20-00-1 section 1.5.7(A)(3), (A)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10) |  | [ ] |
| A household that does not average says what is billed this month | matches | [7 CFR 273.10(d)(3); 218-RICR-20-00-1 section 1.5.7(A)(3), (A)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10) |  | [ ] |
| Dependent care an ineligible member pays counts less the ineligible members' shares | matches | [Wisconsin FoodShare Handbook 4.7.5, applying 7 CFR 273.11(c)(2)(iii)](https://www.emhandbooks.wisconsin.gov/fsh/policy_files/4/47/4.7.5.htm) | 275 x 3/5 | [ ] |
| Alimony paid is not an expense SNAP deducts | matches | [218-RICR-20-00-1 section 1.5.7; 7 CFR 273.9(d), 273.10(d)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Another utility has to be described, because internet service is never deducted | matches | [7 U.S.C. 2014(e)(6)(E) as added by P.L. 119-21 section 10104](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) | 273.9(d)(6)(ii)(C) still lists internet fees; the statute prevails | [ ] |

| Golden case in [`resources.yaml`](../../api/golden/snap/resources.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Cash and bank accounts count, and are the liquid resources | matches | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| The home, retirement savings, life insurance and one burial lot do not count | matches | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Stocks count but are not liquid for expedited service | matches | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| What is owed on something comes off its value | matches | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Two adults keep their two most valuable vehicles out of the count | matches | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | even if the third counted in full it is $2,500. Counted at the most it can be: if it is licensed, it counts for nothing over $4,650 (RICR 1.5.5(M)(4)(a)(2), #183) | [ ] |
| One adult's second vehicle is asked about when it could matter | matches | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Nothing a member who receives SSI or RI Works owns counts, not even as cash for expedited service | **fixed** | [218-RICR-20-00-1 sections 1.5.5(D)(1)(a)(1), 1.3.9(A)(1), (D)(4)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Ana's 60 only; counting Ruth's it would be 1,960. 273.2(i)(1)(i) leaves nobody's out. See C12 (#152) | [ ] |
| A shown half share of a joint account counts as half | conflict | [7 CFR 273.8(d); 218-RICR-20-00-1 section 1.5.5(J)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) | 273.8(d) goes by access, and would count 5,000 if the member can draw on all of it. See C13 | [ ] |
| A half share nobody has shown keeps the count open when it decides the limit | matches | [7 CFR 273.8(d); 218-RICR-20-00-1 section 1.5.5(J)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) |  | [ ] |
| An account the member has shown they cannot get at does not count | matches | [7 CFR 273.8(d); 218-RICR-20-00-1 section 1.5.5(J)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) |  | [ ] |
| Everything an ineligible member owns counts | matches | [7 CFR 273.11(c)(2)(i); 218-RICR-20-00-1 section 1.5.6(A)(1)(a)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| An ineligible student is not a member, so what they own does not count | matches | [7 CFR 273.11(d)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) |  | [ ] |
| Land worth less than the higher limit needs no questions in an elderly member's household | matches | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| The same land is asked about where the lower limit applies | matches | [7 CFR 273.8(c), (e); 218-RICR-20-00-1 section 1.5.5(D), (G), (J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A second car that would bring $1,500 or less does not count | matches | [218-RICR-20-00-1 section 1.5.5(H)(6), (M)(1), (M)(5); 7 CFR 273.8(e)(3)(i)(G), (f)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A second car counts for its value over $4,650 when that is more than what it would bring | matches | [218-RICR-20-00-1 section 1.5.5(H)(6), (M)(1), (M)(5); 7 CFR 273.8(e)(3)(i)(G), (f)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 7,000 - 4,650, not the 2,000 it is worth after the loan | [ ] |
| Below the limit nobody has to settle whose savings they are | new | [7 CFR 273.8(b); 218-RICR-20-00-1 section 1.5.5(B)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,500 is within $3,000, whosever they are. See D10 | [ ] |
| Land that brings in what it is worth does not count | new | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(6)(AA), (E)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Land for sale at a fair price does not count | new | [218-RICR-20-00-1 section 1.5.5(F)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A vacation home that brings in nothing counts | new | [218-RICR-20-00-1 section 1.5.5(N)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 40,000 - 30,000 owed | [ ] |
| Land that would bring $1,500 or less does not count, and nobody is asked what it is for | new | [218-RICR-20-00-1 section 1.5.5(H)(6)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 9,000 - 7,600 = 1,400. (H)(6) leaves out any resource but stocks, bonds and the like; the rules apply it to land and vehicles | [ ] |
| The unlicensed one counts in full when the first car is the adult's | new | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1), (M)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Ana's place goes to the first car. The second is unlicensed, so neither the work exclusion nor the equity exemption applies: 9,000 | [ ] |
| A licensed second vehicle that mostly earns money does not count | new | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1)(BB)(i)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| The same vehicle unlicensed counts in full | new | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(1), (M)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Nobody has said what the first car is used for. If it earns money too, Ana's place goes to this one | [ ] |
| A third adult's licensed car counts only for its value over $4,650 | new | [218-RICR-20-00-1 section 1.5.5(M)(4)(a)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 7,000 - 4,650. With the equity test it would be 7,000 | [ ] |
| A car a 16-year-old drives to work counts only for its value over $4,650, licensed or not | new | [218-RICR-20-00-1 section 1.5.5(M)(4)(a)(3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 7,000 - 4,650 | [ ] |
| One vehicle for each disabled member it carries is left out, and no more | new | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(3)(BB), (M)(4)(a)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | The 20,000 car is Ana's place, the 9,000 one carries Leo. The 8,000 one is Ana's one more licensed car: 8,000 - 4,650 | [ ] |
| Whether a second car is licensed is asked when it decides the limit | new | [218-RICR-20-00-1 section 1.5.5(M)(4)(a)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,350 if licensed, 7,000 if not; the limit is 3,000 | [ ] |
| An irrevocable trust that nobody in the household controls does not count | new | [218-RICR-20-00-1 section 1.5.5(F)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Any other trust counts | new | [218-RICR-20-00-1 section 1.5.5(J)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An annuity in a retirement plan and an irrevocable burial fund do not count | new | [218-RICR-20-00-1 section 1.5.5(G)(36), (F)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | An irrevocable burial fund has no cash value the household can get at | [ ] |
| A burial fund that can be cashed in counts | new | [218-RICR-20-00-1 section 1.5.5(J)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Tools for work and a deposit the household can't get back do not count | new | [218-RICR-20-00-1 section 1.5.5(D)(1)(d)(6)(CC), (F)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| One funeral agreement for each member does not count, whatever it is worth | new | [7 CFR 273.8(e)(2)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.8) | The second one counts: 3,000 | [ ] |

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
| A foster child is a boarder even if nobody pays for the board | new | [7 CFR 273.1(b)(4); 218-RICR-20-00-1 section 1.2.6(A)(1)(b)](https://www.ecfr.gov/current/title-7/section-273.1) | See D12 | [ ] |
| Nobody asks whether the board of a foster child is paid for, even with a relative | new | [7 CFR 273.1(b)(1)(iii), (4); 218-RICR-20-00-1 sections 1.2.2, 1.2.6(A)(1)(b)](https://www.ecfr.gov/current/title-7/section-273.1) | (b)(4) names "the home of relatives". See D12 | [ ] |
| A foster child joins the household at its request | matches | [7 CFR 273.1(b)(4)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A live-in attendant who eats with the family is still separate | matches | [7 CFR 273.1(b)(6)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| An elderly man unable to cook is separate when the others' income is under 165% | matches | [7 CFR 273.1(b)(2); FNS FY2027 Income Eligibility Standards Table 3 ($2,976 for two)](https://fns-prod.azureedge.us/sites/default/files/resource-files/snap-fy27-incomeEligibilityStandards.pdf) |  | [ ] |
| Separate status is refused when the others' income is over 165% | matches | [7 CFR 273.1(b)(2)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A nursing home resident cannot take part | matches | [7 CFR 273.1(b)(7)(vi)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A homeless shelter resident is a separate household | matches | [7 CFR 273.1(b)(7)(vi)(E)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| Ineligible members stay for budgeting but not in the size | matches | [7 CFR 273.11(c)(1)-(3), (d); 218-RICR-20-00-1 section 1.5.2](https://www.ecfr.gov/current/title-7/section-273.11) |  | [ ] |
| A household nobody can take part in | matches | [7 CFR 273.1(b)(7)(iii)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |
| A spouse in a nursing home is not in the household | matches | [7 CFR 273.1(b)(7)(vi); 218-RICR-20-00-1 section 1.2.8(A)](https://www.ecfr.gov/current/title-7/section-273.1) |  | [ ] |

| Golden case in [`monthly_income.yaml`](../../api/golden/snap/monthly_income.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Weekly pay counts 4.3333 times | matches | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 500 x 4.3333 = 2,166.65 | [ ] |
| Biweekly pay counts 2.1666 times | matches | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 980.40 x 2.1666 = 2,124.13. RICR says only for weekly pay when to round. Rounding before converting would give 2,123 | [ ] |
| Pay twice a month is doubled and 50 cents rounds up | matches | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,500.50. Rounding each payment first would give 1,500 | [ ] |
| An hourly wage is multiplied by the weekly hours first | matches | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 16 x 25.5 = 408; x 4.3333 = 1,767.99 | [ ] |
| An hourly wage with no weekly hours asks for them | matches | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Pay nobody has verified leaves the amount provisional | matches | [7 CFR 273.2(f)(1)(i); 218-RICR-20-00-1 section 1.6.8(C)(4)(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) |  | [ ] |
| Self-employment counts after the costs of the business | matches | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A business that loses money counts as nothing, not as a negative amount | matches | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | a farm's loss would come off other income (RICR 1.5.4(E)(1)(b)), which isn't covered yet | [ ] |
| A year of self-employment is spread over twelve months | matches | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 18,000 / 12 | [ ] |
| Self-employment with no costs recorded asks for them | matches | [218-RICR-20-00-1 sections 1.5.4(C), (D)(1), 1.6.8(C)(5)(c); 7 CFR 273.11(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Income that comes once a quarter needs a monthly amount from the household | matches | [218-RICR-20-00-1 sections 1.6.8(C)(5), 1.15(C)(1); 7 CFR 273.10(c)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A lump sum is a resource, not income, so nobody has to verify it here | matches | [7 CFR 273.9(c)(8); 218-RICR-20-00-1 section 1.5.5(L)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| The earnings of a 17-year-old in high school who lives with a parent do not count | matches | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| At 18 the same earnings count | matches | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) | 150 x 4.3333 = 649.995; in the month of the birthday itself they still don't (273.10(e)(2)(i)(E)), which isn't covered yet | [ ] |
| The earnings of a 17-year-old who is not in school count | conflict | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) | Not in school at all. 273.9(c)(7) leaves out the earnings of someone who attends any hours (#152). See C15 | [ ] |
| A working 17-year-old who may be in school is asked about it | conflict | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) | The question is now whether they attend at all, as 273.9(c)(7) has it (#152). See C15 | [ ] |
| A child's benefits count even though the child is in school | matches | [7 CFR 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.9) |  | [ ] |
| When another source says that a working 17-year-old is in school, that is settled first | new | [7 CFR 273.2(f)(4)(iv), 273.9(c)(7); 218-RICR-20-00-1 section 1.5.3(A)(14)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | In school at least half time, the 500 would not count. See D10 | [ ] |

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
| A household may choose not to give a member's status, and then nobody asks for it | new | [7 CFR 273.4(b)(2); 218-RICR-20-00-1 section 1.4.2(D)(5)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 273.4(b)(2) and RICR 1.4.2(D)(5)(a), (b) read in the 2025 CFR and the RICR text on December 15, 2026 | [ ] |
| A verified status decides, even if the household chose not to give it | new | [7 CFR 273.4(b)(2); 218-RICR-20-00-1 section 1.4.2(D)(5)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 273.4(b)(2) is about not giving or documenting a status: once it is verified, there is nothing left to decline (#192) | [ ] |
| A household that will not document a status that is not verified yet has chosen not to give it | new | [7 CFR 273.4(b)(2); 218-RICR-20-00-1 section 1.4.2(D)(5)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | "inability or unwillingness to provide documentation of alien status" (#192) | [ ] |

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
| Receiving disability benefits shows that a student is unfit for work | matches | [7 CFR 273.5(b)(2), 273.2(f)(1)(xi)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 273.2(f)(1)(xi) lets the State ask for proof. The rules don't | [ ] |
| Work study that another source contradicts is settled before it exempts a student | new | [7 CFR 273.2(f)(4)(iv), 273.5(b)(6)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | See D10 | [ ] |
| With 20 paid hours a week nobody has to settle the work study | new | [7 CFR 273.5(a), (b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) | The hours are enough (273.5(b)(5)). See D10 | [ ] |

| Golden case in [`member.yaml`](../../api/golden/snap/member.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| A citizen with a number, no disqualification and a full-time job can take part | matches | [218-RICR-20-00-1 section 1.2.5(A)(2); 7 CFR 273.11(c)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Someone who still gets SNAP in another household this month cannot, and nothing else is asked | matches | [7 CFR 273.3(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.3) | Checked first, so a newcomer is not asked anything for a month they can't take part in (#182) | [ ] |
| Someone disqualified for an intentional violation cannot | matches | [7 CFR 273.16(b), 273.11(c)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-F/section-273.16) | The case now says that the match is verified. See D9 | [ ] |
| Someone who refuses to give or apply for a Social Security number cannot | matches | [7 CFR 273.6(c); 218-RICR-20-00-1 section 1.4.12](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) |  | [ ] |
| Someone who has applied for a number can take part while they wait | **fixed** | [7 CFR 273.6(b)(2)(ii); 218-RICR-20-00-1 section 1.4.12(A), (C)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) | The household's word was enough before. See D6 | [ ] |
| An application for a number has to be proved first | new | [7 CFR 273.6(b)(2)(ii); 218-RICR-20-00-1 section 1.4.12(A), (C)(5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) | "proof of application from SSA will be required prior to certification". See D6 | [ ] |
| Nobody is certified before the disqualification records are checked | matches | [7 CFR 273.16(i)(4)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-F/section-273.16) |  | [ ] |
| A status that does not qualify settles it, so nothing else is asked | matches | [218-RICR-20-00-1 section 1.2.5(A)(2); 7 CFR 273.11(c)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | a violation that nobody asked about would count all of the income | [ ] |
| A status the household chose not to give settles it too, and nothing else is asked | new | [7 CFR 273.4(b)(2), 273.11(c)(3)(iii); 218-RICR-20-00-1 section 1.4.2(D)(5)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | an ineligible noncitizen (RICR 1.4.2(D)(5)(a)), so income counts as in 1.5.6(A)(1)(a) | [ ] |
| With two reasons both are given and the disqualification decides how income counts | matches | 7 CFR 273.11(c)(1) counts all of a disqualified person's income, whatever else is true of them | no section says which reason decides. Counting all of it is allowed for both (273.11(c)(1), (3)(i)). The case now says that the match is verified (D9) | [ ] |
| A student who also refuses to give a number is barred over the number first | **fixed** | 7 CFR 273.11(d)(1) leaves out the income only of nonhousehold members not mentioned in 273.11(c) | The case had a student whom the time limit bars, but RICR exempts students from it (C16). Now the student refuses to give a number | [ ] |
| A student with no exemption and no other bar is not a household member | matches | [7 CFR 273.1(b)(7)(i), 273.5(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5) |  | [ ] |
| A fleeing felon cannot take part | matches | [7 CFR 273.11(n), 273.1(b)(7)(ix)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | The case now says that this is verified. See D9 | [ ] |
| Someone with good cause for not having applied for a number can take part for one more month | matches | [7 CFR 273.6(d); 218-RICR-20-00-1 section 1.4.12(C)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) |  | [ ] |
| Out of months, hours that have not been verified leave it open whether someone can | matches | [7 CFR 273.2(f)(1)(xiv)(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | The person had two ages, 40 and 22. Corrected | [ ] |
| A match in the disqualification records bars nobody until it is verified | new | [7 CFR 273.2(f)(11)(ii), (iii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | The State has to contact the household or the State that made the record first. See D9 | [ ] |
| Nor does a warrant that has not been verified | new | [7 CFR 273.11(n)(1), (2), (5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | Four things have to be verified (273.11(n)(1)). See D9 | [ ] |
| Nor a conviction, or a sentence not complied with, that is still in question | new | [7 CFR 273.2(o)(3), (4), 273.11(s)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Both have to be verified. See D9 | [ ] |
| Nor a sanction over the work rules that nobody has confirmed | new | [7 CFR 273.7(f)(1)(ii): it begins only after a notice of adverse action](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.7) | See D9 | [ ] |
| Until the match is verified, a status that does not qualify is the only reason | new | [7 CFR 273.2(f)(11)(ii), 273.11(c)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | His income counts less his share, not in full. See D9 | [ ] |

| Golden case in [`disability.yaml`](../../api/golden/snap/disability.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Someone who receives SSI is disabled | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| A Social Security disability finding has to be verified | conflict | [7 CFR 273.2(f)(1)(viii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 271.2 and 273.2(f)(1)(viii)(A)(1) go by receiving the benefit, not by the finding. See C14 | [ ] |
| A veteran rated 100 percent is disabled | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| A veteran rated 70 percent is asked about other benefits | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Saying one is disabled is not enough without a benefit the regulation lists | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Someone who has no such benefit is not disabled for SNAP | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| A railroad disability annuity makes a person disabled | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) | The annuity alone isn't enough: 271.2 also asks for Medicare eligibility or SSI's criteria. Not covered yet | [ ] |
| Someone with Social Security who has not said what it is for is asked | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |
| Survivors' benefits do not make a person disabled | matches | [7 CFR 271.2 (elderly or disabled member, (2)-(11)); 218-RICR-20-00-1 section 1.4.11(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-271/section-271.2) |  | [ ] |

Reviewed by: ____________  Date: __________

### Batch 5. Work registration and the ABAWD time limit

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `abawd.clock_start` | 2023-09-01 | partly not retrievable | RI DHS notice, 7/29/2026 | The notice gives only the end, August 31, 2026. The start is worked out as 36 months earlier | [ ] |
| `abawd.clock_start` | 2026-09-01 | matches | RI DHS notice, 7/29/2026 | The 2026-09-01 start is stated | [ ] |
| `abawd.limits` | 2025-07-04 | conflict | 7 U.S.C. 2015(o)(2), (3); RICR 1.11.9 | Figures match RICR. Age and child wording differ from the statute (C5, C6) | [ ] |
| `work.registration` | 2025-01-17 | matches | 273.7(b)(1); RICR 1.11.1(A) | Link corrected (subpart C) | [ ] |
| `work.sanction_periods` | 2026-10-27 | new | 7 CFR 273.7(f)(2); RICR 1.11.5(B) | Added with #108. 1/3/6 months for the first, second and third occurrence; RI states no minimums beyond the federal ones | [ ] |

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
| A 65-year-old is excepted | conflict | [218-RICR-20-00-1 section 1.11.9(F)(1)(a); 7 U.S.C. 2015(o)(3)(A) says over 65; C5–C7 in snap-review.md (#109)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | RICR 18 to 64; statute "over 65" (C5). Source now cites RICR | [ ] |
| Living with a 14-year-old no longer excepts a parent | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Living with a 13-year-old excepts an adult | conflict | [218-RICR-20-00-1 section 1.11.9(F)(1)(c), (e); 7 U.S.C. 2015(o)(3)(C) requires responsibility for the child; C5–C7 in snap-review.md (#109)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | RICR: anyone in the household; statute: responsibility (C6). Source now cites RICR | [ ] |
| Working 20 hours a week meets the requirement and the month does not count | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Someone exempt from work registration is excepted | matches | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Eighty hours in 30 days regains eligibility | matches | [7 CFR 273.24(d); RICR 1.11.9(G)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Losing the work that regained eligibility allows three more months, once | **fixed** | [7 CFR 273.24(e); RICR 1.11.9(G)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Same outcome. The old facts listed one month as both countable and extended. See D4 | [ ] |
| The three more months run in a row from the first, even if one went unused | new | [7 CFR 273.24(e); RICR 1.11.9(G)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | First extension month February; ends after April. See D4 | [ ] |
| A 62-year-old is exempt from work registration but subject to the time limit | conflict | [7 U.S.C. 2015(d)(1)(A), (d)(2), (o)(3)(D) (P.L. 119-21 section 10102); C5–C7 in snap-review.md (#109)](https://www.govinfo.gov/content/pkg/USCODE-2024-title7/html/USCODE-2024-title7-chap51-sec2015.htm) | 2015(d)(1) against (d)(2); see C7 | [ ] |
| Twelve hours of work and eight in a work program meet the requirement together | matches | [7 CFR 273.24(a)(1)(iii)](https://www.ecfr.gov/current/title-7/section-273.24) |  | [ ] |
| Work without pay counts toward the 20 hours like paid work | matches | [7 CFR 273.24(a)(2); RICR 1.11.9(D)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| Receiving disability benefits shows that someone is unfit for work | matches | [7 CFR 273.24(c)(2)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-G/section-273.24) |  | [ ] |
| When another source counts other months, how many were used is settled first | new | [7 CFR 273.2(f)(4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | With fewer than three months used, he could take part. See D10 | [ ] |
| Two months into the clock it makes no difference how many were used | new | [7 U.S.C. 2015(o)(2), (3) as amended by P.L. 119-21 section 10102; RICR 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) | Nobody can have used three months in September and October. See D10 | [ ] |

| Golden case in [`work_sanction.yaml`](../../api/golden/snap/work_sanction.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Nobody with no violation on record is sanctioned | new | [218-RICR-20-00-1 section 1.2.5](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| A first refusal to comply bars the month of the violation | new | [7 CFR 273.7(f)(2); 218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | One month from the violation. Added with #108 | [ ] |
| The month after a one-month sanction is no longer barred | new | [7 CFR 273.7(f)(2); 218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| A second refusal bars three months | new | [7 CFR 273.7(f)(2); 218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| The month after a three-month sanction is no longer barred | new | [7 CFR 273.7(f)(2); 218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| A third refusal bars six months | new | [7 CFR 273.7(f)(2); 218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| A fourth refusal bars six months too, the same as the third | new | [218-RICR-20-00-1 section 1.11.5(B): no RI provision beyond the third occurrence](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Good cause for not complying is not sanctioned | new | [218-RICR-20-00-1 section 1.11.5(C)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Someone exempt from the work requirement when it happened is not sanctioned | new | [218-RICR-20-00-1 section 1.11.8(A)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Showing compliance within the minimum month does not shorten it | new | [218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Showing compliance after the minimum period extends the disqualification to that month | new | [218-RICR-20-00-1 section 1.11.5(B): the later of compliance or the minimum period](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| The month after that late compliance is no longer barred | new | [218-RICR-20-00-1 section 1.11.7](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| A first voluntary quit without good cause bars the month of the violation | new | [7 CFR 273.7(j)(3)(vi)-(viii); 218-RICR-20-00-1 section 1.11.8(A)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Good cause for a voluntary quit is not sanctioned | new | [218-RICR-20-00-1 section 1.11.8(C)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Reducing hours below 30 a week without good cause is sanctioned the same way | new | [7 CFR 273.7(j)(1)(ii); 218-RICR-20-00-1 section 1.11.8(A)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Unknown whether there was good cause leaves it open | new | [218-RICR-20-00-1 section 1.11.5(C)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| Unknown occurrence count leaves the period, and the outcome, open | new | [218-RICR-20-00-1 section 1.11.5(B)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Added with #108 | [ ] |
| A sanction that nobody has verified bars nobody | new | [7 CFR 273.2(f)(11)(ii), (iii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Added with #108, following D9 | [ ] |

Reviewed by: ____________  Date: __________

### Batch 6. Certification, reporting, hearings and expedited service

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `adverse_action.days` | 2026-10-25 | matches | 273.13(a)(1); RICR 1.14(B) | 10 days. How they are counted: [snap-changes.md](snap-changes.md#the-dates) | [ ] |
| `application.days` | 2026-10-25 | new | RICR 1.3.1(C), 1.3.8(A)(1)(b), (B)(1)(c)(2); 273.2(g)(1), (h) | 30, 15 and 60. RICR 1.3.8(C)(1)(a) and 1.3.7(A)(4) allow a denial after 15 days without an answer. (A)(1)(b) gives the household until day 60, which is used until a reviewer decides (#159). The federal minimum is 10 days, not 15 | [ ] |
| `certification.periods` | 2026-10-25 | conflict | RICR 1.8(A), 1.13.1, 1.13.2, 1.24.2, 1.24.6 | Figures match. RICR sections disagree on who joins ESAP (C9) | [ ] |
| `expedited.days` | 2020-07-14 | matches | 273.2(i)(3)(i); RICR 1.3.9(B)(2) | 7 days. Link corrected (subpart A) | [ ] |
| `expedited.limits` | 2020-07-14 | matches | 273.2(i)(1); RICR 1.3.9(A) | $150 and $100. Link corrected (subpart A) | [ ] |
| `certification.deadlines` | 2026-10-25 | matches | RICR 1.7(A)(3)(c), 1.13.2(B)(2), (3); 273.14(c)(2) | Form in month 5, report by the 5th, new application by the 15th | [ ] |
| `expedited.liquid_resources` | 2026-10-25 | matches | 273.2(i)(1)(i); RICR 1.3.9(A)(1) | Stocks and bonds are liquid in 273.8(c)(1), but not in this list. The list also has lump sums, which the form doesn't ask about as a resource | [ ] |
| `expedited.postponed_months` | 2026-10-25 | new | 273.2(i)(4)(iii); RICR 1.3.9(F)(4) | 1 month, or 2 after the 15th. The regulation also allows a normal period in which benefits stop until the proof is in | [ ] |
| `expedited.postponed_proof_days` | 2026-10-25 | new | RICR 1.3.9(D)(5)(a); 273.2(i)(4)(iii) | 30 days from the application | [ ] |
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
| A homeless household whose costs are below the homeless shelter amount compares it with income and cash | new | [218-RICR-20-00-1 sections 1.3.9(A)(1), 1.5.7(A)(6)(e)(1)(AA)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 154 < 205.66; against the 74 alone it would not be. Keeps what the estimate brought before C1 (#152) | [ ] |

Reviewed by: ____________  Date: __________

### Batch 7. Whole households

From the facts on record to the allotment and the certification period. They rest on the figures of
all the other batches, so do this one last.

| Golden case in [`eligibility.yaml`](../../api/golden/snap/eligibility.yaml) | Result | Source | Working or notes | OK |
|---|---|---|---|---|
| Worked example A: a working single parent of two who rents and pays for heat | matches | docs/research/03-snap.md section 3.6, example A (RICR 1.5.7, 1.15; FNS FY2027 tables) | 2,000 - 400 - 217 - 300 = 1,083; less $769; 808 - 95; 713 x 13/30 = 308.97; applied after the 15th | [ ] |
| Worked example B: an elderly woman alone whose energy assistance brings the utility allowance | matches | docs/research/03-snap.md section 3.6, example B (RICR 1.5.7, 1.15, 1.24; FNS FY2027 tables) | nobody has to be asked about farm work; 1,400 - 217 - 183 = 1,000; shelter 1,774 - 500, uncapped; 306 x 29/30 = 295.8 | [ ] |
| A citizen mother and child keep benefits when the father's status does not qualify | matches | [218-RICR-20-00-1 section 1.5.6(A)(1)(a); 7 CFR 273.11(c)(2), (3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | two of three shares of 1,800; 1,200 - 240 - 217 = 743; rent 600.50 - 371.50 = 229; 562 - 155. Another way to round gives net 513 and 408 a month (C2) | [ ] |
| A household that chooses not to give the father's status still gets SNAP for the mother and child | new | [7 CFR 273.2(f)(1)(ii)(A), 273.4(b)(2), 273.11(c)(3)(iii); 218-RICR-20-00-1 sections 1.4.2(B), (D)(5), 1.5.6(A)(1)(a)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | the figures of the case above: 273.11(c)(3)(iii) lets the State count all or all but a pro rata share, and RICR 1.5.6(A)(1)(a)(2) counts the pro rata share | [ ] |
| Someone alone who chooses not to give their status cannot get SNAP, and is not asked again | new | [7 CFR 273.4(b)(2); 218-RICR-20-00-1 section 1.4.2(D)(5)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An ineligible student's wages do not count for the rest of the household | matches | [7 CFR 273.1(b)(7)(i), 273.11(d)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | and nobody has to verify what Ben earns; 1,000 - 200 - 217; 306 - 175 | [ ] |
| Someone who still gets SNAP in another household takes no part, and nothing of his counts | matches | [7 CFR 273.3(a)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.3) | Ben moved in from a household that still gets SNAP for him (#182); he is not a member (273.11(d)), as with the student above; 1,000 - 200 - 217; 306 - 175 | [ ] |
| Income over every limit is denied | matches | [218-RICR-20-00-1 section 1.15(E), Tables I, II and IV](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | over 130% ($1,729) and over 185% ($2,461) | [ ] |
| Between the limits, a TANF-funded service would decide it, so that is asked | matches | [218-RICR-20-00-1 sections 1.5.1(A)(7), 1.15(E)(1)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | every household within 185% probably has the service, and then nobody has to be asked. See C19 | [ ] |
| With the service authorized the same household is eligible | matches | [218-RICR-20-00-1 sections 1.5.1(A)(7), (E)(2), 1.15(E)(1)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | with no resource test, so nothing to verify; 306 - 137 | [ ] |
| The service does not help a household with someone disqualified for an intentional violation | matches | [218-RICR-20-00-1 section 1.5.1(G)(1)(a); 7 CFR 273.2(j)(2)(vii)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | net 1,223 is within $1,330. The case now says that the match is verified (D9) | [ ] |
| Nor does it help a household with a fleeing felon | matches | [7 CFR 273.2(j)(2)(vii)(D), 273.11(n)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | RICR 1.5.1(G)(1) doesn't name fleeing felons, but 273.2(j)(2)(vii)(D) does. The case now says that the warrant is verified (D9) | [ ] |
| Savings over the limit are denied when no service was authorized | matches | [218-RICR-20-00-1 section 1.5.5(B)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A household where nobody can take part is denied | matches | [218-RICR-20-00-1 sections 1.2.5(A)(2)(a), 1.4.2](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A resident of a nursing home is denied without being asked anything else | matches | [7 CFR 273.1(b)(7)(vi)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) |  | [ ] |
| What the application form asks is not enough, and the rest is listed | matches | [7 CFR 273.2(f), (i)(1)(i), (i)(3)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | and it still gets benefits within seven days; nothing is asked for the time limit: Rhode Island's clock restarted on September 1, 2026, so nobody can have used three months by November | [ ] |
| Wages nobody has verified hold the decision, with a provisional allotment | matches | [7 CFR 273.2(f)(1)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,000 - 200 - 217 = 583; 306 - 175 | [ ] |
| Someone out of work who has used three months in the clock cannot take part | matches | [7 U.S.C. 2015(o) as amended by P.L. 119-21 section 10102; 218-RICR-20-00-1 section 1.11.9](https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm) |  | [ ] |
| Everyone on SSI meets the limits outright and is not asked for a Social Security number | matches | [7 CFR 273.2(j)(2)(i), (v); 218-RICR-20-00-1 section 1.5.1(A)(2), (E)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 994 - 217; 306 - 234. RICR 1.5.1(E)(1)(c) deems the number given "without the required verification", which could also mean that only the proof is waived | [ ] |
| A bill nobody has verified holds the decision, and the amounts with and without it are given | matches | [7 CFR 273.2(f)(3)(ii); 218-RICR-20-00-1 section 1.5.7(C)(4)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,400 - 217 - 183 = 1,000; rent 900 - 500; 306 - 180; 1,400 - 217 = 1,183; rent 900 - 591.50 = 309; 306 - 263 | [ ] |
| Told so, the household is decided without the bill, which can still be verified | matches | [7 CFR 273.2(f)(3)(ii); 218-RICR-20-00-1 section 1.5.7(C)(4)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| An elderly woman without earnings is approved on her word about her heating bill | new | [218-RICR-20-00-1 sections 1.24.2(A), 1.24.5(B)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,400 - 217 = 1,183; 700 + 874 - 591.50 = 982.50, so 983; net 200; 306 - 60. See D5 | [ ] |
| Without a disability that is not shown, a woman of 36 has to show her heating bill too | new | [218-RICR-20-00-1 sections 1.24.2(A), 1.24.5(B)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Without both: 1,183; 900 - 591.50 = 308.50, so 309; 306 - 263. With both: 900 + 874 - 591.50 is all of the 1,183, so the maximum | [ ] |
| A bill too small to be deducted does not hold the decision | matches | [7 CFR 273.2(f)(1)(iv): costs are verified before a deduction is allowed](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | only costs over $35 count | [ ] |
| But it does when another source contradicts it, so that she can settle that first | new | [7 CFR 273.2(f)(4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 306 - 263 with it or without it. See D8 | [ ] |
| A household that would get nothing without the bill waits for it, whatever it was told | **fixed** | [7 CFR 273.2(f)(3)(ii), last sentence, and (h)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | At 2,000 the bill could not help: net income was 1,500 with it. Now 1,750. 1,533 - 134 = 1,399 is over 1,330; with the bill 1,350 - 225 = 1,125. See D7 | [ ] |
| A household that would get nothing with the bill either is denied at once | new | [7 CFR 273.2(f)(3)(ii), last sentence, and (h)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Without it 1,783 - 9 = 1,774, with it 1,600 - 100 = 1,500; both are over 1,330. See D7 | [ ] |
| But nobody is denied at once while another source contradicts what she owns | new | [7 CFR 273.2(f)(3)(ii), (4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | With the bill she is within the income limit, so the savings decide it: over 4,750 as reported. See D7 and D8 | [ ] |
| A mother whose permanent residence is not verified holds the decision | matches | [7 CFR 273.2(f)(1)(ii); 218-RICR-20-00-1 sections 1.4.2(D)(6), 1.5.6(A)(1)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,200 - 240 - 217 = 743; rent 900 - 371.50 = 529; 808 - 65; her children alone, as below | [ ] |
| Told so, her children are certified, with her income counted less her share | matches | [7 CFR 273.2(f)(1)(ii); 218-RICR-20-00-1 sections 1.4.2(D)(6), 1.5.6(A)(1)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | two of three shares of 1,200; 800 - 160 - 217 = 423; rent 600 - 211.50 = 389; 562 - 11; rounding only at the end gives net 35 and the same benefit (C2) | [ ] |
| A family that pays for electricity is asked whether it runs heat or air conditioning | matches | [218-RICR-20-00-1 section 1.5.7(C)(2)(a), (f); 7 CFR 273.9(d)(6)(iii)(D)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| When it does, the standard allowance takes the place of the electric bill | matches | [218-RICR-20-00-1 section 1.5.7(C)(2)(a), (f); 7 CFR 273.9(d)(6)(iii)(D)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,000 - 400 - 217 = 1,383; 900 + 874 - 691.50 is over the cap; 1,383 - 769; 808 - 185 | [ ] |
| When it does not, the bill itself counts | matches | [218-RICR-20-00-1 section 1.5.7(C)(2)(a), (f); 7 CFR 273.9(d)(6)(iii)(D)(1)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,020 - 691.50 = 329; 808 - 317; rounding only at the end gives net 1,055 and the same benefit (C2) | [ ] |
| A bill the ineligible father pays counts less his share, the electric bill like the rent | matches | [218-RICR-20-00-1 sections 1.5.6(A)(1)(a)(3)(AA), 1.5.7(A)(6)(e)(1)(DD)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,200 - 240 - 217 = 743; 700 - 371.50 = 329; 562 - 125; rounding only at the end gives net 415 and the same benefit (C2) | [ ] |
| A father in college whom the family's RI Works grant covers can take part | matches | [218-RICR-20-00-1 sections 1.4.13(A)(4), 1.5.1(A)(1); 7 CFR 273.5(b)(3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 721 - 217 = 504; rent 1,000 - 252 = 748; the period should end with their RI Works redetermination (RICR 1.8.1(A)(1)), which isn't covered yet | [ ] |
| A grant paid to an ineligible mother with nothing of her own counts in full, and so does her rent | matches | [218-RICR-20-00-1 section 1.5.6(A)(1)(a)(2)(BB), (3)(EE)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 554 - 217 = 337; rent 200 - 168.50 = 32; 562 - 92; rounding only at the end gives net 306 and the same benefit (C2) | [ ] |
| A disqualified husband's age keeps the medical and uncapped shelter deductions for his wife | matches | [7 CFR 273.11(c)(1)(i); 218-RICR-20-00-1 section 1.5.6(A)(1)(b)(1)(AA)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | within 130% for one ($1,729), which applies: she is 55; 1,700 - 217 - 365 = 1,118; 1,200 + 874 - 559 = 1,515; the time limit can't matter before December 2026. The case now says that the match is verified (D9) | [ ] |
| A mother on SSI is categorically eligible although her son refuses to give his number | fixed | [FNS Handbook 310 (Change 1, October 27, 2025) section 846, which leaves out of categorical eligibility someone disqualified for failing to provide or apply for an SSN; 7 CFR 273.2(j)(2)(ix); C17](https://snapqcs.fns.usda.gov/Welcome/Doc/FNS310Handbook.pdf) | Expected a denial over his savings before. 994 - 217 = 777; 30% is 233.10, up to 234; 306 - 234 = 72. See C17 | [ ] |
| Good cause for having no Social Security number yet lasts through the next month | matches | [7 CFR 273.6(d); 218-RICR-20-00-1 section 1.4.12(C)(3), (5)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.6) | now with proof of the good cause (D6) | [ ] |
| Out of months, a husband whose work program hours are not verified is left out until they are | matches | [7 CFR 273.2(f)(1)(xiv)(A), 273.24(a)(1), 273.11(c)(2)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,000 - 200 - 217 = 583; 306 - 175; 562 - 175; if the State agency runs the program, its own record is the proof (273.2(f)(1)(xiv)(A)) | [ ] |
| He is not left out while nobody has said in which months he has used the time limit | matches | [7 CFR 273.2(f)(1)(xiv)(A), 273.24(a)(1), 273.11(c)(2)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | with a month left he needs no hours | [ ] |
| Someone of 45 whose Social Security puts them over the gross limit is asked if it is for a disability | matches | [7 CFR 271.2 (elderly or disabled member, (2)), 273.9(a); 218-RICR-20-00-1 section 1.4.11(A)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | the limit is $1,729, but not for a disabled member | [ ] |
| If it is, there is no gross limit, and they are eligible | matches | [7 CFR 271.2 (elderly or disabled member, (2)), 273.9(a); 218-RICR-20-00-1 section 1.4.11(A)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1,750 - 217 = 1,533; 1,400 - 766.50 = 634; 306 - 270; rounding only at the end gives net 900 and the same benefit (C2) | [ ] |
| If it is not, they are over the limit | matches | [7 CFR 271.2 (elderly or disabled member, (2)), 273.9(a); 218-RICR-20-00-1 section 1.4.11(A)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) |  | [ ] |
| A veteran's rating that is not verified is not left out before anyone asks what their Social Security is for | matches | [7 CFR 273.2(f)(1)(viii), 273.9(d)(6)(ii); 218-RICR-20-00-1 section 1.6.7(F)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,200 - 217 = 983; 1,400 - 491.50 = 909; 306 - 23 | [ ] |
| Once it is known not to be for a disability, the limit on shelter costs applies until the rating is verified | matches | [7 CFR 273.2(f)(1)(viii), 273.9(d)(6)(ii); 218-RICR-20-00-1 section 1.6.7(F)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | at most 769 of 909: 983 - 769 = 214; 306 - 65 | [ ] |
| A couple is not decided before the match for the husband is verified | new | [7 CFR 273.2(f)(11)(ii), 273.16(i)(4)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,000 - 200 - 217 = 583; 562 - 175. See D9 | [ ] |
| When its time is up, the couple is decided as if there were no match | new | [7 CFR 273.2(f)(11)(ii), (g)(1). 273.2(o)(4) and 273.11(n)(5) say so for felonies and warrants](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | As above. No source says so for a violation of this program. See the interpretations, and D9 | [ ] |
| Once the match is verified, the wife gets what one person gets | new | [7 CFR 273.11(c)(1), 273.16(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | All of his income would count, and he has none: 306 - 175 | [ ] |
| A check that found nothing holds the decision if another source contradicts it | new | [7 CFR 273.2(f)(4)(iv), 273.16(i)(4)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 562 - 175, as above. See D8 | [ ] |
| A couple over the limits with or without the match is denied at once | new | [218-RICR-20-00-1 section 1.15(E), Tables I, II and IV](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | The highest limit is $3,337 for two and $2,461 for one. See D9 | [ ] |
| A match that is not verified does not take away what the TANF-funded service brings | new | [7 CFR 273.2(f)(11)(ii), (j)(2)(vii)(A); 218-RICR-20-00-1 sections 1.5.1(A)(7), (G)(1)(a), 1.15(A)(6)(a)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 2,800 is over 130% for two ($2,345) and within 185% ($3,337); 2,800 - 560 - 217 = 2,023; 562 - 607, so the minimum. See D9 | [ ] |
| Nobody is denied while verifying a work sanction could make the household eligible | new | [7 CFR 273.2(j)(2)(i), (ix)(E); 218-RICR-20-00-1 section 1.5.1(J)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | His 9,000 is over the $4,500 for two. Nobody looks at it once he is left out and she receives SSI. See D9 and the interpretations | [ ] |
| Once the sanction is verified, his wife is eligible through her SSI | new | [7 CFR 273.2(j)(2)(i), (ix)(E); 218-RICR-20-00-1 section 1.5.1(J)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 900 - 217 = 683; 306 - 205 | [ ] |
| A match for a student whose wages would then count holds the decision | new | [7 CFR 273.11(c)(1), (d)(1), 273.2(f)(11)(ii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | Without his wages 306 - 175. With them 1,600 - 320 - 217 = 1,063; 306 - 319, so the minimum. See D9 and the interpretations | [ ] |
| If he has no income, it makes no difference, and nobody waits for it | new | [7 CFR 273.11(c)(1), (d)(1), 273.2(f)(11)(ii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | 306 - 175 either way. See D9 | [ ] |
| Nobody is turned down over a status that another source contradicts | new | [7 CFR 273.2(f)(4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | A refugee can't get SNAP, but a permanent resident can. 1,000 - 200 - 217 = 583; 306 - 175. See D10 | [ ] |
| When its time is up, the couple is decided without the husband whose status is in question | new | [218-RICR-20-00-1 section 1.4.2(D)(6)(b); 7 CFR 273.11(c)(2), (3)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 306 - 175 for her alone; 562 - 175 if his status turns out to qualify. See D10 | [ ] |
| Nobody is turned down as a student while another source says they are not in college | new | [7 CFR 273.2(f)(4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 583 as above; 306 - 175. See D10 | [ ] |
| How the wages of a student count waits until his status is settled | new | [7 CFR 273.2(f)(4)(iv), 273.11(c)(2), (3), (d)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.11) | A student's wages don't count: 306 - 175. Without a status half of his 600 does: 1,300 - 260 - 217 = 823; 306 - 247. See D10 | [ ] |
| A housemate who pays for his meals is not left out while another source says that he does not | new | [7 CFR 273.1(a)(3), (b)(3), 273.2(f)(4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | Who buys and prepares food with her is in the household. As reported, 306 - 175. See D10 | [ ] |
| A mother is not denied over her son's savings while another source says the RI Works grant covers him too | new | [7 CFR 273.2(f)(4)(iv), (j)(2)(i), (v); 218-RICR-20-00-1 sections 1.5.1(A)(1), 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | If the grant covers them both, there is no limit on savings. 554 - 217 = 337; 562 - 102. See D10 | [ ] |
| Between the limits, nobody is denied while another source says that a TANF-funded service was authorized | new | [7 CFR 273.2(f)(4)(iv); 218-RICR-20-00-1 sections 1.5.1(A)(7), 1.6.3(A)(1)(b)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | If it was: 1,800 - 360 - 217 - 769 = 454; 306 - 137. See D10 | [ ] |
| Over every limit she is denied at once, because the service could not help | new | [218-RICR-20-00-1 sections 1.5.1(A)(7), 1.15(E), Tables I, II and IV](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Over 185% ($2,461). 3,000 - 600 - 217 - 769 = 1,414, over $1,330. See D10 | [ ] |
| Nobody is denied over savings while another source says that they belong to someone else | new | [7 CFR 273.2(f)(4)(iv), 273.8(d); 218-RICR-20-00-1 sections 1.5.5(J)(5), 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 9,000 is over $3,000 only if they are hers. See D10 | [ ] |
| Whether two people are married is settled first when another source contradicts it | new | [7 CFR 273.1(b)(1)(i), 273.2(f)(4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | Only a married couple is one household without sharing meals. As reported, 562 - 175. See D10 | [ ] |
| So is a birth date, which decides whose medical bills are deducted | new | [7 CFR 273.2(f)(4)(iv), 273.9(d)(3); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | At 70: 1,000 - 217 - (235 - 35) = 583; 306 - 175. See D10 | [ ] |
| So is whether a housemate shares the meals | new | [7 CFR 273.1(a), 273.2(f)(1)(x), (4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | As reported, 306 - 175. See D10 | [ ] |
| So is whether a husband lives there | new | [7 CFR 273.1(a), 273.2(f)(1)(x), (4)(iv); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | As reported, 306 - 175. See D10 | [ ] |
| At 62 the disability for which she receives SSI still lifts the time limit | new | [7 U.S.C. 2015(o)(3) as amended by P.L. 119-21 section 10102; 7 CFR 273.24(c)(2)(i)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-G/section-273.24) | 600 - 217 = 383; 114.9 up to 115; 306 - 115. See D11 | [ ] |
| Out of months, she is not denied while another source has different information about the income that could let her in | new | [7 CFR 273.2(f)(4)(iv), 273.7(b)(1)(v), 273.24(c)(5); 218-RICR-20-00-1 section 1.6.3(A)(1)(b)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-G/section-273.24) | Unemployment compensation, for example, would except her. See D10 | [ ] |
| A boarder is asked where they live before anyone turns them down | new | [7 CFR 273.1(b)(3), (b)(7)(vi); 218-RICR-20-00-1 section 1.2.8](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | In a shelter they would not be a boarder. See D11 | [ ] |
| Nobody is denied while a status still to be verified could make her SSI enough | new | [7 CFR 273.2(j)(2)(i), (ix)(E); 218-RICR-20-00-1 section 1.5.1(J)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | His 9,000 is over the limit for two. Nobody looks at it if his status does not qualify and she receives SSI. See D11 | [ ] |
| Over the limits whoever shares the meals, nobody waits to settle that | new | [7 CFR 273.2(f)(4)(iv), (g)(1); 218-RICR-20-00-1 section 1.15(E), Tables I, II and IV](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | The highest limit is $3,337 for two and $2,461 for one. See D10 | [ ] |
| Nor does anyone wait to settle an age that changes nothing | new | [7 CFR 273.2(f)(4)(iv), (g)(1); 218-RICR-20-00-1 section 1.15(E), Tables I, II and IV](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 1,000 - 200 - 217 = 583; 306 - 175. No medical or shelter costs, which count by age. See D10 | [ ] |
| Different information about his studies does not take away expedited service | new | [7 CFR 273.2(i)(1)(iii), (3)(i), (4)(i)(B), 273.11(d)(1); 218-RICR-20-00-1 section 1.3.9(A), (B)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | As reported nothing counts, less than the rent of 900. With his 1,200 it would be more. Day 7 is November 9. See D10 | [ ] |
| With a foster child, nobody is denied before the household was asked whether to include the child | new | [7 CFR 273.1(b)(4), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | 1,800 is over $1,729 for one. For two: 1,800 - 360 - 217 = 1,223; 366.9 up to 367; 562 - 367 = 195. See D12 | [ ] |
| Included at its request, a foster child makes the household large enough for its income | new | [7 CFR 273.1(b)(4), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | As above. See D12 | [ ] |
| A household that does not want to include a foster child is decided without the child | new | [7 CFR 273.1(b)(4), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | As above. See D12 | [ ] |
| A foster care payment for a child the household does not include does not count | new | [7 CFR 273.1(b)(4), 273.9(b)(2)(ii), (c)(15); 218-RICR-20-00-1 sections 1.2.6(A)(1)(b), 1.5.2(A)(2)(a)(14), 1.5.3(A)(24)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1.5.3(A)(24)(a): exclude it "unless the household elects to include the foster child or adult" | [ ] |
| A foster care payment counts for a foster child the household includes | new | [7 CFR 273.1(b)(4), 273.9(b)(2)(ii), (c)(15); 218-RICR-20-00-1 sections 1.2.6(A)(1)(b), 1.5.2(A)(2)(a)(14), 1.5.3(A)(24)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1.5.2(A)(2)(a)(14): include it for those "considered members of the SNAP household" | [ ] |
| Without a foster child, the household is shown what it would get without the payment for the child | new | [7 CFR 273.1(b)(4), 273.9(b)(2)(ii), (c)(15); 218-RICR-20-00-1 sections 1.2.6(A)(1)(b), 1.5.2(A)(2)(a)(14), 1.5.3(A)(24)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | As above, for each choice. See D12 | [ ] |
| A foster care payment for an adult the household does not include does not count | new | [7 CFR 273.1(b)(4), 273.9(b)(2)(ii), (c)(15); 218-RICR-20-00-1 sections 1.2.6(A)(1)(b), 1.5.2(A)(2)(a)(14), 1.5.3(A)(24)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1.5.3(A)(24)(a): "children or adults" | [ ] |
| A guardianship payment counts for a child who is a member of the household | new | [7 CFR 273.1(b)(4), 273.9(b)(2)(ii), (c)(15); 218-RICR-20-00-1 sections 1.2.6(A)(1)(b), 1.5.2(A)(2)(a)(14), 1.5.3(A)(24)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | 1.5.2(A)(2)(a)(14): "foster care and/or guardianship payments" | [ ] |
| With a boarder, nobody is denied before the household was asked whether to include them | new | [7 CFR 273.1(b)(3)(ii), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | The same figures. What the boarder pays is left out ([not covered yet](snap-determination.md#not-covered-yet)). See D12 | [ ] |
| Included at its request, a boarder makes the household large enough for its income | new | [7 CFR 273.1(b)(3)(ii), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | As above. See D12 | [ ] |
| A household that does not want to include a boarder is decided without them | new | [7 CFR 273.1(b)(3)(ii), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | As above. See D12 | [ ] |
| A household is told when including a boarder would bring it less | new | [7 CFR 273.1(b)(3)(ii), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | 1,000 - 200 - 217 = 583; 306 - 175. For two, 4,000 is over $3,337, the highest limit. See D12 | [ ] |
| A household that is over the limits with and without a foster child is denied at once | new | [7 CFR 273.1(b)(4), 273.10(e)(2); 218-RICR-20-00-1 sections 1.2.6(A)(1), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1) | 9,000 is over every limit for one and for two. See D12 | [ ] |
| Someone with nearly nothing gets benefits once the identity is shown, before the rest is proved | new | [7 CFR 273.2(i)(4)(i), (iii), 273.10(a)(1)(ii); 218-RICR-20-00-1 sections 1.3.9(D), (F)(4), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Net income is 0, so 306, the most for one. Applied on November 10: 306 x 21 / 30 = 214.2 | [ ] |
| Applying after the 15th, the next month is paid before the proof as well | new | [7 CFR 273.2(i)(4)(i), (iii), 273.10(a)(1)(ii); 218-RICR-20-00-1 sections 1.3.9(D), (F)(4), 1.15](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 306 x 11 / 30 = 112.2, and 306 for December | [ ] |
| Without proof of identity even expedited benefits wait | new | [7 CFR 273.2(i)(4)(i)(A); 218-RICR-20-00-1 sections 1.3.9(D)(1), 1.6.7(A)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | (A): the applicant's identity is verified in all cases | [ ] |
| Proof that is still owed from last time cannot be postponed again | new | [7 CFR 273.2(i)(4)(iv); 218-RICR-20-00-1 section 1.3.9(G)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | (iv); RICR 1.3.9(G)(1) | [ ] |
| A household that applies again before its certification period ends is recertified on proof, without expedited service | new | [7 CFR 273.2(i)(4)(iv); 218-RICR-20-00-1 section 1.3.9(B)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | (iv): "shall not apply at recertification if a household reapplies before the end of its current certification period" | [ ] |
| On the day after its certification period ends, a household can get expedited service again | new | [7 CFR 273.2(i)(4)(iv); 218-RICR-20-00-1 section 1.3.9(B)(1)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | the figures of the case "Someone with nearly nothing gets benefits once the identity is shown" | [ ] |
| The earnings of a child in high school less than half time are left out | new | [7 CFR 273.9(c)(7)](https://www.govinfo.gov/content/pkg/CFR-2025-title7-vol4/xml/CFR-2025-title7-vol4-sec273-9.xml) | 2,600 alone is within $2,960 for three; with Kim's 500 it is not. See C15 (#152) | [ ] |
| A medical bill another source contradicts is no reason to wait for someone under 60 | new | [7 CFR 273.2(f)(4)(iv), 273.9(d)(3)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Nothing is deducted for it at $0, as reported or at $10,000,000. Reads 273.2(f)(4)(iv) as allowing a decision when settling it changes nothing (#153) | [ ] |
| Rent another source contradicts is no reason to wait for someone who gets the most there is | new | [7 CFR 273.2(f)(4)(iv)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | No income: 306, the most for one, whatever the rent. Same reading (#153) | [ ] |
| A status another source contradicts is no reason to wait when the household is over every limit | new | [7 CFR 273.2(f)(4)(iv)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | 9,000 is over the gross and net limits for one or two. Same reading as #153 (#204) | [ ] |
| But a status that decides how many take part is settled first | new | [7 CFR 273.2(f)(4)(iv)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | No income: the most for two, or for one if Ben can't take part (#204) | [ ] |
| When her status is proved and only her 44 quarters of work are not, only the quarters wait | new | [7 CFR 273.2(f)(1), (2), (3)(ii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | Proof is read for each answer on a record, not for the record as a whole (#155) | [ ] |
| Told so, it is the quarters that are left out, not her status | new | [7 CFR 273.2(f)(1), (2), (3)(ii)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2) | The same figures as for an unverified status; the decision names the quarters (#155) | [ ] |
| Wages she was asked in writing to prove, and did not, are why her application is denied | new | [218-RICR-20-00-1 section 1.3.8(A)(1)(b), (B)(1)(c); 7 CFR 273.2(h)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Income is never left out, so it still waits, and the worker confirmed the delay is hers (#159) | [ ] |
| Once the wages are proved after all, she is decided on them, not denied | new | [218-RICR-20-00-1 section 1.3.8(A)(1)(b), (B)(1)(c); 7 CFR 273.2(h)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | What is no longer missing can't be a reason (#159) | [ ] |
| Proved wages leave her waiting for a number nobody asked her for, not denied | new | [218-RICR-20-00-1 section 1.3.8(A)(1)(b), (B)(1)(c); 7 CFR 273.2(h)(2)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | Only what was asked for in writing can be a reason (#159) | [ ] |
| A bill she was asked to prove and did not is left out, and she is approved without it | new | [218-RICR-20-00-1 section 1.3.8(A)(1)(b), (B)(1)(c); 7 CFR 273.2(f)(3)(ii)](https://rules.sos.ri.gov/regulations/part/218-20-00-1) | A household that gets something without what is missing is approved, not denied (#159) | [ ] |
| Proof of her pension that came after day 30 costs her November, not December | new | [7 CFR 273.2(h)(2)(ii); 218-RICR-20-00-1 section 1.3.8(C)(1)(b), (d)](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2); 7 CFR 273.10(f) | Nothing for November; the period starts in December, the first month she may take part in, and ends a month later (#132) | [ ] |

Reviewed by: ____________  Date: __________

### Batch 8. Restoring benefits lost in a past month

Issue #171. Not a rule a decision runs, so there are no golden cases: `RestorationService.check`
([snap-restoration.md](snap-restoration.md)) is a worker-triggered comparison of two
determinations, tested in `api/tests/test_snap_restoration.py`.

| Parameter `snap.` | Effective | Result | Seen in | Notes | OK |
|---|---|---|---|---|---|
| `restoration.lookback_months` | 2026-10-25 | new | 7 CFR 273.17(a)(1), (2); 218-RICR-20-00-1 section 1.19(A)(1), (6) | 12 months, counted from the earlier of a restoration request and the agency's discovery of the loss | [ ] |
| `restoration.agency_action_days` | 2026-10-25 | new | 7 CFR 273.12(c)(1)(i); 218-RICR-20-00-1 section 1.13.1(D)(1)(c), (D)(2) | 10 days for the agency to act on a reported change that would raise benefits, not `snap.reporting.days` (the household's own deadline to report) or `snap.adverse_action.days` (the notice period for a reduction) | [ ] |
| `nac.days` | 2026-10-25 | new | 7 CFR 272.18(c)(3)(ii), (c)(3)(iii)(A) | At least 10 days to answer a notice of match results from the National Accuracy Clearinghouse, counted from the day it is given (#37). Nothing about the match counts against anyone before that, and only once a worker resolved it as a duplicate. RICR has no NAC section | [ ] |

Reviewed by: ____________  Date: __________
