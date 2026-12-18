# 00: Research synthesis and recommendations

- **As of:** 2026-12-11
- **Inputs:** [01 RI Medicaid & Medicare-related](01-ri-medicaid-medicare.md) · [02 Federal Medicaid/Medicare](02-federal-medicaid-medicare.md) · [03 SNAP](03-snap.md) · [04 Data model](04-data-model.md) · [05 Rules engine & compliance](05-rules-engine-and-compliance.md)

The detailed reports carry the source citations. This document pulls together their cross-cutting conclusions. Items marked `[unverified]` in the reports must be confirmed before they are encoded as rules.

## 1. Why now

- **RIBridges** is the single Deloitte-operated system for Medicaid, SNAP, RI Works, CCAP and HealthSource RI. It suffered a breach in 2024 that affected 644,401 people, and on 2026-12-10 Deloitte announced it will exit the contract. No replacement RFP had been posted as of this research (see 01 §5).
- **42 CFR 433.112** conditions enhanced federal Medicaid systems funding on modularity, open interfaces, separation of business rules from core code, and reuse across states (see 02 §8). A citation-backed, open-source E&E reference implementation fits that model.
- **Policy churn through 2028** makes effective-dated, versioned rules essential, not optional (see §3).

## 2. Program scope confirmed by research

| Program | Key RI facts (2026) | Report |
|---|---|---|
| MAGI Medicaid | Expansion adults 133% FPL (+5% disregard); parents/caretakers in the §1931 group 116%, other parents/caretakers 133% (cut from 136% in 2025); pregnant 253%; children 261%. HealthSource RI shares the MAGI engine. | 01 §3 |
| Non-MAGI / ABD / LTSS | Medically needy program with a 6-month spend-down; no Miller trusts (spend-down above 300% of the SSI rate). Asset limits rise to $8,000 / $12,000 on 2027-01-01. 2026 home equity limit $752,000; personal needs allowance $75. | 01 §3 |
| Medicare Savings Programs | RI disregards (SPA RI-26-0003, effective 2026-02-01) raise effective limits to about QMB 125% / QI 168% FPL; asset test $9,950 / $14,910. Federal SSI→QMB auto-enrollment provision remains in force. | 01 §3, 02 §6 |
| SNAP | BBCE at 185% FPL (200% with an elderly/disabled member, to be confirmed by DHS); no asset test under BBCE; simplified reporting with 12-month certification; ESAP 36-month certification. FY2027 HCSUA $874. RI's FY2025 payment error rate was 12.42%, exposing it to roughly $51M/yr in benefit cost-share from FY2028. | 03 |

## 3. Effective-date landscape (the rules engine must be version-aware)

| Date | Change | Report |
|---|---|---|
| 2026-02-01 | SNAP noncitizen restrictions applied in RI | 03 §5 |
| 2026-03-01 | SNAP ABAWD expansion (to age 64, fewer exemptions) in RI | 03 §5 |
| 2026-07-31 | CMS-2454-IFC effective: Medicaid work requirements rule. It restores the pre-2024 application, timeliness and renewal text, which sunsets 2034-10-01. | 02 §0, §5 |
| 2026-10-01 | Medicaid federal match limited to narrower noncitizen categories (about 3,563 Rhode Islanders lost coverage). The state's share of SNAP administrative costs rises to 75%. | 01 §7, 02 §5, 03 §5 |
| 2027-01-01 | Work requirement enforcement (RI has asked CMS to start 2027-04-01, with no coverage losses before 2027-07-01; approval pending). Retro coverage limited to 1 month for expansion adults and 2 months for others; RI's waiver already eliminates retro coverage for MAGI adults and parents. Quarterly Death Master File checks begin. | 01 §7, 02 §5 |
| 2027-03-31 | First RI 6-month renewal cohort for expansion adults | 01 §7 |
| 2028-01-01 | $1M home-equity cap | 02 §5 |
| 2028-10-01 | Mandatory cost sharing for expansion adults above 100% FPL. SNAP state benefit cost-share begins FY2028. | 02 §5, 03 §5 |

**Implication:** rules and parameters must be selected by the **relevant date** for each rule: application date (retro coverage), benefit month (SNAP allotment, FPL), renewal-scheduled date (6-month renewals), or month of service (federal match for noncitizens). Never by "today".

## 4. Recommended data model (proposed in ADR 0005)

From report 04, consistent with the household findings in 02 §1 and 03 §1:

