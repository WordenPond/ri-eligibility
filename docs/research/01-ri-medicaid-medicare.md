# Rhode Island Medicaid and Medicare-Related Eligibility: State-Specific Requirements (research as of 2026-12-11)

Scope: what Rhode Island has chosen or configured on top of federal Medicaid, CHIP and MSP rules, and where it is documented. The federal CFR/CMS baseline and SNAP are covered by other researchers.

Conventions:
- Every claim carries a source URL.
- **[unverified – from memory]** marks things I could not confirm from a source in this session.
- **[discrepancy]** marks places where two primary sources disagree.
- RI state websites (eohhs.ri.gov, staycovered.ri.gov, governor.ri.gov) return HTTP 403 to automated fetchers that do not send a browser User-Agent. They load fine with a standard browser UA. medicaid.gov PDFs are reachable but are often scanned images, and some are larger than 10 MB.

---

## 1. Summary (key findings)

1. **The regulations are well structured and machine-addressable.** RI Medicaid eligibility rules are in Title 210 (EOHHS) of the RI Code of Regulations on rules.sos.ri.gov:
   - Ch. 10: general provisions, non-financial eligibility and appeals.
   - Ch. 30: MAGI "Medicaid Affordable Care Coverage" (MACC) groups.
   - Ch. 40: "Integrated Health Care Coverage" (IHCC) for elders and adults with disabilities (EAD), MSP, Sherlock and Ticket to Work.
   - Ch. 50: LTSS, HCBS, Katie Beckett and post-eligibility treatment of income (PETI).
   - Each part has a stable URL of the form `https://rules.sos.ri.gov/regulations/Part/210-CC-SS-P`.
2. **MAGI thresholds (210-RICR-30-00-1, eff. 08/17/2025)** are listed below. The 5-point disregard is shown separately.

   | MACC group | Limit | With 5% disregard |
   |---|---|---|
   | §1931 parents | 116% | 121% |
   | Other parents/caretakers | 133% | 138% |
   | Pregnant | 253% | 258% |
   | Children | 261% | 266% |
   | Expansion adults | 133% | 138% |

   - A 2025 amendment *corrected* the parent/caretaker limit down from an unauthorized 136% (141%). CMS approved it in SPA RI-26-0001, effective 1/1/2026.
3. **RI raised its Medicare Savings Program (MSP) income limits through income disregards.** RI calls the MSPs the "Medicare Premium Payment Program" (MPPP).
   - QMB: effective 125% FPL (was 100%). QI: effective 168% FPL (was 135%).
   - Mandated by the FY2026 state budget. SPA RI-26-0003 is effective 2/1/2026; the rule was amended effective 10/21/2026.
   - SLMB stays at 100–120%.
   - The MSP asset test is **not** eliminated: the resource limit equals the federal LIS figure, $9,950 individual / $14,910 couple in 2026.
4. **RI has a medically needy (MN) program** for both community and LTSS.
   - Monthly MN income limit (MNIL), 2026: $1,200 for 1 person, $1,242 for 2.
   - Community spend-down uses a 6-month budget period. LTSS spend-down uses a 1-month period.
   - **RI does not use Miller trusts / QITs.** Applicants with income above 300% of the SSI Federal Benefit Rate (FBR) go through the LTSS MN pathway, with spend-down against private-pay rates.
5. **Asset limits rise on 1 Jan 2027.** The FY2027 enacted budget (Article 8) raises the resource limit for Community Medicaid (EAD), most LTSS and MN from $4,000/$6,000 to **$8,000 / $12,000**. This needs a SPA and rule changes, which are pending.
6. **2026 spousal impoverishment and other LTSS figures (EOHHS Transmittal 26-01):**

   | Item | 2026 value |
   |---|---|
   | Minimum community spouse resource allowance (CSRA) | $32,532 |
   | Maximum CSRA | $162,660 |
   | Minimum monthly maintenance needs allowance (MMNA) (eff. 7/1/26) | $2,705.00 |
   | Maximum MMNA | $4,066.50 |
   | Community spouse housing allowance | $811.50 |
   | Home equity limit (federal minimum) | $752,000 |
   | Nursing facility personal needs allowance (PNA) | $75 ($30 federal + $45 state) |
   | Average nursing facility private-pay rate (transfer-penalty divisor) | $12,106/month |

7. **1115 waiver.** The RI Comprehensive Demonstration (11-W-00242/1) was renewed Jan 1 2026 – Dec 31 2030 (CMS letter 11/28/2025).
   - It **waives retroactive eligibility** for MAGI adults and parents. The waiver does not apply to pregnant women, infants (1902(l)(4)(A)) or ABD.
   - It covers 217-like HCBS groups (Budget Populations 11–13), including medically needy HCBS.
   - It funds limited-benefit HCBS groups: elders at or below 250% FPL, adults with disabilities at or below 400% FBR, and adults with Alzheimer's at or below 250% FPL.
   - It also covers extended family planning at or below 253% FPL and RIte Share premium assistance.
8. **H.R. 1 (CMS calls it the "Working Families Tax Cut" law) implementation in RI:**
   - **Non-citizen restrictions** took effect 10/1/2026, with ~3,563 people affected. The rule was amended (210-RICR-10-00-3, eff. 12/03/2026). Children under 19 and pregnant/postpartum people remain covered.
   - **6-month renewals for expansion adults** start in 2027. The first cohort is the 3/31/27 renewals, with notices around 2/1/27.
   - **Retroactive coverage drops to 2 months** in 2027 for the groups that still have it.
   - **Expansion-adult cost sharing** starts 10/2028.
   - **Work requirements.** On **Dec 10, 2026** RI opted into CMS's hold-harmless period and asked CMS to delay work requirements to **April 1, 2027**, with hold-harmless until **July 1, 2027**. CMS approval is pending.
   - About 109,333 expansion adults were enrolled in FY25. The state projects roughly 24,000–33,000 people at risk across the different estimates.
9. **System: RIBridges (formerly UHIP).**
   - It is the integrated eligibility system (IES) for Medicaid, SNAP, TANF, CCAP and HealthSource RI. Deloitte built and runs it.
   - It went live in 2016 with a widely reported failed rollout and was CMS-certified on **July 20, 2022**.
   - The **2024 breach** (credentials obtained July 2024, data exfiltrated Nov 11–28, 2024) affected **644,401** people. RI recovered $12M from Deloitte in settlements.
   - On **Dec 10, 2026, Deloitte said it will exit RIBridges** once a new vendor takes over. The state is starting a re-procurement. Deloitte's contract runs to June (2027) and totals about $269M since 2021.
   - RI publishes UHIP APDs publicly at transparency.ri.gov/uhip.

---

## 2. Regulatory map (Title 210, RICR) with URLs

