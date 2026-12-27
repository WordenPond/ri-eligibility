# 07 — Federal and state eligibility reports: what is required, when, and in what form

Research for #330, as of 2026-12-23. It lists the reports a Rhode Island eligibility and
enrollment system has to produce or feed, so that the analytics work (#331–#334) is built on real
requirements. This project is independent and is not an official State product: nothing here is a
filing, and no output of this system may be sent to an agency as one.

**How to read it**
- CFR text is the eCFR version of 2026-12-21. Statutes are the U.S. Code 2024 edition (govinfo) or
  the Rhode Island General Laws as published by the General Assembly.
- `[unverified]` marks what no source read for this document confirms. §7 lists all of it.
- "Can we supply it?" compares each report with `api/app/models` on 2026-12-23. It is a reading of
  the models, not a test: #332–#334 have to prove each count.

## 1. Conclusions

1. **Five reports are built mostly from what an E&E system records:** SNAP's FNS-366B and FNS-388,
   and Medicaid's Performance Indicators, Eligibility Processing Data and T-MSIS Eligible file. The
   issue named neither the Performance Indicators nor the Eligibility Processing Data. They are the
   closest match to #332 and #333.
2. **CMS-64, CMS-37, CMS-21 and CMS-416 can't be generated here.** They report expenditures or
   services delivered, which come from claims and accounting. This system could only supply counts
   of people to them. #334 names CMS-64 as an example; it should be dropped from that list.
3. **Community engagement reporting starts with the January 2027 report month** if Rhode Island
   implements on 2027-01-01 (42 CFR 435.562; §3.1, §3.2). It adds 6 Performance Indicators and
   5 Eligibility Processing metrics.
4. **Some reported facts are not collected today:** race and ethnicity when a SNAP applicant
   doesn't answer (7 CFR 272.6(g) requires another means then), and how an application arrived (§6).
5. **Two kinds of output need different safeguards.** Counts (FNS-366B, FNS-388, the CMS monthly
   reports) hold no person-level data. T-MSIS, the MMA file, buy-in, eDRS and quality control are
   files *about people*, and each is a disclosure to audit (#331).
6. **Reports count different things under similar names.** "Overdue", "processing time" and
   "denied" differ by report (§5), so one shared metric can't feed them all.

## 2. SNAP (USDA Food and Nutrition Administration, formerly Food and Nutrition Service)

| Report | Citation | Content | Frequency and due date | Format | Can we supply it? |
|---|---|---|---|---|---|
| **FNS-366B**, Program Activity Statement | 7 CFR 272.2(a)(2), (c)(1)(ii), (e) | §2.1 | Quarterly, on the federal fiscal year. The regulation gives no day; due date `[unverified]` | Form entered in the Food Programs Reporting System (FPRS) | Applications and hearings: mostly. Fraud, disqualification and prosecution sections: no |
| **FNS-388**, State Issuance and Participation Estimates | 7 CFR 274.4(c)(2) | Statewide issuance, households and persons: current and previous month (estimated or actual), second preceding month (actual). A participating household includes one eligible for zero benefits | Monthly, by the 19th (next work day if a weekend or holiday) | FPRS | Certified households and allotments: yes. Benefits actually *issued*: no, there is no issuance system |
| **FNS-388A**, by project area | 7 CFR 274.4(c)(2)(ii) | January and July actuals by project area, with public assistance and non-assistance breakdowns | March 19 and September 19 | FPRS | No: which area a household belongs to and public assistance status need defining first |
| **FNS-46**, Issuance Reconciliation | 7 CFR 274.4(c)(1) | Issuances that don't reconcile with the master issuance file | Monthly, received within 90 days after the report month | FNS form | No (EBT issuance) |
| **FNS-366A**, Budget Projection | 7 CFR 272.2(c)(1)(i), (e) | Projected costs by quarter | Annually, by August 15 | FPRS | No (budget) |
| **SF-425** with FNS-778 | 7 CFR 277.11(c) | Program costs | Quarterly: Apr 30, Jul 30, Oct 30, Jan 30; final Dec 30 | Standard form | No (accounting) |
| **FNS-583**, E&T Program Activity | 7 CFR 273.7(c)(9)–(11) | Monthly figures: new work registrants, ABAWDs and others in components, exemptions used. Yearly: registrants on October 1; components and participants | Quarterly, within 45 days after the quarter | FNS form | Work registration is decided by `snap.work_registration`. E&T participation is not recorded |
| **ABAWD discretionary exemptions** | 7 CFR 273.24(i) | Exemptions used each month | Quarterly, as an addendum to FNS-583 | Addendum | No: use of these exemptions isn't recorded |
| **Race and ethnicity** (FNS-101) | 7 CFR 272.6(g), (h) | Household contacts by race, and how many of them are Hispanic or Latino. A contact is the person who applies or is interviewed, one per household | Yearly, for July, due at the FNS regional office by September 19, per the [form of 12-08](https://fns-prod.azureedge.us/sites/default/files/resource-files/Form%20FNS-101.pdf), the latest edition found. Yearly was still so in December 2023 ([88 FR 86563](https://www.govinfo.gov/content/pkg/FR-2023-12-14/pdf/2023-27351.pdf)); whether there is a newer edition is `[unverified]` | FNS-101 | The forms ask the applicant ([snap-application.md](../architecture/snap-application.md)). Older applications have nothing until a worker records an answer, and there is no other means yet for someone who doesn't answer (§6) |
| **FNS-209**, Status of Claims | 7 CFR 272.10(b); 273.18(m) | Claims established, collected, terminated | Balances reconcile quarterly (273.18(m)(5)); due date `[unverified]` | FNS form | No: overissuance claims aren't built |
| **Disqualified recipients** (eDRS) | 7 CFR 273.16(i) | Name, SSN, date of birth, gender, disqualification number, dates, length and locality | Received within 30 days after the disqualification took effect | FNS procedures | No. **Identifies people** |
| **Quality control cases**: FNS-380, 380-1, 245 | 7 CFR 275.21 | Findings on each sampled active and negative case | Each case within 115 days after the sample month; monthly status within 125 days | SNAPQCS (web) | Not the findings. The case record a reviewer needs: yes, from stored determinations. **Identifies people** |
| **Verification of SNAP participation** | Section 4032 of the Agricultural Act of 2014; 7 CFR 272.13, 272.14, 273.16 ([91 FR, 2026-11918](https://public-inspection.federalregister.gov/2026-11918.pdf)) | Confirms the matches against disqualified and deceased people are in place | Annually, for the fiscal year before | Email to the FNA regional office | No (a statement by the agency) |
| **Major changes** in program design | 7 CFR 272.15 | §2.2 | Notice 120 days before; then monthly data every quarter, until one year after full implementation | Report to FNS | Partly (§2.2) |

NAC, the daily upload of participants, is already built ([nac.md](../architecture/nac.md)).

### 2.1 FNS-366B, line by line

Sources: [form](https://www.fna.usda.gov/sites/default/files/media/file/fns366b-form-2023.pdf)
(edition 10/22) and
[instructions](https://www.fna.usda.gov/sites/default/files/media/file/fns366b-instructions-2023.pdf),
which FNA's [form page](https://www.fna.usda.gov/form/fns-366B) says all states must use since
federal fiscal year 2023.

| Lines | Measures | Rules that affect the count |
|---|---|---|
| 3, 4, 5 | Initial applications and recertifications: approved, denied, total; approved overdue by 1–30, 31–60, 61–90 and 91+ days | Bands count days *past the standard*: an application approved on day 43 goes in 1–30. Only **approvals** have overdue bands. Denials are only those "due to ineligibility". Withdrawals, closed cases and disaster applications are left out |
| 6a, 6b | Expedited service, initial and recertification: approved, with the same overdue bands | 6b counts only recertification applications received after the certification period ended. The standard is the seventh calendar day after filing (7 CFR 273.2(i)(3)(i)) |
| 7 | Fair hearings requested, held, upheld, reversed, overdue, withdrawn | "Overdue" is decisions made in the quarter after the time limit. No-shows count as withdrawn |
| 8, 9, 10 | Fraud investigations, administrative disqualification hearings, prosecutions; eligibility fraud and trafficking apart | Outside this system |

The form does **not** ask how many applications were *received*.

Three questions to settle before coding it:
- **"Denied due to ineligibility"** excludes denials for not finishing the process if read
  literally. Which `SNAP-*` denial codes count has to be decided code by code.
- **`HearingOutcome.MODIFIED` and `DISMISSED`** have no column. The form has only upheld, reversed
  and withdrawn (with no-shows).
- **An application decided more than once** (a later month, or a decision made again) must count
  once.

### 2.2 Major changes (7 CFR 272.15(b)(1))

Replacing the certification system or adding online applications is itself a "major change"
(272.15(a)(2)(ii)), so a State adopting a system like this one would owe these reports. For each
month:
- initial applications received; how many were subject to expedited service; **by method** (in
  person, online, telephone, mail, fax);
- initial applications approved on time and late, with expedited apart;
- initial applications denied: ineligible, or the agency could not determine eligibility;
- households due for recertification; recertification applications received, by method;
- households recertified without a break, with a break of less than a month, and that didn't reapply
  in time;
- recertification applications denied, split the same way.

They are reported separately for households with elderly members and with members with a disability
((b)(2)), and most also below State level ((b)(3)).

### 2.3 USDA's demand for participant data: do not build

USDA has asked states for person-level SNAP records for a national database. Rhode Island is a
plaintiff in *California v. USDA* (N.D. Cal., 3:25-cv-06310).
- On 2026-02-26 the court barred USDA from disallowing the plaintiff states' SNAP funding for not
  meeting its demands of November 24 and December 23
  ([order](https://oag.ca.gov/system/files/attachments/press-docs/%5B134%5D%20Order%20Granting%20in%20Part%20PI%20Motion.pdf)).
- According to the United States' complaint against Michigan (W.D. Mich., 1:26-cv-1950, filed
  2026-06-26), USDA rescinded its earlier requests on 2026-05-15 and sent a new one, and published a
  revised system of records notice on 2026-06-15 (91 FR 35948).
- What has happened since, including for Rhode Island, is `[unverified]`.

Whether to send these records is a legal decision for the State, not a reporting feature.

## 3. Medicaid and CHIP (CMS)

**General authority:** the State plan must provide for the reports the Secretary requires, in the
form required: SSA §1902(a)(6) (42 U.S.C. 1396a(a)(6)) and 42 CFR 431.16. SSA §1902(a)(75) adds
yearly enrollment counts and any data the Secretary needs to monitor enrollment and retention.

| Report | Citation | Content | Frequency and due date | Format | Can we supply it? |
|---|---|---|---|---|---|
| **Performance Indicators** (PI) | SSA §1902(a)(6), (a)(75); 42 CFR 431.16, 435.562 | §3.1 | Monthly: preliminary report by the 8th (last work day before, if a weekend), with an updated report for the month before | Entered in the State Data Information System (SDIS) | Most of indicators 5 and 7–12. Not call centers (1–3) or account transfers (6) |
| **Eligibility Processing Data** (EP) | SSA §1902(a)(4)(A), (a)(6), (a)(75), §2101(a); 42 CFR 435.562 | §3.2 | Monthly by the 8th; renewals then pending are updated once by the 15th, as of three full months after the report month (next business day if a weekend or holiday) | SDIS | Mostly (§3.2) |
| **T-MSIS Eligible file** | SSA §1903(r)(1)(F) (42 U.S.C. 1396b(r)(1)(F)); 42 CFR 433.116 | 21 record segments per person | Monthly. CMS's [2019 bulletin](https://www.medicaid.gov/federal-policy-guidance/downloads/cib031819.pdf) has May's data due June 30 | §3.3 | Partly; #50. **Identifies people** |
| **Community engagement monitoring** | 42 CFR 435.562 | Enrollment; application and renewal timeliness; outcomes; people subject to the requirement and how they met it | Set by CMS, for activity from the State's implementation date | Through PI, EP and T-MSIS | Mostly: whether it was met is a conclusion of `magi.community_engagement`; *how* (shown, mandatory or hardship exception) is only in its trace |
| **CMS-64**, Statement of Expenditures | 42 CFR 430.30(c) | Medicaid expenditures | Quarterly, within 30 days after the quarter | Medicaid Budget and Expenditure System (MBES) | No (claims and accounting) |
| **CMS-37**, budget report | 42 CFR 430.30(b) | Estimated funding needs | 45 days before each quarter | MBES | No |
| **CMS-21** and **CMS-21B** (CHIP) | 42 CFR 457.630(b), (c) | CHIP expenditures and budget | As CMS-64 and CMS-37 | CBES | No |
| **CHIP enrollment statistics** | 42 CFR 457.740 | Children enrolled at quarter end in Medicaid, separate CHIP and Medicaid expansion, by age, gender, race, ethnicity, delivery system and income (up to and over 150% FPL); a yearly unduplicated count | 30 days after each quarter; yearly count 30 days after the fiscal year | Form `[unverified]` | Partly: race and ethnicity are asked, but delivery system isn't recorded. `magi.funding` says whether coverage is CHIP-funded, but no decision runs it |
| **CHIP annual report** | 42 CFR 457.750 | Narrative and performance goals | January 1 after the fiscal year | CMS template `[unverified]` | No (narrative) |
| **CMS-416** (EPSDT) | SSA §1902(a)(43)(D) | Children under 21: eligible, screened, referred, dental, by age group and basis of eligibility | April 1 after the fiscal year | CMS form by email, or CMS makes it from T-MSIS if the State's data is good enough | Only the counts of eligible children. **Out of scope:** screenings come from claims |
| **PERM** | 42 CFR 431.970 | Claims, policies and eligibility case documentation, and access to the eligibility system for the federal contractor | By review cycle; claims quarterly. Rhode Island's cycle year `[unverified]` | As CMS asks | Case record: yes. **Identifies people** |
| **MEQC pilot** | 42 CFR 431.812–431.816 | Case-level findings: at least 400 active cases, and 200 negative cases each for Medicaid and CHIP | Plan by November 1 after the PERM year; findings by August 1 after the review period | CMS format | Drawing the sample: yes. Findings: no |
| **1115 demonstration annual report** | 42 CFR 431.428; Rhode Island STC 16.5 | §4.1 | 180 days after the demonstration year | CMS framework | Eligibility and appeals metrics: partly |

42 CFR 435.927 (redetermination data) covers only April 2023 through June 2024 and is over.

### 3.1 Performance Indicators

Sources, read 2026-12-23:
[list](https://www.medicaid.gov/medicaid/downloads/list-of-indicators-and-subindicators.pdf)
(2025-09-30),
[data dictionary](https://www.medicaid.gov/medicaid/downloads/performance-indicators-datadictionary.pdf)
(effective June 2026) and
[questions and answers](https://www.medicaid.gov/medicaid/downloads/performance-indicators-faqs.pdf)
(2025-09-30). Indicator 4 was removed.

| # | Indicator | Breakdowns |
|---|---|---|
| 1–3 | Call center volume, average wait, abandonment rate | By call center |
| 5 | Applications received | By agency, and by **channel**: online, mail, in person, phone, other |
| 6 | Electronic accounts transferred | By type of transfer |
| 7 | Renewals due in the month | MAGI, non-MAGI, CHIP |
| 8 | Total enrollment on the last day of the month | MAGI, non-MAGI; children, adults; CHIP. The only indicator CMS expects to change in the updated report, for retroactive coverage |
| 9 | People determined eligible | MAGI, non-MAGI; at application, at renewal, other. **9n–9p:** community engagement |
| 10 | People determined ineligible | Ineligibility established, or eligibility can't be established; at application, at renewal, other. **10m–10o:** community engagement |
| 11 | Applications and redeterminations pending at month end | Individuals, or a mix of individuals and households |
| 12 | Processing time at application | Median days: all, MAGI, non-MAGI, direct, transferred. MAGI counts: under 24 hours, 24 hours–7 days, 8–30, 31–45, over 45 days. Non-MAGI: under 30, 31–60, 61–90, over 90 days |

- Processing time runs from receipt to determination, **per individual**, for every final
  determination made in the month whether eligible or not (12a).
- What can't be measured is left **blank**, never entered as zero.
- The community engagement sub-indicators, for adult group applicants, begin with the month the
  requirement takes effect in the State. *Eligible:* 9n excluded; 9o showed it, or deemed by a
  mandatory exception; 9p deemed by a short-term hardship exception. *Ineligible:* 10m requirement
  not met; 10n procedural; 10o any other reason.
- Exactly 30 days for non-MAGI belongs to the first band: its title says "less than 30 days", but
  the data dictionary (June 2026) defines 12k as determinations made "within 30 days", and 12l starts
  at 31.

### 3.2 Eligibility Processing Data

Source: [specifications, version 5, June 2026](https://www.medicaid.gov/resources-for-states/downloads/ep-data-specs-v5.pdf)
(OMB 0938-1148, CMS-10398 #66). It covers Medicaid and CHIP together. Renewal counts are of
individuals, never households.

| Metric | Measures |
|---|---|
| 1–3 | Applications pending since before the unwinding period. Blank once all are done; a new system has none |
| 4 | People whose renewal was **initiated** in the month: when the State first begins the ex parte process |
| 5 | People whose renewal was due in the month, as follows: the sum of 5a to 5d. Leaves out renewals not initiated |
| 5a | Renewed; 5a(1) ex parte, 5a(2) with a renewal form |
| 5b | Determined ineligible |
| 5c | Disenrolled for procedural reasons |
| 5d | Initiated and not completed by the end of the month |
| 6 | The month in which the renewals due were initiated. The portal takes one; others go in the notes |
| 7 | Renewal backlog: initiated and due in this month or before, not completed. Cumulative |
| 8 | Medicaid fair hearings pending more than 90 days since the request |
| 9–11 | Of 5a: excluded from community engagement; showed it or deemed by a mandatory exception; deemed by a short-term hardship exception |
| 12 | Of 5b: ineligible for not meeting community engagement after a notice of noncompliance |
| 13 | Of 5c: procedural disenrollment after a notice of noncompliance |

- Someone who asks to be disenrolled, has died or has left the State during the renewal counts in
  5b, not 5c.
- A renewal due stays "pending" (5d) even though coverage goes on, which fits
  `goes_on` in [case-view.md](../architecture/case-view.md).
- Metric 8 counts hearings *pending* over 90 days, not hearings *decided* late.
- CMS sent this collection for approval again in October 2026 (ICR 202610-0938-013). Whether it was
  approved as written is `[unverified]`.

### 3.3 T-MSIS

- **Layout:** version 4, required in production by 2026-09-30, after which CMS expected to stop
  supporting earlier ones
  ([SHO #25-002](https://www.medicaid.gov/federal-policy-guidance/downloads/sho25002.pdf)).
- **Segments:** ELG00001–ELG00022 without ELG00019
  ([v4 layout](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/));
  fields are in [02 §8.4](02-federal-medicaid-medicare.md). They include ethnicity (ELG00015), race
  (ELG00016) and managed care (ELG00014), which this system doesn't collect.
- **Quality:** missing the quality targets for two months brings a warning; after two more, CMS
  asks for a corrective action plan within 30 days. Enhanced federal funding for the system is at
  stake (SHO #25-002).
- **File format** (delimiter, encoding, naming): `[unverified]`; #50 has to settle it.
- **Community engagement:** CMS is adding elements, according to a
  [July 2026 summary by Manatt for SHVS](https://shvs.org/wp-content/uploads/2026/07/SHVS-State-Reporting-Requirements-for-Work-Reporting-Requirements-Toolkit.pdf)
  (secondary source).

### 3.4 Medicare Savings Programs, dual eligibility and Extra Help

No separate statistical report on MSP or Extra Help screening was found. What is required is data
exchange about people, and it belongs to #52:

| Exchange | Citation | Content | Frequency |
|---|---|---|---|
| **State MMA file** | 42 CFR 423.910(d) | Each full-benefit dual eligible: identifiers, dual type code, income, institutional status; the current month plus retroactive changes | At least monthly, with **daily** updates since 2022-04-01 |
| **State buy-in** | 42 CFR 407.40(c)(4) | Enrollment data for premiums the State pays | Daily |
| **Extra Help decisions made by the State** | 42 CFR 423.904(b) | Cases where the State established or redetermined eligibility | "In a manner determined by CMS" |

MSP groups also appear in T-MSIS (dual code and eligibility group) and within the Performance
Indicators' non-MAGI counts.

## 4. Rhode Island

| Report | Citation | Content | Frequency and due date | To whom | Can we supply it? |
|---|---|---|---|---|---|
| **DHS monthly caseload data** | R.I. Gen. Laws [§35-17-1(e)](https://webserver.rilegislature.gov/Statutes/TITLE35/35-17/35-17-1.htm) | Caseloads and expenditures: RI Works, SSI state program, general public assistance, child care. **SNAP isn't named**, though the list is "not limited to" these | By the 15th of the following month | Caseload Estimating Conference | No: none of these programs is in this system |
| **EOHHS caseload information** | same | Caseload and expenditures for hospitals, long-term care, managed care, pharmacy and other services; separate counts for some groups of children and for RIte Share; estate recoveries | The sentence on EOHHS gives no date of its own | same | Long-term care caseload: partly. Expenditures: no |
| **Annual Medicaid overview** | R.I. Gen. Laws [§42-7.2-5(4)](https://webserver.rilegislature.gov/Statutes/TITLE42/42-7.2/42-7.2-5.htm) | Expenditures, outcomes and utilization by population, department and service | By September 15 | Governor, finance committee chairs, Caseload Estimating Conference, joint committee on health care oversight | Population counts only |
| **DHS staffing report** | FY 2026 budget, 2025-H 5076A, [Article 1 as amended](https://webserver.rilegislature.gov/BillText25/HouseText25/Article-001-SUB-A-as-amended.pdf) | Hiring and retention, and "impacts on caseload backlogs and call center wait times" | At least every 60 days | Speaker, Senate President, finance committee chairs | Backlog only |

- **The 60-day report seems to have ended.** The FY 2026 article has it. The
  [enacted FY 2027 article](https://webserver.rilegislature.gov/PublicLaws/law26/law26084-01.htm)
  (P.L. 2026, ch. 84, art. 1) doesn't. Whether DHS still files it is `[unverified]`.
- **DHS has also sent the legislature monthly RIBridges reports** on pending applications and SNAP
  timeliness ([September 2023](https://transparency.ri.gov/uhip/documents/legislative-reports/2023/September%202023%20House%20Oversight%20RI%20Bridges%20Report-FINAL-amended.pdf)).
  No statute requiring them was found, so they are a useful model and not a requirement.

### 4.1 The 1115 demonstration

Rhode Island's Comprehensive Demonstration (11-W-00242/1) is approved from 2026-01-01 through
2030-12-31 ([approval, 2025-11-28](https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-appvl-11282025.pdf)).
- STC 16.5 asks for **one annual report**, 180 days after each demonstration year. That replaces the
  90 days of 42 CFR 431.428(b), which allows the terms to set another date.
- Metrics must cover eligibility, use of services, quality, and grievances and appeals, for every
  demonstration population, including the waiver of retroactive eligibility. The State and CMS
  settle the list together; it was not found.
- CMS's changes of 2026-09-25 for P.L. 119-21 §71109
  ([letter](https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-1115-overlay-09252026.pdf)),
  which the State accepted on 2026-10-22, leave these reporting terms as they were.

## 5. Similar names, different measures

| Term | FNS-366B | Performance Indicators | Eligibility Processing |
|---|---|---|---|
| Unit | Application | Individual (indicator 11 may mix in households) | Individual |
| Late | Approved after the standard, in bands of days *past* it | No "late" count: bands of *total* days | Renewals due and not completed; hearings pending over 90 days |
| Denied for lack of information | Not "due to ineligibility" if read literally | "Eligibility cannot be established" (10c) | "Procedural reasons" (5c) |
| Period | Federal fiscal quarter | Calendar month, plus an updated report | Calendar month, plus an update three months later |

The legal time limits are separate from both. For Medicaid they are 45 days, or 90 for a disability
(42 CFR 435.912(c)(3)), with exceptions the reports don't allow for (435.912(e)). #333 should
measure against the limits; #332 and #334 should follow each report's definition.

## 6. What this system doesn't collect or record

| Missing fact | Needed by | Note |
|---|---|---|
| **Race and ethnicity** | 7 CFR 272.6(g), (h); 42 CFR 457.740; T-MSIS ELG00015–16 | The application for several programs asks each person, and SNAP's own form the applicant, with what 272.6(g) has it say ([snap-application.md](../architecture/snap-application.md)). Still missing: the State needs another way to get the data when someone doesn't answer, and it can't be by observation. A requirement of intake, not only of reporting |
| **How an application arrived** | PI 5c–5g; 7 CFR 272.15(b)(1)(iii), (xii) | Only hearing requests have a channel now |
| When a renewal was initiated | EP 4 to 7 | Recorded since #365: the first electronic check for the renewal, or its first decision ([renewal.md](../architecture/renewal.md#when-a-renewal-is-initiated)) |
| **Withdrawn applications** | Left out of FNS-366B | An application's only status is `submitted`, so a withdrawal can't be told from one still waiting |
| **CHIP funding** | 42 CFR 457.740; PI 7–10 | The rule exists (`magi.funding`, #97), but no decision runs it |
| Managed care plan | 42 CFR 457.740; T-MSIS ELG00014 | Outside the present scope |
| Benefits issued, claims, fraud, E&T, call centers | FNS-388, 209, 366B lines 8–10, 583; PI 1–3 | Other systems |

**Decisions made in DEMO MODE never count.** Every determination that used an unreviewed figure is
marked (`Determination.demo`), so a real report has to leave it out. While the content is
unreviewed, a correct report is therefore blank or zero
([demo-mode.md](../architecture/demo-mode.md)).

## 7. Not confirmed

| Question | Where to look |
|---|---|
| FNS-366B's due date after each quarter | FNA regional office or FPRS. Not in 7 CFR 272.2(e), the instructions or the revision guide |
| Whether an FNS-101 newer than 12-08 is in use, and when it will take the categories of OMB's 2024 standard | FNA civil rights guidance |
| FNS-209 due date | FNS-209 instructions |
| FNS-366B's OMB number: the form says 0584-0594, and the June 2026 notice lists it under 0584-0083 while saying it is submitted under 0594 | [2026-11918](https://public-inspection.federalregister.gov/2026-11918.pdf) |
| How the yearly report under SSA §1902(a)(75) is submitted, or whether PI and T-MSIS satisfy it | CMS |
| Approval of the EP and PI community engagement metrics | reginfo.gov, OMB 0938-1148 |
| Whether Rhode Island starts community engagement on 2027-01-01 or later: it asked CMS for a delay (#59) | EOHHS |
| T-MSIS file format; CHIP statistics form; Rhode Island's PERM cycle year | CMS |
| Present state of the SNAP data litigation | Court dockets |

**Not looked at in depth**, because they concern services, providers or plans: HCBS waiver reports
(42 CFR 441.302, 441.311), managed care reports (438.66, 438.364), Patient Access API usage
(431.60(f)) and the quality Core Sets.

## 8. What this means for the analytics issues

- **#331 (ADR):** separate counts from person-level files, and give every person-level file the
  audit treatment of a disclosure. A submitted report has to stay reproducible: CMS asks for an
  updated report beside the first one, so "as of" matters. Determinations and segments already keep
  recorded time.
- **#332 (caseload and performance):** build to PI 5, 7–12 and FNS-366B lines 3–6.
- **#333 (compliance):** build to EP 4–8 and FNS-366B line 7, plus the legal limits.
- **#334 (submissions):** start with FNS-366B lines 3–7, PI and EP. PI and EP are typed into a
  portal, so the useful output is a worksheet with the portal's own numbering. No file format to
  upload was found for them. Leave out CMS-64. T-MSIS stays in #50 and the MMA and buy-in files in
  #52.