1. **Person graph is the source of truth:** Person, Identifier, Relationship (typed, directed, effective-dated), Residence/living group, and meal group (purchase and prepare food together).
2. **Typed evidence (fact) layer** covering income, expenses, resources, employment, disability, immigration, Medicare entitlement, other coverage, institutional status, tax-filing intent and tax-dependent claims. Each fact records:
   - **valid time** (when it is true in the world) and **recorded time** (when the system recorded it)
   - **source**
   - **verification status**
   - the difference between a correction and a change (following IBM Cúram's model)
3. **Program units are derived, never entered.** A MAGI household is derived per person (42 CFR 435.603(f)), along with the SNAP household (7 CFR 273.1), the LTSS spousal pair and the ABD couple. All are derived from the same graph at determination time.
4. **Case lifecycle is kept separate from facts:** Application → Program Case → **immutable Determination** → Eligibility Segment → Benefit/Issuance, with Notices, Appeals, Tasks, Documents and Consent attached.
   - Each Determination stores the ruleset version, an input snapshot, the derived units, and an explanation trace.
5. **Postgres:**
   - Date ranges with temporal constraints, and history tables maintained by triggers.
   - An outbox table for domain events, rather than full event sourcing.
   - Row-level security, including FTI isolation.
   - Application-layer envelope encryption with blind indexes for SSNs.
   - Partitioned audit tables.
6. **Extensibility:** program-specific attributes are stored as JSONB, validated against a versioned fact-type registry generated from Pydantic. No entity-attribute-value (EAV) tables. A new program means new registry rows plus a rules module, with no core schema rewrite.
7. **Interoperability is a mapping layer:** FHIR, NIEM 6, T-MSIS eligibility files, X12 834, the Federal Data Services Hub, CMS MMA/buy-in files, and the SNAP National Accuracy Clearinghouse (NAC).

## 5. Recommended rules approach (proposed in ADR 0006)

From report 05 Part A:

- **Our own Apache-2.0 engine:**
  - Rules are typed Python functions with Pydantic inputs and outputs, each carrying a citation and effective range.
  - Parameters live in dated YAML, using an OpenFisca-compatible shape. CI rejects any parameter without a citation and any overlapping effective periods.
- **Explanation trace** on every determination, with reason codes mapped to multilingual notice templates. The trace is replayable for fair hearings.
- **Golden test cases** written in YAML by policy reviewers, plus property tests.
- **PolicyEngine-US** (AGPL-3.0) is used **only** as an out-of-process CI oracle. It is never imported or shipped. Its RI coverage is screening-grade, not determination-grade.
- **Catala** pilot, optional, for the SNAP net income → allotment chain.
- **LLMs** may draft parameters and tests, tagged `llm-draft` until a human approves them. They are never used at runtime.

## 6. Security and compliance baseline

From report 05 Part B:

- **Compliance targets:**
  - CMS **ARC-AMPE** (successor to MARS-E; the public v1.02 keeps all audit records 10 years)
  - **IRS Pub 1075**, once FTI is received
  - **HIPAA** (Medicaid is a covered entity)
  - **7 CFR 272.1(c)** SNAP confidentiality
  - **NIST 800-53r5 Moderate**
  - **WCAG 2.1 AA**, by the April/May 2027 DOJ and HHS deadlines
- **RIBridges breach lessons:** no real data outside production; phishing-resistant MFA; vendor access via zero-trust; egress controls; state-owned keys and logs; enforced alert-response SLAs.
- **Audit:** log every *read* of PII, not just writes, to a tamper-evident store.
- **Public repo:** only code and synthetic data (Synthea plus a household generator). Environment configuration and secrets live in a private deployment repo and a secrets manager. Supply chain is covered by OpenSSF Scorecard, Dependabot, signed SBOMs and signed commits.

## 7. Open items requiring confirmation

1. **ABD/MSP-adjacent asset limit:** settled (#53). The statute (R.I. Gen. Laws 40-8.5-1), the State plan (RI-19-0002) and the regulation all say $4,000 / $6,000 for EAD and community MN; the Senate Fiscal Office's $2,000 is section 40-8-3's medically-needy-only figure, never applied (01 §8).
2. **Average private-pay nursing facility rate:** the same measure in both parts (#54). The transfer-penalty divisor is $12,106 from 2026-07-27 (50-00-6); 50-00-2 still lists $10,190 for the MN cost of care, and the later figure is used there because it favors the applicant (01 §8).
3. **SNAP 200% BBCE tier** for elderly/disabled households: the FNS chart shows only 185% (03 §9).
4. **FY2027 SUA**: values come from RICR only; the FNS memo could not be retrieved (03 §9).
5. **ARC-AMPE text:** settled for v1.02, the only version CMS publishes (#57); v1.03 and v1.04 come through CMS zONE, so the State supplies them. Where v1.02 and the vendor's account of later versions differ, the stricter reading is used (05).
6. **AGPL boundary** for the PolicyEngine oracle: get a legal opinion (05).
7. **RICR not yet updated** for H.R.1 (renewal frequency, retro coverage). Track the rulemaking (01 §7).
8. **No public RIBridges data dictionary or worker manual.** Consider records requests to EOHHS and DHS.

## 8. Suggested roadmap (to become GitHub issues)

| Phase | Deliverables |
|---|---|
| 0: Foundation | API/frontend/DB scaffold; CI (pytest, ruff, mypy, vitest, eslint); Docker Compose; synthetic persona generator; ADRs 0004–0006 accepted |
| 1: People core | Person/identifier/relationship/residence/meal group; evidence layer with valid and recorded time; audit (reads + writes); encryption and blind index |
| 2: Rules engine | Parameter store with citation CI; `@rule` framework, trace and replay; FPL and other federal tables 2024–2027 |
| 3: MAGI Medicaid | Per-person MAGI household derivation; MAGI income; RI coverage groups; golden tests |
| 4: SNAP | SNAP household derivation; income tests, deductions and allotment; BBCE; ESAP; NAC interface stub |
| 5: Non-MAGI / MSP | SSI methodology; resources; medically needy spend-down; MSP with RI disregards; LTSS spousal impoverishment and transfer of assets |
| 6: Lifecycle | Application intake UI; verification tasks; notices; renewals (including 6-month expansion-adult renewals); work requirements; appeals |
| 7: Interop | FHIR/NIEM mappings; T-MSIS eligibility segments; 834; MMA/buy-in file formats (stubs with synthetic data) |