| Citation | Title | Effective (current version) | URL |
|---|---|---|---|
| 210-RICR-10-00-1 | Overview of RI Medicaid and CHIP | n/a | https://rules.sos.ri.gov/regulations/Part/210-10-00-1 |
| 210-RICR-10-00-3 | Medicaid/CHIP Non-Financial General Eligibility (citizenship/immigration, residency, SSN, incarceration, cooperation) | 12/03/2026 (H.R.1 §71109 alignment) | https://rules.sos.ri.gov/regulations/Part/210-10-00-3 |
| 210-RICR-10-00-4 | Liens and Recovery (estate recovery) | n/a | https://rules.sos.ri.gov/regulations/Part/210-10-00-4 |
| 210-RICR-10-05-2 | Appeals Process and Procedures for EOHHS Agencies and Programs | n/a (active) | https://rules.sos.ri.gov/regulations/Part/210-10-05-2 |
| 210-RICR-30-00-1 | MACC Groups Overview and Eligibility Pathways | 08/17/2025 | https://rules.sos.ri.gov/regulations/Part/210-30-00-1 |
| 210-RICR-30-00-3 | Medicaid Application and Renewal Processes (MAGI) | 08/28/2025 | https://rules.sos.ri.gov/regulations/Part/210-30-00-3 |
| 210-RICR-30-00-4 | Hospital Presumptive Eligibility | n/a | https://rules.sos.ri.gov/regulations/Part/210-30-00-4 |
| 210-RICR-30-00-5 | MAGI Financial Eligibility Determinations and Verification | 08/28/2025 | https://rules.sos.ri.gov/regulations/Part/210-30-00-5 |
| 210-RICR-30-05-2 | Medicaid Managed Care Delivery Options (RIte Care, Rhody Health Partners) | n/a | https://rules.sos.ri.gov/Regulations/Part/210-30-05-2 |
| 210-RICR-30-05-3 | RIte Share Premium Assistance | 2025 amendment | https://rules.sos.ri.gov/regulations/part/210-30-05-3 |
| 210-RICR-30-10-1 | RI Affordable Health Care Coverage Assistance Program (Marketplace subsidy, parents 133–175% FPL) | n/a | referenced in 30-00-1 §1.6(A)(1)(c) |
| 210-RICR-40-00-1 | Overview of Medicaid Integrated Care Coverage (IHCC) | 01/02/2025 | https://rules.sos.ri.gov/regulations/Part/210-40-00-1 |
| 210-RICR-40-00-2 | Application and Renewal Process for IHCC Groups | 01/02/2025 | https://rules.sos.ri.gov/regulations/Part/210-40-00-2 |
| 210-RICR-40-00-3 | IHCC SSI Financial Eligibility Determinations (resource table, MNIL table, exclusions) | MNIL table dated Jan 2026 | https://rules.sos.ri.gov/regulations/Part/210-40-00-3 |
| 210-RICR-40-05-1 | Community Medicaid for EAD (incl. MPPP/MSP, BCCTP, emergency Medicaid) | 10/21/2026 | https://rules.sos.ri.gov/regulations/Part/210-40-05-1 |
| 210-RICR-40-05-2 | Community Medicaid: Medically Needy | 03/30/2022 | https://rules.sos.ri.gov/regulations/Part/210-40-05-2 |
| 210-RICR-40-05-3 | Retroactive Coverage | n/a | https://rules.sos.ri.gov/regulations/Part/210-40-05-3 |
| 210-RICR-40-10-1 | EAD Managed Care / Integrated Care (incl. PACE) | n/a | https://rules.sos.ri.gov/Regulations/part/210-40-10-1 |
| 210-RICR-40-15-1 | Sherlock Plan and Ticket to Work Plan | 01/02/2025 | https://rules.sos.ri.gov/regulations/Part/210-40-15-1 |
| 210-RICR-50-00-1 | LTSS Overview and Eligibility Pathways | 12/29/2022 | https://rules.sos.ri.gov/regulations/Part/210-50-00-1 |
| 210-RICR-50-00-2 | LTSS Medically Needy Pathway | 12/28/2023 | https://rules.sos.ri.gov/regulations/Part/210-50-00-2 |
| 210-RICR-50-00-4 | LTSS Application and Renewal | n/a | https://rules.sos.ri.gov/regulations/Part/210-50-00-4 |
| 210-RICR-50-00-5 | LTSS Functional/Clinical Eligibility | n/a | https://rules.sos.ri.gov/regulations/Part/210-50-00-5 |
| 210-RICR-50-00-6 | LTSS Financial Eligibility (transfers, annuities, trusts) | 07/27/2026 | https://rules.sos.ri.gov/regulations/Part/210-50-00-6 |
| 210-RICR-50-00-8 | LTSS Post-Eligibility Treatment of Income (PETI) | 11/22/2023 | https://rules.sos.ri.gov/regulations/Part/210-50-00-8 |
| 210-RICR-50-10-1 | HCBS | 01/30/2025 | https://rules.sos.ri.gov/regulations/Part/210-50-10-1 |
| 210-RICR-50-10-2 | Self-Directed Care | n/a | https://rules.sos.ri.gov/regulations/Part/210-50-10-2 |
| 210-RICR-50-10-3 | Katie Beckett | 10/01/2024 | https://rules.sos.ri.gov/regulations/Part/210-50-10-3 |
| 218-RICR-20-00-5 | State Supplementary Payment (SSP), DHS | n/a | cited in 40-05-1 |

Chapter and subchapter index pages:
- https://rules.sos.ri.gov/Organizations/chapter/210-30
- https://rules.sos.ri.gov/Organizations/chapter/210-40
- https://rules.sos.ri.gov/Organizations/chapter/210-50
- https://rules.sos.ri.gov/Organizations/chapter/210-10

Legacy numbering: older "Medicaid Code of Administrative Rules" sections still appear as `210-XXX-XX-nnnn` pages. Examples:
- §1301 MACC groups: https://rules.sos.ri.gov/regulations/part/210-XXX-XX-7565
- §1308 Verification: https://rules.sos.ri.gov/regulations/part/210-XXX-XX-7570

These are superseded and useful only for history.

---

## 3. Coverage groups table (2026)

FPL percentages are the limits before the 5-point disregard; the parenthetical figure includes it. Dollar amounts are 2026 values.

| Group | Citation | Income standard | Resource test | Notes |
|---|---|---|---|---|
| §1931 parents/caretakers | 210-RICR-30-00-1 §1.6(B) | 116% FPL (121%) | None | Not subject to work requirements. CCF notes most low-income parents are in §1931 (https://ccf.georgetown.edu/feature/tracking-rhode-island-implementation-of-hr-1-medicaid-work-reporting-requirements/). |
| Other parents/caretakers | 30-00-1 §1.6(B); SPA RI-26-0001 | 133% FPL (138%) | None | Reduced from 136% (141%), which had been implemented "without authority" (30-00-1 purpose statement). CMS approved RI-26-0001 on 3/20/2026, eff. 1/1/2026 (https://www.medicaid.gov/medicaid/spa/downloads/RI-26-0001.pdf). |
| Parents 133–175% FPL: state Marketplace subsidy | 30-00-1 §1.6(A)(1)(c); 210-RICR-30-10-1; 1115 Expenditure Authority 4 | >133% to 175% FPL | n/a | Not Medicaid. A state-funded, 1115-matched subsidy of up to 50% of the net QHP premium (1115 STCs: https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-appvl-11282025.pdf). |
| Pregnant people | 30-00-1 §1.6(A)(2), (B) | Medicaid under 190% FPL, or under 253% FPL if they have third-party coverage. CHIP 190–253% FPL if uninsured. Overall ceiling 253% (258%) | None | Unborn-child CHIP option for those not meeting immigration rules. 12-month postpartum (CHIP SPAs RI-22-0025/0026; https://www.medicaid.gov/CHIP/Downloads/RI-26-0004-CHIP-SPA.pdf). 1115 Budget Pops 6a/6b cover 190–253% (1115 approval). |
| Children <19 (RIte Care) | 30-00-1 §1.6(B) | 261% FPL (266%) | None | 12-month continuous eligibility (30-00-3 §3.2.1; 30-00-5 §5.13.C). CHIP is a Medicaid expansion; NASHP lists ages 6–18 at 109–261% [secondary]. CHIP premiums eliminated 7/1/2014 (RI CHIP state plan §1.4 in RI-26-0004). |
| State-funded children (immigrants not federally eligible) | 210-RICR-10-00-3 §3.7; R.I. Gen. Laws §42-12.3 | Same as children | None | "Cover All Kids". No SSN or immigration requirement. The FCAG suggested extending it to people over 21 as an option (https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2025-11/FCAG%20Report%20-%20Summary%20by%20Policy%20%26%20Options.pdf). |
| ACA expansion adults 19–64 | 30-00-1 §1.6(B) | 133% FPL (138%) | None | No retroactive coverage (1115 waiver). Subject to H.R.1 work requirements and 6-month renewals in 2027. 109,333 enrolled in FY25 (https://staycovered.ri.gov/sites/g/files/xkgbur951/files/2026-08/HR%201%20Webinar%20Slides_August%202026.pdf). |
| EAD (low-income elders/adults with disabilities, SSI methodology) | 210-RICR-40-00-1; 40-05-1 §1.6.2; 40-00-3 §3.2.8 | ≤100% FPL | $4,000 / $6,000 (rises to $8,000 / $12,000 on 1/1/2027) | Settled (#53): the statute (R.I. Gen. Laws 40-8.5-1), SPA RI-19-0002 and 40-00-3 §3.2.8(A)(5) all say $4,000/$6,000. Senate Fiscal's "$2,000/$3,000 for non-LTSS elderly and adults with disabilities" (https://www.rilegislature.gov/sfiscal/Budget%20Analyses/FY2027%20Articles%20Budget%20as%20Enacted%20SFO.pdf) matches §40-8-3's medically-needy-only figure, which no rule applies. |
| SSI recipients | 40-05-1 §1.4 | SSA determination (FBR $994 / $1,491 couple in 2026) | $2,000 / $3,000 | Automatic. FBR from Transmittal 26-01 (https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2026-06/CY2026%20SSI%20%2B%20Spousal%20Impoverishment%20%2B%20MPPP%20Updates_Final.pdf). |
| SSP recipients | 40-05-1; 218-RICR-20-00-5 | SSP standards in SPA RI-26-0001 (Optional State Supplement unit) | $2,000/$3,000 (SSA-determined); $4,000/$6,000 (State-determined) | 40-00-3 resource table. Dollar SSP amounts were not extracted. |
| SSI-protected (Pickle, DAC, widow(er)s, 1619(a)/(b), 12/73 SSP) | 40-05-1 §1.4 | Per federal rules | Per pathway | RI lists all of these groups and their responsible agency (EOHHS or SSA). |
| Medically needy, community | 40-05-2; 40-00-3 §3.2.8(A)(8); SPA RI-26-0001 | MNIL/month (HH 1–10): $1,200; $1,242; $1,525; $1,750; $1,967; $2,192; $2,408; $2,633; $2,850; $3,075; +$217 each additional | $4,000 / $6,000 (→ $8,000 / $12,000 on 1/1/27). No resource test for MACC MN | 6-month spend-down period. Expenses deducted in order: health insurance → non-Medicaid → excess Medicaid → covered Medicaid → institutional. **Odd**: 40-05-2 §2.1/2.3 also states FPL-based standards (EAD 100%, children 266%, pregnant 258%, parents 138%); see open question 3 and [family-medically-needy.md](../architecture/family-medically-needy.md). |
| MPPP – QMB | 40-05-1 §1.7.2(A)(1); SPA RI-26-0003 | ≤100% FPL, **effective ≤125% via disregard** | Federal LIS level: $9,950 / $14,910 (2026) | Disregard effective 2/1/2026 per SPA (approved 4/13/2026). Rule eff. 10/21/2026. No retroactive coverage. Title II COLA disregarded until the month after new FPL is published. https://www.medicaid.gov/medicaid/spa/downloads/RI-26-0003.pdf |
| MPPP – SLMB | 40-05-1 §1.7.2(A)(2) | >100% to <120% FPL | Same | Unchanged. Note the QMB disregard now overlaps the whole SLMB band, so SLMB-range incomes up to 125% qualify as QMB. |
| MPPP – QI | 40-05-1 §1.7.2(A)(3); SPA RI-26-0003 | <135% FPL, **effective ≤168% via disregard** | Same | Depends on federal QI allotment. Coverage runs through Dec 31 of the year. Retroactive coverage may apply. |
| MPPP – QDWI | 40-05-1 §1.7.2(A)(4) | ≤200% FPL | $4,000 / $6,000 | Part A premium only. |
| Breast & Cervical Cancer | 40-05-1 §1.8.2 | ≤250% FPL | None | DOH screening. |
| Sherlock Plan (working disabled, **65+**) | 210-RICR-40-15-1 §1.9 | Earned net ≤250% FPL | $10,000 / $20,000. Retirement, medical savings and independence accounts excluded | Premiums $0 / $61 / $77 / $92 by FPL band (<150 / 150–185 / 185–200 / 200–250). Ends after 90 days unpaid. 4-month job-loss grace. |
| Ticket to Work Plan (working disabled 16–64) | 40-15-1 §1.10 | **No income limit** | **No resource limit** | Premiums scale from $0 (<150%) to $370 (>900% FPL). Renamed from Sherlock for under-65s in the 01/02/2025 amendment. Not the SSA Ticket to Work program. |
| Emergency Medicaid | 40-05-1 §1.8.4; 10-00-3 | Per group | None under 65 | Unaffected by §71109 (webinar slides). |
| Refugee Medical Assistance | 40-00-1 | MN pathway ≤200% FPL | None | |
| Katie Beckett (TEFRA) | 210-RICR-50-10-3; 50-00-1 §1.9(A)(4) | Child's own income ≤ FBR (parental deeming waived) | Child's resources ≤ $4,000 | Under 19. Hospital, NF or ICF/ID level of care. Cost-effectiveness test. 12-month CE (eff. 10/1/2024). Retroactive coverage available (https://staycovered.ri.gov/updates-news/medicaid-updates/changes-retroactive-medicaid-coverage-past-medical-bills). |
| LTSS – SSI pathway | 50-00-1 §1.9(A)(1) | SSI | $2,000 | 90-day retroactive coverage (→ 2 months in 2027). |
| LTSS – special income / 217-like HCBS | 50-00-1 §1.9(A)(2)(a)(3), (A)(3); 1115 BP 11/12 | ≤300% SSI FBR (≈$2,982/mo in 2026, computed from FBR $994) | $4,000 (→ $8,000) | Only for "high" or "highest" need. |
| LTSS – medically needy (no Miller trust) | 50-00-2 | Income > 300% FBR: spend down against private-pay rates. NF $10,190/mo; ICF/I-DD $22,350; long-term hospital $55,500 (50-00-2 §2.7, 12/28/2023) | $4,000 (→ $8,000) | 1-month budget period. If the spend-down is not met in the application month or the next, the person is assessed for community MN. 1115 BP 13 covers MN HCBS. Same measure (#54): 50-00-6 uses the April 2026 average NF private-pay rate of $12,106/mo for transfer penalties (from 2026-07-27); 50-00-2 still lists $10,190 (2023). The later, higher figure is used for the MN test because it favors the applicant. |
| LTSS – MACC adults 19–64 | 50-00-1 §1.9(A)(2)(a)(1) | 133% FPL | None | No retroactive coverage. |
| Expedited HCBS | 50-00-1 §1.10 | n/a | n/a | Up to 90 days: ≤20 hrs/week personal care or homemaker, ≤3 days/week adult day. No PETI. |
| 1115 limited-benefit HCBS: elders 65+ at risk (BP 10) | 1115 EA 1(d) | ≤250% FPL | n/a | Not minimum essential coverage (MEC). Probably the DEA/Office of Healthy Aging co-pay program **[unverified – from memory]**. |
| 1115 adults w/ disabilities at risk (BP 15) | 1115 EA 1(f) | ≤400% FBR | Above Medicaid limits allowed | Not MEC. |
| 1115 Alzheimer's adults 19–64 (BP 20) | 1115 EA 1(h) | ≤250% FPL | n/a | Not MEC. |
| 1115 SED/I-DD children (BP 14); Youth at risk (BP 17) | 1115 EA 1(e), (g) | BP 17: ≤300% SSI | n/a | Not MEC. |
| Extended Family Planning (BP 5) | 1115 EA 1(a) | ≤253% FPL, after 12-month postpartum ends | n/a | Not MEC. Auto-enrolled at redetermination. |
| PACE | 210-RICR-40-10-1 §1.13; 50-10-1 §1.4 | LTSS financial rules | LTSS | Age 55+, high or highest level of care. Centers in Providence, Woonsocket and Westerly (https://eohhs.ri.gov/consumer/older-adults/healthcare-older-adults; https://regulations.justia.com/states/rhode-island/title-210/chapter-40/subchapter-10/part-1/section-210-ricr-40-10-1-13). 1115 BPs 11–13 include "PACE-like" participants. |
| Duals: integrated plans | EOHHS MMP transition | n/a | n/a | Neighborhood INTEGRITY (MMP, Financial Alignment Initiative demo) ended 12/31/2025. Replaced 1/1/2026 by **Neighborhood INTEGRITY for Duals (FIDE-SNP)** for full duals and **Neighborhood Dual CONNECT (coordination-only D-SNP)** for partial duals (https://eohhs.ri.gov/mmp-transition-plan; https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2025-08/MMP%20to%20FIDE%20SNP%20FAQs_8.7.25%20English.pdf; https://www.nhpri.org/integrityduals/). |

### 3a. 2026 SSI-methodology and LTSS financial figures

Source: EOHHS Medicaid Policy Transmittal 26-01, issued 6/5/2026, effective 7/1/2026, supersedes 25-04. Values take effect Jan 1 unless noted. https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2026-06/CY2026%20SSI%20%2B%20Spousal%20Impoverishment%20%2B%20MPPP%20Updates_Final.pdf

| Standard | 2025 | 2026 |
|---|---|---|
| SSI FBR (individual / couple) | $967 / $1,450 | $994 / $1,491 |
| Student earned income exclusion | $2,350 | $2,410 |
| Minimum MMNA | $2,643.75 (7/1/25) | $2,705.00 (7/1/26) |
| Maximum MMNA | $3,948.00 | $4,066.50 |
| Community spouse housing allowance | $793.13 (7/1/25) | $811.50 (7/1/26) |
| Minimum CSRA | $31,584 | $32,532 |
| Maximum CSRA | $157,920 | $162,660 |
| Home equity limit (RI uses the federal minimum) | $730,000 | $752,000 |
| MPPP resource limit (individual / couple) | $9,660 / $14,470 | $9,950 / $14,910 |

Other SSI-methodology and LTSS rules:
- **Personal needs allowance**, 50-00-8 §8.6:
  - Nursing facility: $75/month ($30 federal + $45 state-only, eff. 7/1/23). Certain veterans receive a $90 VA pension instead.
  - HCBS maintenance allowance: 300% FBR.
  - State-only community personal needs allowances: $39.92 / $79.36 (own home, individual / couple), $51.92 / $97.30 (household of another).
  - Medicaid-certified assisted living: $120. Category D: $55.
  - Institutional home maintenance allowance: up to 100% FPL for 6 months.
- **Family allowance:** one-third of the minimum MMNA per dependent, minus the dependent's income (§8.6(D)).
- **Transfers:** 60-month look-back. Divisor is the average NF private-pay rate, **$12,106/month ($398/day) as of April 2026** (50-00-6 §6.6.1(D)(2), eff. 07/27/2026). The 7/27/2026 amendment also removed a $15,000 pooled-trust cap.
- **Community Medicaid home exclusion:** the home is excluded regardless of value for EAD/MN community cases. The equity cap applies only to LTSS. A spouse or child in the home excludes it entirely (40-00-3 §3.6.5; 50-00-6 §6.5.3).
- **Other exclusions** (40-00-3 §3.6.5):
  - One vehicle excluded. Equity above $4,500 counts on other vehicles.
  - Burial funds: $1,500 individual, $3,000 couple, $4,000 MN. Irrevocable burial contracts up to $15,000.
  - Life insurance: cash value excluded if total face value is ≤ $4,000.

---

## 4. Procedural rules (application, verification, renewal, notices, appeals)

### 4.1 Application
- **MAGI channels:** online consumer portal (HealthyRhode), phone, in person, paper, and navigators/assisters.
  - Determination within **30 days** of a complete application.
  - Application accounts stay open **90 days**.
  - Reasonable-opportunity period for immigration status: up to **90 days**.
  - Source: 210-RICR-30-00-3 §3.1.5(A)(2)(b), (A)(4) (complete once all questions are answered), §3.1.8(B), https://rules.sos.ri.gov/regulations/Part/210-30-00-3
- **Non-MAGI/IHCC channels:** online (EOHHS, DHS or HSRI sites), DHS field-office kiosks, mail, fax, email or in person.
  - Identity proofing at account creation.
  - Timeliness, from a *complete* application (all information requested has been received, §2.6(A)(5)): **30 days** for elders, **90 days** for adults with disabilities. LTSS: 90 days. The table (§2.6(A)(9)) names no Medicare Savings Program.
  - Source: 210-RICR-40-00-2 §2.4–2.6.9, https://rules.sos.ri.gov/regulations/Part/210-40-00-2
- **Paper forms:** LTSS and Medicare/SSI applicants use a separate **DHS-2** application rather than the HealthSource RI/MAGI single streamlined application (https://eohhs.ri.gov/consumer/healthcare).
- **Hospital presumptive eligibility:** 210-RICR-30-00-4.
- **Retroactive coverage today:**
  - Available only for most people with disabilities, adults 65+, most LTSS (including Katie Beckett), pregnant people and infants under 1.
  - Not available for MAGI adults, parents or older children. This comes from the 1115 waiver of §1902(a)(34).
  - Sources: https://staycovered.ri.gov/updates-news/medicaid-updates/changes-retroactive-medicaid-coverage-past-medical-bills; 1115 approval, Waiver #4.

### 4.2 Verification (MAGI)
- **Reasonable compatibility threshold: 10%** (30-00-5 §5.9, https://rules.sos.ri.gov/regulations/Part/210-30-00-5).
- **Self-attestation accepted** for residency, household composition, pregnancy and caretaker status. Income must be verified electronically (§5.8).
- **Data sources:**
  - Federal Data Services Hub: IRS, SSA, DHS/SAVE, VA, and others.
  - State sources: DLT, SWICA, UI, Revenue, DMV, DHS.
  - Commercial wage data. RI implemented **The Work Number** (EOHHS initiative page https://eohhs.ri.gov/initiatives/work-number; 2023 IAPD-U lists the Work Number interface as DDI scope). 30-00-3 was amended 08/28/2025 to reflect commercial data sources.
- **Reasonable explanations** accepted for income discrepancies: an enumerated list in §5.10.B (job loss, seasonal work, domestic violence, and others). Documentation window is 30 days.
- **Post-eligibility checks** (§5.13): incarceration, death and UI monthly; wages about every 90 days. Beneficiaries get 10 days to respond to discrepancy notices.
- **Immigration verification** uses SAVE, Verify Lawful Presence (VLP) and SVES at application only, not at renewal unless status changes (10-00-3 §3.7).
- **Non-MAGI:** self-attestation starts the process, then electronic data matches. Documents may be required for income, resources and disability (40-00-2 §2.6).

### 4.3 Renewal

- **MAGI:**
  - Every 12 months, with passive ex parte renewal where possible. Otherwise a "modified passive renewal" asks for documents.
  - Initial renewal notice goes out at least **60 days** before the renewal date. Final notice at least **15 days** before termination.
  - **90-day reconsideration/reinstatement** after procedural termination.
  - Changes must be reported within 10 days.
  - Source: 30-00-3 §3.2.
  - **§3.2.2 still says 12 months for all MACC group members, unamended, confirmed as of 2026-12-17** — this is now stale for expansion adults; see the 6-month renewal correction below. Do not cite §3.2.2 for an expansion adult's renewal cycle.
- **IHCC:**
  - Every 12 months; passive where possible, otherwise a pre-populated form.
  - Renewal notice at least 30 days ahead. Outcome notice at least 10 days ahead. 90-day reconsideration.
  - Ex parte review of other pathways before any termination.
  - Source: 40-00-2 §2.8.2.3, §2.9. §2.9.1(B) names "special MPPP renewal provisions" without detail; the MSP-specific text lives in 40-05-1 (see below) — not confirmed whether 40-05-1 is 40-00-2's complete cross-reference.
- **Katie Beckett:** financial review annually; clinical review annually or on change (50-10-3 §3.5).
- **MSP / MPPP (40-05-1), researched further 2026-12-17 for #45:**
  - QMB: "renewable in twelve (12) month periods" (§1.7.2(A)(1)(c)) — the IHCC 12-month cycle.
  - QI: renews to **Dec 31 of the year**, not a rolling 12 months (§1.7.2(A)(3)(b)).
  - QDWI: renews after one year (§1.7.2(A)(4)(b)).
  - **No deemed renewal from LIS/Extra Help status.** The LIS linkage is at *application* only (§1.7.3(A)(2): an SSA Extra Help application starts an MPPP application via data transmit); no automatic-renewal-by-LIS-status language was found. The §7.7 CMS delay of "MSP auto-enrollment provisions" is a separate streamlining matter and does not change this renewal cycle.
- **LTSS (210-RICR-50-00-4, -5, -6, -8), researched further 2026-12-17 for #45:**
  - Financial and general eligibility: **at least annually** (§4.11(A), citing 42 CFR 435.916(b) directly). Same 30-day renewal notice / 10-day outcome notice / 90-day reconsideration as IHCC, via 40-00-2.
  - Level-of-care (clinical/functional) redetermination is **not** uniformly annual (§4.11(B): "may be performed annually or less frequently"). NF and long-term-hospital: at least annually (50-00-5 §5.6.6, §5.8.B). **ICF/I-DD: every 5 years** unless a reassessment warrants earlier review (50-00-5 §5.7.5) — permissible, since 42 CFR 441.302(c)'s annual LOC requirement applies to 1915(c) HCBS waiver participants, not institutional ICF/IDD, and 435.916 governs eligibility renewal, not LOC.
  - Mid-period changes are event-driven, not deferred to the renewal date: households must report income/resource/status changes within 10 days (50-00-4 §4.7(D); 50-00-6 §6.6(G)). Patient share / PETI recalculates prospectively "at any time there is a change in a factor" (50-00-8 §8.9(A)(1)(d)) — even if the change was reported late.
  - **Open point, not found:** 50-00-6 §6.6(F) says transfer-of-asset examination happens "at the initial determination and at the time of renewal," but does not state whether the full 60-month lookback window re-runs at renewal or only new transfers since the last determination are reviewed. A human should resolve this before an LTSS renewal rule touches transfers.
- **EAD (210-RICR-40-05-1), researched further 2026-12-17 for #45:** routine financial renewal is the ordinary IHCC 12-month cycle. The EAD-specific piece is **disability/medical-improvement review**, which runs on SSA's own continuing-disability-review (CDR) schedule (20 CFR 416.990(b), (d)) per 40-05-1 §1.10.5(A), paused while the person works under Sherlock/Ticket to Work (§1.10.5(B)). This is a federal disability-review cadence layered on top of the financial renewal, not a RI-imposed extra financial cycle.
- **Federal floor (42 CFR 435.916), confirmed directly 2026-12-17:**
  - MAGI (§435.916(a)(1)): "once every 12 months, and no more frequently than once every 12 months" — a ceiling as well as a floor.
  - Non-MAGI/ABD (§435.916 via §435.603(j)): "at least every 12 months" — **no "no more frequently" cap**. RI may lawfully redetermine non-MAGI eligibility more often than annually; none of RI's LTSS/MSP/EAD financial-renewal rules above exceed annual, so there is no compliance flag on renewal *frequency* today. Ex parte renewal, a pre-populated form when ex parte fails, and 90-day reconsideration are all required by §435.916(b) for every program above.
- **2027 change — six-month renewals for expansion adults — corrected 2026-12-17:** see the dedicated correction in §7.3 and §8. **210-RICR-30-00-3 is not the citation to use for this**; it still says 12 months.

### 4.4 Notices
- Advance notice of adverse action: **10 days**, counted from day 5 after the notice date for Medicaid (10-05-2 §2.2.2).
- Notices are delivered to the HealthyRhode account and by mail if the person opted for paper. Text/email opt-in is available (webinar slides).
- **RI publishes sample notices:**
  - Non-citizen sample notices: https://staycovered.ri.gov/updates-news/medicaid-updates/changes-medicaid-eligibility-non-citizens/sample-notices-non-citizens
  - Work-requirement advance notices in 12 languages, e.g. https://staycovered.ri.gov/sites/g/files/xkgbur951/files/2026-07/HR%201%20Work%20Requirement_ENGLISH%20.pdf
- **Notice taxonomy (webinar slides):**
  - "Benefits Decision Notice" (BDN).
  - Yellow renewal notice.
  - White notice requesting more documents.

### 4.5 Appeals
Source: 210-RICR-10-05-2, https://rules.sos.ri.gov/regulations/Part/210-10-05-2
- **Hearing office:** EOHHS Hearing Office (EHO), covering Medicaid, HSRI, SNAP, LTSS and DCYF.
- **Deadline to request a hearing:** 30 days. For Medicaid and HSRI the 30 days start 5 days after the notice date (§2.2.1(A)(9)). The webinar slides tell members "within 35 days of BDN".
- **Managed care enrollees:** 120 days after exhausting the plan appeal (§2.4.2(B)).
- **Continued benefits:** request within the 10-day advance-notice window, which starts on day 5 after the notice.
- **Expedited appeals** are available (§2.4.3). Dual-eligible expedited cases must be resolved within 3 business days.
- **Decision:** within 90 days (§2.3.2(D)).
- **How to file:** online through the IES (RIBridges) account, by mail/fax/delivery on the EHO Appeal Form, or by phone.

---

## 5. Eligibility system: RIBridges / UHIP

**Identity and scope**
- RIBridges, formerly the Unified Health Infrastructure Project (UHIP), is RI's integrated health and human services eligibility system (IES).
- It serves EOHHS/Medicaid, DHS (SNAP, TANF/RI Works, CCAP, GPA, SSP) and **HealthSource RI**, the state-based marketplace (SBM).
- Medicaid MAGI and Marketplace APTC/QHP eligibility are determined in the same system. This is the "shared MAGI engine."
- The 2023 IAPD-U cost-allocates DDI across Medicaid, CHIP and HSRI QHP, and says the system "serves approximately one third of the State."
- Sources:
  - IAPD-U: https://transparency.ri.gov/uhip/documents/iapd/july-2023-responses/UHIP%20New%20DDI%20IAPD-U%20Narrative%20Submission%2020230721.pdf
  - EOHHS consumer page: https://eohhs.ri.gov/consumer/healthcare
  - The 10-05-2 appeals rule refers to the IES account.

**Front ends**
- Consumer portal: HealthyRhode (https://healthyrhode.ri.gov/HIXWebI3/DisplayHomePage), plus a HealthyRhode mobile app.
- DHS field-office kiosks.

**History**
- Rolled out in 2016 as UHIP under Gov. Raimondo. Hundreds of thousands saw benefits cut off, reduced or delayed (NBC10, 12/10/2026: https://turnto10.com/i-team/rhode-island-company-that-runs-social-services-system-are-breaking-up-deloitte-ribridges-uhip-december-10-2026).
- FNS corrective action plans, a SNAP special master, and FNS overpayment claims for 2016–2019 (under appeal) are posted at https://transparency.ri.gov/uhip/.
- The HealthSource RI / UHIP phase 1 launch was in 2013, with Deloitte as the original systems integrator (SI) **[unverified – from memory]**.

**Vendor and contract**
- Deloitte won the maintenance and operations (M&O) RFP effective **July 1, 2021** (2023 IAPD-U).
- Contract history (NBC10):
  - Started at $99M for 3 years.
  - First 2-year option exercised in 2024, bringing the total to $207M.
  - Renewed again June 2026 for more than $60M/year, bringing the total to **about $269M**.
  - Current term runs through June (2027).
- Other contractors (2023 IAPD-U):
  - Faulkner Consulting Group: operations, reporting and strategy support.
  - Knowledge Services: staff augmentation.
  - CSG: independent verification and validation (IV&V), planned to end June 2024.
- The MMIS is run separately by **Gainwell** (the retroactive-coverage provider page refers providers to Gainwell representatives).

**CMS certification**
- "RIBridges was certified by CMS on July 20, 2022" (2023 IAPD-U, §MEET/LC).
- The IAPD-U refers to the Medicaid Eligibility and Enrollment Toolkit/Lifecycle (MEET/LC) and a MITA 3.0 self-assessment.
- I found nothing showing that RIBridges went through **Streamlined Modular Certification** (SMC). The E&E certification predates or sits outside RI's SMC-era MES work.
- The Medicaid Enterprise System (MES) modernization, "**RI Medicaid OASIS**", explicitly excludes eligibility and enrollment ("Member Management (excluding the eligibility & enrollment functionality currently handled by RIBridges)").
  - OASIS procurements: TPL (cancelled); System Integrator + Operational Data Store, RFP25004569 posted 8/26/2024; EVV, RFP26006663 posted 5/22/2026; Provider, Core and SURS still to be scheduled.
  - Source: https://eohhs.ri.gov/OASIS

**Public APDs and documents** at https://transparency.ri.gov/uhip/:
- IAPDs and IAPD-Us from May 2017 through July 2023: New DDI IAPD-U 7/21/2023 with Attachments A–G (timeline, governance, performance measures, personnel, budgets); the July 2022 Closeout IAPD; the OAPD.
- The 30-day assessment and go-live entrance criteria slides.
- Legislative daily health reports and metrics from 2016–2017.
- FNS letters and corrective action plans, and the SNAP special master reports.

**Governance described in the 2023 IAPD-U**
- Joint State + Deloitte release management.
- Business Requirement Requests (BRRs) and Problem Tickets. Deloitte delivers root-cause analysis within 10 business days.
- Patch and off-cycle releases, with release numbering keyed to go-live.

**December 2024 breach**
- Source: CrowdStrike investigation summary released 5/15/2025. Press release: https://governor.ri.gov/press-releases/third-party-findings-ribridges-data-breach-released. Summary PDF: https://admin.ri.gov/sites/g/files/xkgbur536/files/2025-05/RIBridges%20Investigation%20Summary%20FINAL%20-%20External%20Release.pdf
- Timeline:
  - July 2024: initial access through unauthorized use of Deloitte credentials.
  - July–Nov 2024: the actor accessed 28 systems.
  - Nov 11–28, 2024: data exfiltrated.
- **644,401 people affected**, including 107,757 identified later. Some were never RIBridges customers; their data was in files shared with federal agencies for verification.
- No ransomware execution artifacts were found, despite the Brain Cipher claim (TechTarget summary: https://www.techtarget.com/healthtechsecurity/news/366624210/Rhode-Island-publishes-RIBridges-hack-investigation-details).
- **Settlements:** $5M paid in early 2025 plus $7M finalized 4/24/2026, for **$12M** total. Deloitte also provided $6M of out-of-scope enhancements and support at no charge (https://governor.ri.gov/press-releases/governor-mckee-announces-finalization-settlement-deloitte-related-ribridges).

**Deloitte exit (Dec 10, 2026)**
- EOHHS statement: "Deloitte has notified the State that it plans to conclude its RIBridges engagement once a new vendor is onboarded and the system's day-to-day maintenance and operations have been fully transferred."
- The state "begins its procurement process … to secure a new vendor" and had already been "exploring options to modernize the current RIBridges system" (NBC10, above). The May 2025 governor's release also mentioned transitioning to a new system.
- **No new RFP number or solicitation was found.** The prior M&O RFP was Bid #7606819, "RI Bridges Maintenance & Operations Services Vendor" (https://purchasing.ri.gov/rivip/stateagencybids/7606819a3.pdf).

**Data dictionaries and technical documentation:** none are publicly posted that I found. The APDs describe the scope of releases but not the data model, the rules-engine technology or the interfaces in detail.

---

## 6. RI 1115 waiver: eligibility effects

Source: CMS approval letter and STCs, 11/28/2025, covering Jan 1 2026 – Dec 31 2030, project 11-W-00242/1. https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-appvl-11282025.pdf. EOHHS copy: https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2025-12/Rhode%20Island%201115%20Extension%20Approval%2011.28.2025%20%281%29.pdf

**Waivers**
1. Amount, duration and scope.
2. **Comparability of eligibility standards (§1902(a)(17))**, which allows different income-counting methods.
3. Freedom of choice.
4. **Retroactive eligibility (§1902(a)(34))**, which does not apply to §1902(l)(4)(A) pregnant women and infants or to ABD.
5. Payment review for self-directed care.
6. Single dental PAHP (RIte Smiles).

The STCs also make reasonable promptness (§1902(a)(8)) "not applicable" to HCBS expenditure authorities, which allows HCBS waiting periods.

**Expenditure authorities and budget populations (BP)**
- BP 5: Extended Family Planning, ≤253% FPL.
- BP 6a/6b: pregnant women 190–253% FPL, with or without other coverage, including 12-month postpartum.
- BP 10: elders 65+ at risk, HCBS, ≤250% FPL.
- BP 14: SED/I-DD children who need PRTF or residential care.
- BP 15: adults with disabilities at risk, ≤400% FBR.
- BP 17: youth at risk, ≤300% SSI.
- BP 20: Alzheimer's adults, ≤250% FPL.
- **BP 11/12/13: 217-like categorically needy (highest/high need) and medically needy HCBS-like and PACE-like participants, including application of spousal impoverishment rules.**
- RIte Share premium assistance, with state-specific cost-effectiveness tests.
- Marketplace Subsidy Program for parents >133–175% FPL.
- SUD IMD.
- BPs 1–4 (ABD, parents, pregnant, children and the expansion group) are state-plan populations that are still subject to the waivers above.
- BP 3, the Family Home Visitation program and the CHIP expenditure authority were transitioned out in the 2025 extension.

**Later actions**
- CMS §71109 letter, 8/17/2026: RI's 1115 must stop claiming federal match for non-qualifying non-citizens from 10/1/2026. Cites SHO #26-001, 4/8/2026 (https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/Rhode_Island_71109_Letter_08.17.26.pdf).
- CMS overlay letter, 9/25/2026 (https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-1115-overlay-09252026.pdf). Over 10 MB; not read.
- State acceptance letter, 10/22/2026, with changes to Expenditure Authority 1 (https://www.medicaid.gov/medicaid/section-1115-demonstrations/downloads/ri-comp-demo-1115-state-accept-ltr-10222026.pdf). Not read in full.
- Annual 1115 public forum held 12/2/2026 (https://eohhs.ri.gov/reference-center/medicaid-state-plan-and-1115-waiver).

---

## 7. 2025–2027 changes (H.R.1 / P.L. 119-21 and state budget)

### 7.1 Planning
- RI convened the **Federal Compliance Advisory Group (FCAG)**: 5 public meetings, July–Nov 2025, covering 36 policy changes.
- Full report, 10/30/2025: https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2025-10/Federal%20Compliance%20Advisory%20Group%20Report_vFinal_10302025.pdf. At-a-glance summary: https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2025-11/FCAG%20Report%20-%20Summary%20by%20Policy%20%26%20Options.pdf
- Projections and options considered:
  - About 24,000 could lose coverage from community engagement.
  - About 84,000 expansion adults would be subject to 6-month renewals. The report notes this "will require Rhode Island Bridges system changes."
  - Options included aligning SNAP and Medicaid work rules, or **eliminating the expansion population** in favor of exchange-based options.
  - Cost sharing: copays for expansion adults above 100% FPL, at most $35, starting 10/1/2028.

### 7.2 Non-citizen eligibility (§71109), effective 10/1/2026
- From that date only these non-citizens keep Medicaid: LPRs after the 5-year bar, Cuban/Haitian entrants, COFA migrants, **children under 19** and **pregnant/postpartum people** (https://staycovered.ri.gov/updates-news/medicaid-updates/changes-medicaid-eligibility-non-citizens).
- About 3,563 people were affected (webinar slides).
- Notice sequence: initial notices July 21–28, document requests in August, Benefits Decision Notice the first week of September, benefits ended Oct 1.
- Rule: 210-RICR-10-00-3 amended effective 12/03/2026.
- Emergency Medicaid is unaffected.

### 7.3 Six-month renewals for expansion adults, from 1/1/2027

**Legal status confirmed 2026-12-17 (resolves the open question in §8 item 1 as it stood 2026-12-11): the 6-month cycle is already in force as self-executing federal law, independent of any RI rule amendment.**

- **The operative citation is federal, not RI's own regulation.** SSA §1902(e)(14)(L), added by P.L. 119-21 §71107 ("One Big Beautiful Bill," H.R.1): redeterminations "scheduled on or after the first day of the first quarter that begins after December 31, 2026" must happen "once every 6 months" for the adult expansion group. Effective nationally **2027-01-01** — this date is independent of RI's own "3/31/2027 first cohort" framing, which is just RI's transition schedule.
- **CMS guidance:** SMD #26-001 (3/6/2026), https://www.medicaid.gov/federal-policy-guidance/downloads/smd26001.pdf, requires a state plan amendment (SPA) *attesting* that the state will conduct these redeterminations every 6 months, submittable by 3/31/2027 to be compliant by 1/1/2027. The SPA is confirmation, not a precondition — the letter states the statute "did not amend the steps states must take," and the duty binds any state that covers the expansion group regardless of SPA timing.
- **210-RICR-30-00-3 §3.2.2 is confirmed still unamended as of 2026-12-17** (no rulemaking since the 8/28/2025 amendment, which was about commercial wage-data verification, not renewal frequency): it still reads "the State is responsible to ensure that the Medicaid renewal process occurs once every twelve (12) months for all MACC group members." **Do not cite this section for an expansion adult's renewal cycle — it is wrong on this specific point, superseded by the self-executing federal statute above.** No pending amendment addressing this was found on https://eohhs.ri.gov/reference-center/rules-procedures/proposed-and-pending-actions.
- **Exempt from the 6-month cycle:** certain American Indian/Alaska Native enrollees (per the statute); non-expansion MAGI and non-MAGI/ABD groups stay at the ordinary 12-month cycle (§4.3 above).
- The 3/31/2027 renewal cohort is RI's first, with notices mailed around 2/1/2027. Passive renewal → Benefits Decision Notice. Active renewal → yellow renewal notice plus white document request.
- Sources: SSA §1902(e)(14)(L) (P.L. 119-21 §71107); SMD #26-001 (above); https://rules.sos.ri.gov/regulations/Part/210-30-00-3 ; https://staycovered.ri.gov/updates-news/medicaid-updates/6-month-renewals and the webinar slides.
- **Implementation implication:** a rule implementing the expansion-adult 6-month renewal cycle must cite SSA §1902(e)(14)(L) and SMD #26-001 as its authority, with an effective date of 2027-01-01 — not 210-RICR-30-00-3, and not RI's 3/31/2027 cohort date (which is an operational rollout detail, not the rule's own effective date).

### 7.4 Work / community engagement requirements
- **Original target:** 1/1/2027. FCAG and Senate Fiscal list it as effective 12/31/2026.
- **Dec 10, 2026 update:**
  - RI opted into CMS's hold-harmless period.
  - It asked CMS to delay implementation to **4/1/2027**, with hold-harmless through **6/30/2027**: no denials or disenrollments based solely on work requirements in that period.
  - Reason given: updating medical-frailty and exemption processes after a federal court decision. That decision is *Massachusetts v. Oz*, 10/29/2026, which vacated CMS's narrowed medical-frailty definition nationwide; RI's AG is a plaintiff (https://www.kff.org/quick-insights/court-decision-eases-burden-of-proof-to-qualify-for-medical-frailty-exclusion-to-medicaid-work-requirements/; https://riag.ri.gov/federal-action-response/our-cases/medicaid-work-requirements).
  - Subject to CMS approval.
  - Source: https://staycovered.ri.gov/updates-news/medicaid-updates/work-requirements/ri-requests-delay-medicaid-work-requirements
- **Design** (https://staycovered.ri.gov/updates-news/medicaid-updates/work-requirements, last updated 10/19/2026, plus the August 2026 webinar slides):
  - Who: expansion adults 19–64 who are not pregnant, not a parent or caretaker of a minor child, and do not have Medicare.
  - How to comply: $580/month income, or 80 hours/month of work, community service, a work program, or at least half-time education. Seasonal workers may use a 6-month average of $580.
  - Look-back: at application, the month before applying. At renewal, **meeting the requirement in any one month since the last eligibility decision** is enough.
  - Exemptions: the federal list. RI's list includes parents and guardians of a child under 19 in the household, and caregivers of a child under 14 or of a person with a disability.
  - Optional short-term hardship exemptions: inpatient stay; travel of 10+ days for medical care; living in a disaster area; living in a high-unemployment area (the state says this one "currently does not apply").
- **Verification data sources** (webinar slides):

  | Item checked | Data source |
  |---|---|
  | Wages | Employment and wage data |
  | Education enrollment | Enrollment data, expected by mid-2027 |
  | Age, Medicare | SSA |
  | Incarceration | DOC |
  | Former foster youth | DCYF |
  | TANF/SNAP status, caretaker status | RIBridges |
  | SUD and medical frailty | Medicaid claims data |
  | 100% disabled veteran | Manual |
  | Pregnancy, American Indian/Alaska Native status | Self-attestation |

- Enrollment: 109,333 expansion adults in FY25 (17,481 with a disability flag).
- Litigation: RI is part of the 25-AG suit against CMS's interim final rule (*Massachusetts v. Oz*, filed 6/29/2026) (https://riag.ri.gov/press-releases/attorney-general-neronha-coalition-sue-trump-administration-unlawful-implementation).

### 7.5 Retroactive coverage, 2027
- Reduced from 3 to **2 months** before the application month for groups that still get retroactive coverage: disabled, 65+, LTSS including Katie Beckett, pregnant people, infants.
- The retroactive month is keyed to the month a **complete** application is received.
- Expansion adults already have none under the waiver.
- Sources:
  - https://staycovered.ri.gov/updates-news/medicaid-updates/changes-retroactive-medicaid-coverage-past-medical-bills
  - Provider FAQ: https://staycovered.ri.gov/sites/g/files/xkgbur951/files/2026-10/FAQ_EOHSS_Provider.pdf
  - Timeline: https://staycovered.ri.gov/sites/g/files/xkgbur951/files/2026-10/Timeline_EOHSS_Provider.pdf
- **Open point:** in the webinar's nursing-home example, an application started March 10 but completed March 20 still gets coverage effective March 1 with retroactive coverage back to January 1. That example measures from the month received, which conflicts with the "complete application" phrasing.

### 7.6 Cost sharing
- Expansion adults above 100% FPL, from **October 2028** (webinar timeline; FCAG). No RI design is published yet.

### 7.7 State budget actions
- **FY2026 enacted budget:**
  - MSP income disregards: QMB to 125%, QI to 168% FPL. SPA RI-26-0003, effective 2/1/2026; rule 40-05-1 effective 10/21/2026.
  - Parent/caretaker correction to 133% (SPA RI-26-0001).
  - FY26 initiatives page: https://eohhs.ri.gov/initiatives/medicaid-initiatives/fy26-budget-initiatives
- **FY2027 enacted budget** (signed 6/12/2026), Article 8 "Relating to Medical Assistance":
  - **Resource limits rise 1/1/2027 to $8,000 / $12,000** for Community Medicaid, LTSS and MN. Cost: $3.9M general revenue / $9.2M all funds.
  - DSH increased by $25M, framed as an H.R.1 response, with "roughly 33,000 individuals are at risk of losing Medicaid coverage".
  - GLP-1 weight-loss coverage removed from 10/1/2026.
  - Also $22M to help people who lost subsidies or Medicaid because of H.R.1 buy HSRI coverage (governor's release, as reported in search results; not opened).
  - Sources: https://www.rilegislature.gov/sfiscal/Budget%20Analyses/FY2027%20Articles%20Budget%20as%20Enacted%20SFO.pdf; https://eohhs.ri.gov/initiatives/medicaid-initiatives/fy27-budget-initiatives (states a "fall 2026" target for the SPA submission).
- **Other federal changes noted by FCAG:**
  - CMS delayed parts of the 2023–2024 E&E streamlining rules, including MSP auto-enrollment provisions, under H.R.1. RI's "enrollment procedures will remain as" status quo (FCAG full report, around lines 797–843).
  - Provider-tax phase-down starts 10/1/2027 (SFO).

### 7.8 Status check, 2026-12-28 (#59)

Since the check of 2026-12-17:
- **No CMS decision on Rhode Island's request** to start community engagement on 4/1/2027 (none found on medicaid.gov, in CMS letters or in the Federal Register). On 12/22 the congressional delegation was still "urging CMS to approve" it (https://amo.house.gov/press-release/ri-delegation-fights-to-delay-republican-red-tape-and-protect-rhode-islanders-access-to-care). CMS has approved other states one by one; Arizona and Virginia were reported on 12/23 (secondary sources).
- **Hold-harmless confirmed:** Rhode Island opted in on 12/10 (§7.4). CMS SMD #26-006 (11/13/2026, https://www.medicaid.gov/Federal-Policy-Guidance/Downloads/smd26006.pdf) covers "applications received and renewals initiated through and including June 30, 2027". `magi.community_engagement.hold_harmless_through` is applied by the application date and the day a renewal begins, as that says.
- **Rhode Island still asks** everyone who applies or renews before 7/1/2027 the work-requirement questions, without denying anyone for the answers (staycovered.ri.gov, 12/10). That is how the rules assess it from 1/1/2027.
- **Six-month renewals and two-month retroactive coverage** "remain scheduled to take effect on January 1, 2027" (same page). The 12/3/2026 DHS webinar repeats the 3/31/2027 first renewal cohort.
- **Who gets six months:** someone who applied in 2026 and is determined eligible from 1/1/2027 gets six months under SMD #26-001. Footnote 17 says a determination "is considered to have scheduled" the next renewal, so it is scheduled on or after 1/1/2027 under either of the letter's options. That is how `magi.renewal.months` reads the day of the decision, with a golden case (`golden/magi/application.yaml`).
- **No new rules:** there are no emergency or proposed RICR rules, and no State plan or 1115 changes on these provisions. 210-RICR-30-00-5 still says "annual renewals".
- **Asset limits from 1/1/2027:** EOHHS noticed an "Asset Limit Increase SPA" on 11/23/2026, proposed effective 1/1/2027, with no figures (https://eohhs.ri.gov/sites/g/files/xkgbur226/files/2026-11/26-00XX%20Asset%20Limit%20Increase%20Public%20Notice%20for%20Posting%2011.23.26.pdf).
  - P.L. 2026, ch. 84, art. 8 sets $8,000 / $12,000 from 1/1/2027:
    - in R.I. Gen. Laws 40-8.5-1 and 40-8-3;
    - as authority for LTSS in 40-8.9-9(k);
    - in section 8(i), "for Community Medicaid, long-term services and supports, and medically needy beneficiaries".
  - `ltss.resource_limit` now rises to $8,000 from 1/1/2027 too, by the reading that favors the applicant, while 50-00-6 §6.5(A) still says $4,000.

---

## 8. Open questions / not publicly documented

1. **Rules not yet updated for H.R.1.**
   - 30-00-3 still states 12-month renewals for all MACC members. **Resolved for the expansion-adult 6-month cycle specifically, 2026-12-17: this does not block implementation, because the federal statute (SSA §1902(e)(14)(L)) is self-executing and is the correct citation regardless — see §7.3.** Still open for anything else that might depend on 30-00-3's renewal text for non-expansion-adult MAGI groups, where 12 months remains correct and unaffected.
   - 40-05-3 and 50-00-1 still state 90-day/3-month retroactive coverage.
   - The $8,000/$12,000 asset limit is not yet in 40-00-3 or 50-00-6.
   - Watch https://eohhs.ri.gov/reference-center/rules-procedures/proposed-and-pending-actions and https://eohhs.ri.gov/reference-center/spa-and-1115-waiver-changes.
2. **EAD resource limit: settled (#53).** $4,000/$6,000 by statute (40-8.5-1), State plan (RI-19-0002) and rule (40-00-3 §3.2.8(A)(5)); Senate Fiscal's $2,000/$3,000 is §40-8-3's medically-needy-only figure.
3. **Community medically needy standard.** 40-05-2 (2022) frames the spend-down against FPL percentages (100% EAD, 266% children, 258% pregnant, 138% parents). 40-00-3 and SPA RI-26-0001 publish a dollar MNIL ($1,200 for one person). It is unclear whether RI computes the community MN spend-down against the MNIL or against the FPL standards (a less-restrictive 1902(r)(2)-type approach?). Requires reading the full SPA MN pages and policy. **Researched for children, pregnant people and parents, 2026-12-31 (#227), and built as the project owner decided that day; the State should still confirm it.**
   - *Method.* The State plan says the 1996 AFDC method or SSI's, "whichever is most closely related", and No to MAGI-like methods ([RI-19-0002](https://www.medicaid.gov/sites/default/files/State-resource-center/Medicaid-State-Plan-Amendments/Downloads/RI/RI-19-002.pdf), Non-MAGI Methodologies A.2, E.1). The regulation says "All MN beneficiaries are subject to the SSI method" (40-00-3 §3.2.8(A)(3)(a)(1); 40-05-2 §2.3(A)(1)(a)), with the household of 40-05-1 §1.11. 42 CFR 435.831(b)(1) names AFDC or MAGI; 435.601(d) allows a less restrictive method.
   - *Resources.* 40-00-3 §3.2.8(A)(5): "Not Applicable" for the MACC medically needy. The State plan has $4,000 / $6,000, and 40-05-1 §1.11.7 still describes deeming resources to a child.
   - *Details of the AFDC method* are published only in the old [DHS Manual](https://risos-apa-production-public.s3.amazonaws.com/DHS/DHS_3877.pdf), sections 0326 to 0348 (to 2002, no longer in force).
   - *Limit of this research.* No later amendment replacing those State plan pages was found, but not every amendment since 2019 could be read.
4. **LTSS private-pay rates (#54):** the same measure. 50-00-6 uses $12,106 (April 2026) as the divisor from 2026-07-27; 50-00-2 still lists $10,190 (2023) for the MN spend-down, and the 2023 concise explanatory statement says §2.7(B) reimbursement rates, not §2.7(A), decide MN eligibility, contradicting §2.5(B)(2). Still for EOHHS: which applies to the MN spend-down today. Divisor and private-pay history (monthly / daily; nursing facility, ICF/I-DD, long-term hospital), from each version's final text on rules.sos.ri.gov:

   | In force | Source | NF | ICF/I-DD | Long-term hospital |
   |---|---|---|---|---|
   | 2012-04-01 | MCAR 0384.20 (reg 6824, 6834) | $8,492 / – | – | – |
   | 2013-04-01 | MCAR 0384.20 (reg 7221) | $8,643 / – | – | – |
   | 2014-04-01 – 2019-01-02 | MCAR 0384.20 (reg 7728, 7765; repealed 2019-01-02) | $9,113 / – | – | – |
   | 2019-01-08 | 40-00-3 §3.1.7(A)(3)(d) (reg 10392), "2018-2019"; 50-00-2 (reg 10083, from 2018-09-16) | $9,581 / $319 | $37,858 / $1,261 | $45,599 / $1,519 |
   | 2020-01-01 | 40-00-3 (reg 10945, redline) | $9,961 / $328 | $37,858 / $1,261 | $48,000 / $1,600 |
   | 2020-04-28 | 40-00-3 (reg 10982) | $9,961 / $328 | $39,046 / $1,284 | $48,000 / $1,600 |
   | 2021-06-03 | 40-00-3 (reg 11305); 50-00-2 from 2021-02-23 (reg 11232) | $9,961 / $328 | $21,600 / $720 | $48,665 / $1,600 |
   | 2023-11-23 | 40-00-3 (reg 13018), "updated August 2023"; 50-00-2 from 2023-12-28 (reg 13019) | $10,190 / $335 | $22,350 / $735 | $55,500 / $1,825 |
   | 2026-07-27 | 50-00-6 §6.6.1(D)(2) (reg 13485), every setting | $12,106 / $398 | (same) | (same) |

   40-00-3's rates "take effect the first day of the month after the effective date of this regulation"; from 2025-01-02 it points to 50-00-2. Before 2026, 50-00-6 pointed to both: §6.6.1(D)(2) to "§ 40-00-3.1.7(A)(7)(d)" (the table was at (A)(3)(d)), §6.6.1(B)(2)(c) to Part 2 "§ 2.6" (the table is §2.7). No regulation states a divisor between 2019-01-02 and 2019-01-20. Not in the parameters, because `ltss.transfer_penalty` starts on 2023-12-28.
5. **Work-requirement details not yet published:**
   - The final RI medical-frailty definition after *Massachusetts v. Oz*.
   - Whether CMS approves the 4/1/2027 delay.
   - Notice templates for noncompliance.
   - Whether RI will use the §71119 good-faith exemption (to 12/31/2028) beyond the hold-harmless period (federal provision; **[unverified – from memory]** as to RI's intent).
   - How "month before application" verification will work for new applicants.
6. **Cost-sharing design (10/2028)** and how copays will be tracked. Not yet published.
7. **RIBridges internals.** No public data dictionary, rules-engine specification, interface catalog or notice-template library was found. The vendor product or framework underlying RIBridges is not stated in the documents I reviewed; it is a Deloitte-built system **[technology stack unverified]**. No new RIBridges RFP has been posted as of 12/11/2026. APDs after July 2023 are not posted on transparency.ri.gov.
8. **State Plan access.** EOHHS says "The RI Medicaid State Plan is not currently available in electronic format", and a scanned PDF is offered instead (https://eohhs.ri.gov/reference-center/medicaid-state-plan-and-1115-waiver).
   - Approved MACPro eligibility SPAs (S-series templates) since 2010 are on medicaid.gov, e.g. RI-26-0001, RI-26-0003, RI-25-0003 and RI-23-0006.
   - A full index of RI's S-template SPAs (S25 MAGI, S28 parents, S30 pregnant, S32 adult, S33 children, S10 MSP, S94 non-MAGI) was not compiled here. Recommended next step: pull the RI SPA list from https://www.medicaid.gov/state-resource-center/medicaid-state-plan-amendments/ filtered to Rhode Island.
9. **Worker manuals.** RI has no public, consolidated Medicaid eligibility worker manual beyond the RICR rules and a small set of "Medicaid Subregulatory Policies" (annual SSI/spousal/MPPP transmittals, nursing home signature policy, and similar) at https://eohhs.ri.gov/reference-center/medicaid-subregulatory-policies.
   - HealthSource RI publishes a **Policy Manual** with a MAGI Medicaid chapter (https://healthsourceri.com/wp-content/uploads/2025-2026_Policy_Manual_final_03.24.2026.pdf). Not reviewed in detail; worth a follow-up.
10. **CHIP funding split.** The exact CHIP-funded versus Title XIX income bands for children are not confirmed from a primary source (NASHP: 109–261% for ages 6–18). The RI CHIP state plan is at https://medicaid.gov/CHIP/Downloads/RI/RICurrentStateplan.pdf (not read in full).
11. **"Cover All Kids" (state-funded children).** Statutory basis R.I. Gen. Laws §42-12.3 per 10-00-3. Funding level, enrollment, and whether coverage extends to age 21 or adults (an FCAG option) are not confirmed.
12. **Dual-eligible products for 2027.** The 2027 contract status of the FIDE-SNP and coordination-only D-SNP, and whether there is a year-round SEP, were not verified.
13. **PACE operator.** The operator's name and current capacity were not verified **[unverified – from memory: PACE Organization of Rhode Island]**.
14. **LTSS transfer-of-asset lookback at renewal (added 2026-12-17, #45).** 50-00-6 §6.6(F) says the transfer examination happens "at the initial determination and at the time of renewal," but does not state whether the full 60-month lookback window re-runs at each renewal or only transfers made since the last determination are reviewed. Resolve before an LTSS renewal rule touches transfers.
15. **MPPP's "special renewal provisions" cross-reference (added 2026-12-17, #45).** 40-00-2 §2.9.1(B) names "special MPPP renewal provisions" without stating them; 40-05-1 §1.7.2 has program-specific renewal cycles (QMB 12 months, QI to Dec 31, QDWI one year), but it has not been confirmed that 40-05-1 is 40-00-2's complete cross-reference, or whether another part also applies.
16. **SNAP recertification notice-of-expiration exact timing (added 2026-12-17, #45; cross-ref docs/research/03-snap.md §4.4).** RI's own text (218-RICR-20-00-1 §1.7(C)(1)) gives no exact day; only the federal 7 CFR 273.14(b)(1)(i) "next-to-last month" window is sourced. Confirm with RI DHS whether an internal operational standard fixes an exact day before building a reminder/task-queue deadline off this.
