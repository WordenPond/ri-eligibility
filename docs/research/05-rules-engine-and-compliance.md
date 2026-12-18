# 05: Rules Engine Approach and Security/Compliance Architecture

**Project:** Open-source eligibility & enrollment (E&E) system for Rhode Island. Programs: Medicaid (MAGI and non-MAGI/ABD/LTSS), Medicare Savings Programs (MSP), Part D LIS, and SNAP.
**Stack:** PostgreSQL, FastAPI, SQLAlchemy 2.0, Pydantic v2, React/TypeScript. The repo is licensed Apache-2.0.
**Date:** 2026-12-11.

**Conventions.** Every external claim cites a URL. Items marked **[unverified]** come from background knowledge, or from a secondary source I could not confirm against a primary one. Verify those before relying on them. Nothing here is legal advice. Licensing and regulatory conclusions need review by state counsel and the IRS, CMS, FNS and SSA liaisons.

---

## Executive summary

**Rules engine.** Build a **thin, in-house, Apache-2.0 "rules-as-code" layer**:
- Rules are pure, typed **Python** functions.
- Parameters live in an **effective-dated YAML store** in the OpenFisca style. Every value carries a **legal citation** to CFR, RIGL, RICR or a manual section.
- Every evaluation records a **structured explanation trace**.
- Policy cases are expressed as **golden YAML tests**.

Use **PolicyEngine-US** (AGPL-3.0) **only as an out-of-process test oracle** in a separate CI job. Do not use it as a runtime dependency. Do not adopt OpenFisca-core or PolicyEngine-core as the runtime engine, for three reasons:
1. Both are AGPL.
2. Both are designed for microsimulation, not for case determinations with notices and appeals.
3. Their data model (entities and periods) does not match case-management concepts such as verification status, reasonable compatibility, or pending/denied/approved transitions.

Do not adopt a JVM BRMS (Drools/Kogito) or Oracle Intelligent Advisor. They add a second runtime or license lock-in, and our requirements do not need them. **Catala** (Apache-2.0) is worth a pilot for one stable, arithmetic-heavy rule set, such as the SNAP net-income and allotment computation. It is not yet a foundation.

**Compliance.** Design to the **ARC-AMPE AE baseline** (currently v1.04, derived from NIST SP 800-53 Rev 5; the deadline was March 4, 2026). Treat it as a superset, then layer on:
- IRS **Pub 1075** for FTI. The final edition is still Rev. 11-2021. A Rev. 12-2026 draft exists.
- HIPAA. The Medicaid program is a "health plan" and therefore a covered entity.
- The SSA IEA/TSSR.
- FNS 7 CFR 272.1(c).
- RI ETSS policies.

The decisions that matter most are:
- **(a)** Minimize and segregate FTI by IRC §6103 code authority.
- **(b)** Use read-access audit logging for all PII, kept in tamper-evident storage, with 10-year retention for business audit records.
- **(c)** Never let real data into non-production. The RIBridges attacker entered through a non-production VPN.
- **(d)** Use phishing-resistant MFA plus monitored alerting with response SLAs.
- **(e)** Keep a public repo with zero data, zero secrets, and zero environment-specific config, under a hardened supply chain.

---

# PART A: Rules engine approach

## A1. Requirements we evaluate against

| # | Requirement | Why it matters for E&E |
|---|---|---|
| R1 | **Effective dating & retroactivity** | Benefit months are determined by the rules in force for that month. Redeterminations, appeals and corrective actions re-run past months. Policy changes keep arriving, for example: H.R. 1 Medicaid community-engagement requirements, under a CMS IFR effective July 31, 2026 with compliance by Dec 31, 2026/Jan 1, 2027 ([CMS fact sheet](https://cms.gov/newsroom/fact-sheets/medicaid-community-engagement-requirement-certain-individuals-interim-final-rule-comment-period-cms), [Federal Register](https://www.federalregister.gov/documents/2026/06/03/2026-11094/medicaid-program-community-engagement-requirement-for-certain-individuals)). |
| R2 | **Per-rule citation** | Notices must cite the regulation relied on, and appeal hearing officers need the legal basis. |
| R3 | **Explainability trace** | The system must answer "why ineligible?" for notices, worker review and fair hearings. |
| R4 | **Testability with golden cases** | Policy staff write expected outcomes, and CI enforces them. |
| R5 | **Performance** | Interactive determinations should take well under 1 s. Mass redeterminations and COLA runs must process about 300k+ cases in batch (RI Medicaid enrollment is about 309k per [KFF](https://files.kff.org/attachment/fact-sheet-medicaid-state-RI)). |
| R6 | **Non-programmer authoring/review** | Policy analysts must at least be able to *read and sign off*, and ideally edit parameters. |
| R7 | **License compatibility with Apache-2.0** | The project is a public good. Copyleft at runtime constrains vendors and the state. |
| R8 | **Community & longevity** | Bus factor and maintenance. |
| R9 | **Python integration** | One runtime, one deployment, one type system (Pydantic). |

## A2. Options assessed

### A2.1 Hand-coded Python plus a parameter store
- **What it is:** Rules are plain Python, and thresholds live in config or a database table.
- **Pros:**
  - Full control and zero license friction.
  - Fastest execution.
  - Native Pydantic and FastAPI integration.
  - Easiest hiring.
- **Cons:**
  - Without discipline it degrades into opaque `if` trees with no citations, no traces, and dates handled ad hoc.
  - 18F argued that this approach works if you adopt explicit structure, in ["Implementing rules without rules engines"](https://18f.gsa.gov/2018/10/09/implementing-rules-without-rules-engines).
- **Verdict:** This is the right *substrate*, but it needs a small framework on top to supply R1–R4.

### A2.2 OpenFisca
- **What it is:** A Python engine. **Variables** are formulas over entities and periods. **Parameters** are YAML files holding date-keyed values plus `reference` metadata.
- **Adoption:** Used for France's socio-fiscal model and New Zealand's Better Rules work ([NZ digital.govt.nz blog](https://digital.govt.nz/blog/turning-the-rules-of-government-into-code-using-openfisca), [OECD OPSI whitepaper](https://oecd-opsi.org/wp-content/uploads/2022/09/Whitepaper-Attachment-02-About-OpenFisca.pdf)).
- **License:** **AGPL-3.0** ([Digital Public Goods registry](https://www.digitalpublicgoods.net/r/openfisca)).
- **Strengths:**
  - The best existing pattern for effective-dated, cited parameters.
  - YAML test cases.
  - Vectorized numpy evaluation, which is fast for batch.
- **Weaknesses for determinations:**
  - The variable/period model is built for microsimulation.
  - There is no first-class "reason code / failed criterion / verification status" concept.
  - Traces exist (`trace=True`) but are computation graphs, not notice-ready explanations.
  - AGPL applies if we import or modify it.

### A2.3 PolicyEngine-US (fork of OpenFisca via policyengine-core)
- **License:** **AGPL-3.0**. Confirmed from the repo's [LICENSE file](https://raw.githubusercontent.com/PolicyEngine/policyengine-us/main/LICENSE) and the [libraries.io listing](https://libraries.io/pypi/policyengine-us).
- **Rhode Island coverage.** I enumerated this directly from the GitHub tree of `PolicyEngine/policyengine-us@main` on 2026-12-11 ([repo](https://github.com/PolicyEngine/policyengine-us)).
  - **RI-specific modules** (`variables/gov/states/ri/`):
    - `dhs/ccap` (child care)
    - `dhs/liheap`
    - `dhs/ssp` (SSI state supplement)
    - `dhs/works` (RI Works/TANF)
    - `dlt/unemployment_insurance`
    - `eohhs/medicaid`, which is **limited to postpartum/pregnancy coverage and third-party-coverage logic**
    - `hsri/rimap` (HealthSource RI premium assistance)
    - `tax` (income and payroll)
    - About 144 RI test files exist.
  - **RI Medicaid LTSS parameters:** `parameters/gov/hhs/medicaid/eligibility/long_term_care/financial/ri/` contains:
    - the special income limit (300% of the SSI federal benefit rate, citing [210-RICR-50-00-6 §6.4(C)(2)](https://rules.sos.ri.gov/regulations/part/210-50-00-6))
    - medically-needy income level
    - personal needs allowance
    - private-pay facility rates
    - individual resource limit
  - **MAGI Medicaid/CHIP:** These are national formulas with **state-keyed parameter tables**. For example, the adult expansion limit for RI is `1.38`, sourced from **KFF State Health Facts and medicaidscreener.com**, which are secondary sources, rather than the RI State Plan ([adult income_limit.yaml](https://raw.githubusercontent.com/PolicyEngine/policyengine-us/main/policyengine_us/parameters/gov/hhs/medicaid/eligibility/categories/adult/income_limit.yaml)).
  - **MSP (QMB/SLMB/QI) and Part D LIS:** These are national modules with state-limit hooks (`medicare/savings_programs/eligibility/asset/state_limit`, `income/state_general_exclusion`, `part_d/low_income_subsidy/...`). I found no RI-specific MSP files. **[unverified]** whether RI's state-specific MSP disregards are populated in the state-keyed tables.
  - **SNAP:** This is the federal model (`parameters/gov/usda/snap`, 108 YAML files) with state-keyed SUAs, BBCE via `categorical_eligibility.yaml`, and ABAWD waivers. No RI-specific SNAP directory exists.
- **Accuracy for determinations vs screening:**
  - PolicyEngine positions itself as a policy-analysis and microsimulation tool, and its household outputs carry an "estimates only; do not confer benefit eligibility" caveat (reported secondhand by [Society in Silico](https://societyinsilico.pages.dev/book/the-household-view); exact wording **[unverified]**).
  - Structurally it **cannot** make determinations. It does not model verification, reasonable compatibility, budget-period rules for mid-month changes, or retroactive coverage months. MAGI household composition edge cases under 42 CFR 435.603 and RI-specific 1115 waiver categories are only partly covered.
  - Under 42 CFR 435.603, many RI Medicaid services are delivered under an 1115 demonstration ([RI OHIC report](https://ohic.ri.gov/sites/g/files/xkgbur736/files/2023-05/Social%20and%20Human%20Service%20Programs%20Review%20Final%20Report%20%232%20Eligiblity%20and%20Process.pdf)).
  - **Verdict:** **Screening-grade**. It is excellent as an independent **cross-check oracle** and as a source of parameter values and citations to *verify* against primary law. It is not suitable as the determination engine.
- **AGPL implications:**
  - Importing `policyengine_us` into our Python process and distributing the result (or offering it over a network) would very likely make the combined work subject to AGPL §13. Vendors and the state would then have to publish all modifications served to users.
  - Running unmodified PolicyEngine in a **separate process** (its own container, or its public API) and comparing results in CI is **mere aggregation / arm's-length communication**. That keeps our code Apache-2.0. **[unverified: counsel review]**
  - Copying PolicyEngine **parameter values and citations** is a different question. Facts and legal values are generally not copyrightable. The YAML files as expressive works are AGPL, so **re-derive values from the primary source and cite the primary source**. Do not copy the files.

### A2.4 DMN decision tables (OMG standard)
- **Engines:**
  - **Apache KIE (Drools/Kogito)** is now under the ASF. 10.0.0 shipped December 2024, 10.1.0 in July 2025 with DMN 1.5, and 10.2.0 in April 2026 with DMN 1.6 ([KIE 10.1.0 release](https://kie.incubator.apache.org/blog/kie_10_1_0_release), [KIE history](https://kie.apache.org/about/history), [KIE DMN](https://kie.apache.org/drools/dmn/)). It is Apache-2.0 but runs on the **JVM**.
  - **Camunda** has a DMN engine, also on the JVM. Camunda 8 licensing is restrictive for production self-managed use **[unverified]**.
  - **Python:**
    - [pyDMNrules](https://pypi.org/project/pyDMNrules) reads DMN from Excel or XML. It has a single maintainer.
    - [cDMN](https://cdmn.readthedocs.io/en/latest/) is GPLv3 (incompatible).
    - [ruly-dmn](https://pypi.org/project/ruly-dmn/) is very limited.
    - [zen-engine](https://pypi.org/project/zen-engine/0.5.0) is GoRules JDM, not DMN. It is a Rust core with Python bindings, MIT **[unverified license]**.
- **Strengths:**
  - Tables are readable by policy staff (R6).
  - It is a standard notation.
  - FEEL expressions are a natural fit for categorical lookups such as "which MSP tier".
- **Weaknesses:**
  - Poor fit for iterative computations (MAGI household construction, deeming, SNAP shelter deduction caps).
  - There is no native effective dating; you need table versioning.
  - Citations live in annotations only.
  - Python engines are immature.
  - A JVM sidecar doubles the ops and ATO surface.
- **Verdict:** Use the **DMN-style tabular *presentation*** (render parameter and decision tables for review). Do not use a DMN runtime.

### A2.5 Commercial BRMS: IBM ODM, Oracle Intelligent Advisor (formerly OPA)
- **Oracle Intelligent Advisor:**
  - Lets policy staff author rules in **natural-language Word/Excel** documents. It is marketed for benefit eligibility and calculations ([Oracle docs](https://docs.oracle.com/en/cloud/saas/intelligent-advisor/using-policy-modeling/Content/Guides/Get_started_with_Policy_Modeling.htm), [features](https://oracle.com/cx/service/intelligent-advisor/intelligent-advisor-features)).
  - It historically shipped a sample SNAP rulebase in Siebel Public Sector ([Siebel guide](https://docs.oracle.com/cd/E14004_01/books/PublicSector/PublicSector_BenCaseMgmt4.html)).
  - Use by many state IE systems is widely reported **[unverified: no authoritative count found]**.
- **IBM ODM:** A JVM BRMS with business-user rule authoring **[unverified for any RI usage]**.
- **Verdict:** Proprietary, so neither can ship in an Apache-2.0 public repo. Costly, and they create vendor lock-in. That is the opposite of the project's purpose. **Reject.**

### A2.6 Catala
- **What it is:** A literate DSL from Inria in which code is interleaved with statutory text. It is designed so that lawyers can review it, and it is **Apache-2.0** ([GitHub](https://github.com/catalalang/catala), [paper](https://www.microsoft.com/en-us/research/publication/catala-a-programming-language-for-the-law/)). The repo itself says "the compiler is yet unstable."
- **Adoption:** Used with the French tax and family-benefits administrations **[unverified: specific DGFiP/CNAF production status]**.
- **Backends:** Compiles to OCaml, Python, C and others **[unverified: current Python backend maturity]**.
- **US benefits work:** I found no production US agency use. A third-party repo (`navapbc/lockpicks-xlator-plugin`, listed on [ecosyste.ms](https://awesome.ecosyste.ms/projects/github.com%2Fnavapbc%2Flockpicks-xlator-plugin)) describes an LLM pipeline that emits Catala for a SNAP eligibility module. Its status and maintenance are **[unverified]**.
- **Strengths:**
  - Best-in-class R2 (citations) and R6 (lawyer review).
  - Default-logic semantics match the "general rule plus exceptions" structure of statutes.
- **Weaknesses:**
  - Small community, unstable compiler, and an OCaml toolchain in CI.
  - Explanation traces still need engineering.
  - Effective dating is handled by scope or version conventions.
- **Verdict:** **Pilot** for one bounded computation, with generated Python wrapped by our trace layer. Do not make it the foundation.

### A2.7 Rules-as-Code ecosystem and prior art
- **Beeck Center / Digital Benefits Network Rules as Code Community of Practice** ([interest area](https://digitalgovernmenthub.org/get-involved/rules-as-code-interest-area/)). Its outputs include:
  - *Benefit Eligibility Rules as Code* (2022)
  - *Exploring Rules Communication* (2023)
  - *Cross-Sector Insights* (2024)
  - the Policy2Code challenge (2024)
  - *AI-Powered Rules as Code* (March 2025)
  - 2025–2026 briefs on state IEE systems and H.R. 1 responses

  It aims for an open, standard syntax. **Join it and publish our parameter schema there.**
- **18F Eligibility APIs Initiative (2017–2020, 10x-funded).** It built a SNAP prototype API and calculator and chose a pre-screener as the low-risk entry point. It showed users the logic steps behind their result ([18F 2020](https://18f.gsa.gov/2020/05/12/rapid-implementation-of-policy-as-code), [18F 2018](https://18f.gsa.gov/2018/10/16/exploring-a-new-way-to-make-eligibility-rules-easier-to-implement), [18F 2021](https://18f.gsa.gov/2021/03/31/18f-public-benefits-portfolio-reflects-on-the-last-year)). Note that 18F itself was eliminated in March 2025 **[unverified]**.
- **HHS IDEA Lab `medicaid_eligibility`.** A **BSD-3** Ruby on Rails MAGI rules engine and API. It takes no PII, is "a reference implementation… not used in any federal systems," and has 1,195 commits ([GitHub](https://github.com/HHSIDEAlab/medicaid_eligibility)). Its **MAGI test cases** are useful as golden-test seeds; the BSD license is compatible.
- **CMS** publishes MAGI methodology implementation guides ([MACPro IG](https://www.medicaid.gov/sites/default/files/2021-01/macpro-ig-magi-based-methodologies.pdf), [CMS MAGI income guide](https://CMS.gov/marketplace/technical-assistance-resources/income-eligibility-using-magi-rules.pdf)). I found no open-sourced HealthCare.gov or FFM eligibility engine **[unverified]**.
- **Nava.** Took part in Policy2Code 2024 with an LLM Medicaid/CHIP application assistant, finding that "responses… still required verification by humans" ([Policy2Code recap](https://digitalgovernmenthub.org/publications/policy2code-demo-day-recap/)). Nava Labs has also run SNAP document-review experiments ([Nava case study](https://www.navapbc.com/case-studies/ai-tools-public-benefits)).
- **Code for America.** Runs GetCalFresh, a SNAP screener and integrated benefits work **[unverified: specific open rules repos]**.
- **LLM-assisted rules extraction (2024–2026).** The Beeck/MDI *AI-Powered Rules as Code* study (published March 2025) tested GPT-4o, ChatGPT and Gemini on SNAP and Medicaid across 7 states ([summary](https://digitalgovernmenthub.org/publications/ai-powered-rules-as-code-experiments-with-public-benefits-policy-summary/)). Findings:
  - Plain prompting scored **0% accuracy on numerical rules** (income and asset limits). RAG helped.
  - "Structured templates are essential."
  - Generated code was "poorly designed."
  - Models were confidently wrong.

  **Implication:** use LLMs only to *draft* parameter YAML and citations, constrained to our schema. A human must sign off, and the result must pass golden tests and a PolicyEngine diff.

## A3. Comparison matrix

Scale: ● strong, ◐ partial, ○ weak or absent.

| Criterion | Hand-coded Python (bare) | **Recommended: Python + dated YAML + trace framework** | OpenFisca-core | PolicyEngine-US | DMN (KIE/Drools) | DMN (Python libs) | Oracle IA / IBM ODM | Catala |
|---|---|---|---|---|---|---|---|---|
| R1 Effective dating / retro | ○ ad hoc | ● date-keyed params + rule-version ranges | ● | ● | ◐ table versioning | ○ | ◐ (OIA supports temporal reasoning **[unverified]**) | ◐ by convention |
| R2 Per-rule citation | ○ | ● required schema field, CI-enforced | ◐ `reference` on params | ◐ params cited, often secondary (KFF) | ◐ annotations | ○ | ◐ in Word docs | ● literate |
| R3 Explanation trace | ○ | ● reason codes + criteria tree + inputs | ◐ computation trace | ◐ | ◐ hit-policy trace | ◐ | ● (decision reports) | ◐ (needs work) |
| R4 Golden tests | ◐ pytest | ● YAML cases + pytest + oracle diff | ● YAML tests | ● | ◐ | ◐ | ◐ | ● |
| R5 Performance | ● | ● (vectorize batch later if needed) | ● vectorized | ● | ● | ◐ | ● | ● compiled |
| R6 Non-programmer review | ○ | ◐→● rendered tables, citations, plain-English rule docs; params editable by PR | ◐ YAML | ◐ | ● | ● (Excel) | ● Word/Excel | ● legal text |
| R7 Apache-2.0 compatible | ● | ● | **○ AGPL** | **○ AGPL** | ● Apache-2.0 | ◐ (pyDMNrules OK; cDMN GPL) | **○ proprietary** | ● Apache-2.0 |
| R8 Community | n/a | ◐ (ours + RaC CoP) | ● | ● very active | ● ASF | ○ | ● vendor | ◐ research |
| R9 Python integration | ● | ● | ● | ● | ○ JVM sidecar | ● | ○ | ◐ codegen |
| Fit for **determinations** (vs screening) | ◐ | ● | ◐ | ○ screening-grade | ● | ◐ | ● | ◐ |

## A4. Recommendation (hybrid)

**Architecture: "OpenFisca-style data, our own engine."** All components below are Apache-2.0, inside `eligibility/rules/`.

1. **Parameter store: YAML in Git, loaded into Postgres at deploy.** The `effective` date-range value schema is OpenFisca-compatible in shape, so the community recognizes it:
   ```yaml
   # params/snap/gross_income_limit_pct_fpl.yaml
   id: snap.gross_income_limit_pct_fpl
   description: SNAP gross income limit as % of FPL (non-BBCE)
   unit: ratio
   values:
     - effective: 2008-10-01
       value: 1.30
       citation: { source: "7 CFR 273.9(a)(1)", url: "https://www.ecfr.gov/current/title-7/section-273.9" }
     - effective: 2024-10-01      # RI BBCE value goes in snap.bbce.* params
       value: 1.30
       citation: { ... }
       approved_by: "DHS Policy Office"   # sign-off metadata
       change_ref: "PR #123 / policy memo 2024-17"
   ```
   - CI **fails** if any value lacks a `citation`, or if an effective date overlaps another.
   - **Bitemporal storage:** *valid time* (when the law applies) is kept separate from *transaction time* (when we learned or encoded it). Corrections to past parameters must then never silently change past determinations; a reprocess is explicit.

2. **Rules as typed Python functions** (Pydantic in, Pydantic out), registered with metadata:
   ```python
   @rule(id="snap.gross_income_test", program="SNAP",
         citation="7 CFR 273.9(a)(1)", effective=("2008-10-01", None))
   def gross_income_test(hh: SnapHousehold, p: Params) -> Criterion:
       limit = p["snap.gross_income_limit_pct_fpl"] * fpl(hh.size, p)
       return Criterion.compare(hh.gross_income, "<=", limit,
                                reason_fail="SNAP-GI-01")
   ```
   - Rules may carry `effective` ranges, so a new version can coexist with the old one.
   - The evaluator picks the version by **benefit month**, not by today's date.

3. **Explanation trace as a first-class output.** Each determination returns:
   - a tree of `Criterion` results (pass/fail/unknown/pending-verification)
   - the inputs consumed, with their evidence source (self-attested, Hub, SVES, etc.)
   - the parameter values used, with citations
   - reason codes mapped to **notice templates** (multilingual)

   Persist the trace with a `ruleset_version` (git SHA) and a `param_snapshot_hash` for appeals. A hearing officer can then replay the exact determination.

4. **Golden tests:**
   - Policy-authored YAML cases in the style of OpenFisca tests: household, benefit month, expected outcome, expected reason codes.
   - pytest property tests for monotonicity, for example "more income never increases SNAP allotment except across deduction thresholds".
   - Seed MAGI cases from the HHS IDEA Lab repo (BSD-3).

5. **PolicyEngine-US as an oracle, out-of-process only:**
   - A separate CI job runs a pinned, unmodified `policyengine-us` container (or the public PolicyEngine API).
   - It feeds synthetic households through both engines and **reports diffs** without gating merges. Known, documented divergences go in an allow-list.
   - It never runs in production and is never imported by our package. The AGPL boundary is documented in `docs/licensing.md`.

6. **Authoring and review for non-programmers:**
   - Auto-generate a **policy manual site** from rule metadata and parameter YAML, with tables in DMN-style decision-table layout.
   - Policy staff edit YAML parameters through PRs (GitHub web editor), with CODEOWNERS requiring Policy plus Engineering approval.
   - Rule logic changes stay engineer-authored and policy-reviewed.

7. **Catala pilot (optional, phase 2):**
   - Encode the SNAP net income / shelter deduction / allotment chain (7 CFR 273.9–273.10) in Catala.
   - Generate Python and wrap it in the same `@rule` and trace interface.
   - Compare it with the Python implementation in CI. Keep it if lawyers find review materially easier.

8. **LLM assistance:**
   - Allowed for drafting parameter YAML, citations, and test cases from RI policy manuals.
   - Every LLM-produced item is tagged `provenance: llm-draft` until a human approver signs off.
   - Never used at runtime for determinations, per Beeck/MDI findings ([source](https://digitalgovernmenthub.org/publications/ai-powered-rules-as-code-experiments-with-public-benefits-policy-summary/)).

**Primary-source parameter priorities for RI:**
- 42 CFR 435 (Medicaid eligibility)
- 7 CFR 273 (SNAP)
- 210-RICR-50 (RI Medicaid LTSS) ([example](https://rules.sos.ri.gov/regulations/part/210-50-00-6))
- the RI Medicaid State Plan and 1115 waiver
- the RI DHS SNAP manual (218-RICR) **[unverified section numbering]**
- SSA/CMS annual COLA, FPL and MSP/LIS figures

---

# PART B: Security and compliance architecture

## B1. Regulatory landscape (status as of Dec 2026)

| Regime | Applies because… | Current status / key facts | Source |
|---|---|---|---|
| **CMS ARC-AMPE** (Acceptable Risk Controls for ACA, Medicaid, and Partner Entities). Successor to **MARS-E 2.2** | A state Medicaid agency is an ACA Administering Entity ("Exchanges ... state Medicaid agencies, state CHIP agencies", Vol I §1.3.2) and must comply with Vol II; authority ACA §1411(g), FISMA, 45 CFR 155.260(e). The Hub connection is documented in an ISA, with a CMA/IEA by data type (Vol I §4.1). | **Official text (#57): v1.02 only.** cms.gov publishes Vol I v1.02 (April 10, 2025) and the AE Vol II workbook v1.02 ("ARC AMPE AE Mandatory Control Baseline", **402 controls**, XLSX, no account needed; no OSCAL). v1.0 released March 4, 2025; compliance date **March 4, 2026**. v1.03 (Oct 23, 2025) and v1.04 (Nov 20, 2025) are not public; supporting AE documents are on CMS zONE, which needs an account. **Confirmed in v1.02:** AC-11 15-minute lock; AC-02(03) disable non-consumer accounts inactive 60 days; IR-02(03) breach training (already in v1.02, not new in v1.03); AU-04 90 days' storage; AU-11 "retain audit records for ninety (90) days and archive old records for ten (10) years" (45 CFR 155.1210), for **all** audit records; IR-06 report incidents to CMS "within one (1) hour of discovery". **v1.02 differs from the vendor's account of later versions:** SA-08(31) requires "a Security Impact Analysis (SIA) and a Privacy Impact Assessment (PIA)" for all changes (v1.03: SIA only, secondary); IA-12(01) supervisor authorization "required for all accounts including ... consumer accounts" (v1.03: not for proofed consumers, secondary). **Secondary only:** 15-month consumer inactivity (v1.03); IT logs 1 year / business records 10 years offline (v1.04). Where they differ this project follows the stricter reading until the State supplies v1.04. | [Vol I v1.02](https://www.cms.gov/files/document/arc-ampe-vol-1-v102-508-5cr-04112025.pdf), [Vol II AE v1.02](https://www.cms.gov/files/document/arc-ampevol2sspp-aca-aev102-50803212025.xlsx), [CMS page](https://www.cms.gov/marketplace/resources/regulations-guidance#arc-ampe), [CMS MES certification guidance](https://cmsgov.github.io/CMCS-DSG-DSS-Certification/Conditions%20for%20Enhanced%20Funding/Security%20and%20Privacy); secondary: [Coalfire v1.03](https://coalfire.com/the-coalfire-blog/cms-releases-arc-ampe-ae-version-1-03), [v1.04](https://coalfire.com/the-coalfire-blog/cms-releases-arc-ampe-ae-version-1-04) |
| **IRS Pub 1075** (FTI) | **Triggered when the system receives FTI.** For Medicaid this happens via IRC §6103(l)(21) (IRS income data from the **CMS Federal Data Services Hub** for MAGI verification). Medicaid, SNAP and TANF can also receive FTI under §6103(l)(7) (for example IEVS/BEER/unearned-income data). | The **final edition is still Rev. 11-2021** (the IRS Safeguards page was reviewed Jun 28, 2026). A **Rev. 12-2026 draft** is published. Secondary sources report it adds an AI section and tighter contractor and cloud rules, and that it takes effect 6 months after finalization. Integrated Eligibility Systems: FTI must be **segregated by code authority** in both back end and front end; personnel see only FTI under their agency's authority; **§6103(l)(7) recipients may not contract for services giving contractors FTI access**; 45-day notice to the IRS before contractor re-disclosure; FIPS 140-validated crypto; an annual SSR. | [IRS Safeguards](https://www.irs.gov/privacy-disclosure/safeguards-program), [Pub 1075 PDF](https://www.irs.gov/pub/irs-pdf/p1075.pdf), [Draft Rev 12-2026](https://www.irs.gov/pub/irs-dft/p1075--dft.pdf), [IES guidance](https://www.irs.gov/privacy-disclosure/protecting-federal-tax-information-fti-in-integrated-eligibility-systems-ies), [Cloud](https://www.irs.gov/privacy-disclosure/cloud-computing-environment), [ACA notices](https://www.irs.gov/privacy-disclosure/safeguarding-federal-tax-information-fti-in-aca-printed-notices), [encryption](https://www.irs.gov/privacy-disclosure/encryption-requirements-of-publication-1075) |
| **HIPAA Security & Privacy Rules** | The **Medicaid program under Title XIX is a "health plan"** (45 CFR 160.103), so the Medicaid agency is a covered entity. A multi-program state agency typically designates itself a **hybrid entity** (45 CFR 164.103/164.105). Whether RI's E&E function sits in the health-care component is a state designation **[unverified for RI]**. Vendors are business associates. | Security Rule NPRM (Jan 2025) proposed mandatory MFA, encryption and asset inventory **[unverified: finalization status in 2026]**. HIPAA documentation retention is 6 years (45 CFR 164.316(b)(2)) **[unverified cite check]**. | [45 CFR 160.103](https://www.law.cornell.edu/cfr/text/45/160.103) |
| **SSA data exchange** (IEA/CMA + **TSSR**) | SSN, citizenship, SSI/RSDI, and quarters verification for Medicaid, MSP and LIS (Hub, SVES, BENDEX, SDX **[unverified list for RI]**). | The TSSR is SSA's minimum control set for exchange partners. It mirrors NIST and is attached to the IEA. SSA conducts **triennial compliance reviews**, and a new partner must have an approved Security Design Plan before receiving data. The latest public copy found is **TSSR v8.50 (Oct 2019)**; get the current version from the SSA POC. | [SSA data exchange security](https://ssa.gov/dataexchange/security.html), [TSSR v8.50 (IL copy)](https://hfs.illinois.gov/content/dam/soi/en/web/hfs/sitecollectiondocuments/ieafattachment4tssrv850final10022019.pdf), [IL SSA agreements](https://hfs.illinois.gov/info/legal/ssaagreements.html) |
| **FNS SNAP confidentiality**, 7 CFR 272.1(c) | SNAP household information | Use and disclosure are limited to "persons directly connected with the administration or enforcement" of the Act, plus listed programs, auditors, and law enforcement on written request. **Retention is ≥3 years from the month of origin** (272.1(f)); IPV disqualification records are kept longer. | [7 CFR 272.1](https://www.law.cornell.edu/cfr/text/7/272.1) |
| **NIST SP 800-53 Rev 5 / 53B Moderate** | The basis for ARC-AMPE, Pub 1075, TSSR, and RI ETSS policies | Rev 5, with **Release 5.2.0 issued Aug 27, 2025**, including OSCAL content. | [NIST SP 800-53r5](https://csrc.nist.gov/pubs/sp/800/53/r5/final) |
| **FedRAMP** (hosting) | Pub 1075 and ARC-AMPE expect authorized cloud services. | **FedRAMP 20x**: Phase 2 Moderate pilot ended Mar 2026 (8 authorizations). The 2026 Consolidated Rules make 20x the main path. **"Class C" replaces Moderate.** New Rev5 applications end around June 11, 2027 (vendor source). | [FedRAMP 20x timeline](https://fedramp.gov/20x/timeline/), [FedRAMP at 15 (Dec 9, 2026)](https://www.fedramp.gov/2026-12-09-fedramp-at-15/), [certification paths](https://www.fedramp.gov/2026-07-30-fedramp-certification-paths-are-heating-up/), [Secureframe roadmap](https://secureframe.com/blog/fedramp-20x-roadmap) |
| **ADA Title II web rule** (DOJ, 28 CFR 35 subpart H) | State government | **WCAG 2.1 AA.** DOJ's interim final rule of **Apr 20, 2026** extended deadlines to **Apr 26, 2027** (population ≥50k, which includes the State of RI) and **Apr 26, 2028** (smaller entities). | [ADA.gov](https://www.ada.gov/title-ii-web-rule/), [Duane Morris](https://www.duanemorris.com/alerts/doj_extends_ada_title_ii_digital_accessibility_deadlines_one_year_0426.html), [ADA Title III blog](https://www.adatitleiii.com/2026/04/doj-extends-ada-title-ii-website-accessibility-deadlines-for-governmental-entities-but-litigation-and-compliance-risks-remain/) |
| **HHS Section 504** (45 CFR 84.84) | The Medicaid agency receives HHS funds. | WCAG 2.1 AA. An interim final rule of **May 2026** extended deadlines to **May 11, 2027** (≥15 employees) and May 10, 2028 (smaller). | [Federal Register 2026-09266](https://www.federalregister.gov/documents/2026/05/11/2026-09266/extension-of-compliance-dates-for-nondiscrimination-on-the-basis-of-disability-accessibility-of-web), [HHS press](https://www.hhs.gov/press-room/hhs-extends-mobile-and-web-accessibility-deadline.html) |
| **Section 508** | Applies to federal agencies directly. States adopt it via contract or policy, and CMS funding conditions reference it **[unverified]**. | Use WCAG 2.1 AA as the superset target. Aim for 2.2 AA where cheap. | |
| **Language access**: Title VI (LEP), ACA §1557 (45 CFR 92) | Federal financial assistance and health programs | §92.11 requires a notice of availability of language assistance in English plus the **top 15 LEP languages in the state**, attached to applications, notices, etc. Parts of the 2024 rule are affected by litigation, so check HHS OCR. SNAP has its own bilingual requirements at 7 CFR 272.4(b) **[unverified cite]**. | [45 CFR 92.11](https://www.law.cornell.edu/cfr/text/45/92.11), [2024 final rule](https://www.govinfo.gov/content/pkg/FR-2024-05-06/html/2024-08711.htm), [Morgan Lewis](https://www.morganlewis.com/blogs/healthlawscan/2025/01/affordable-care-act-section-1557-new-language-accessibility-requirements), [HHS LEP](https://www.hhs.gov/civil-rights/for-individuals/section-1557/fs-limited-english-proficiency/index.html) |
| **RI Identity Theft Protection Act** (RIGL 11-49.3) | RI residents' personal information | Risk-based security program (§11-49.3-2). Breach notice: **state and municipal agencies within 30 days** of confirmation (others 45). Notify the AG and credit bureaus if more than 500 residents are affected. HIPAA-compliant entities are deemed compliant (per law-firm summaries). | [RIGL 11-49.3-4](https://webserver.rilegislature.gov/Statutes/TITLE11/11-49.3/11-49.3-4.HTM), [Lewis Brisbois](https://lewisbrisbois.com/privacy/US/Rhode%20Island/data-breach), [Troutman](https://troutman.com/images/content/3/2/320257/Rhode-Island-StateBreachNotificationMap.pdf) |
| **RI ETSS / Division of IT security policies** | State system | NIST CSF / 800-53-aligned policy family. Example: ETSS Policy 10-16 Physical & Environmental Security (rev. 11/2022). | [ETSS Cybersecurity](https://etss.ri.gov/cybersecurity), [ri.gov policy index](https://www.ri.gov/app/doa/policies/), [ETSS 10-16 PDF](https://rigov-policies.s3.amazonaws.com/ETSS_Policy_10-16_Physical_and_Environmental_Security__PE_.pdf) |

### B1.1 RIBridges breach (2024): lessons that drive design
**Facts** (CrowdStrike forensic findings as released by the State in May 2025):
- **July 2, 2024:** The attacker used **unauthorized Deloitte credentials to log into a *non-production* VPN** with a non-privileged account. It was undetermined whether MFA was bypassed.
- The attacker then used RDP to an app server, moved laterally, escalated privileges, harvested credentials, and **installed a commercial remote-monitoring tool for persistence**.
- The attacker accessed **28 systems** and **exfiltrated to an external cloud storage provider** from July to November 28, 2024.
- **Hundreds of firewall-portal alerts across 15 systems went unaddressed.**
- About **644,401 people** were affected. About 114k people were wrongly notified, and about 107k affected people were initially missed.
- The breach was detected only after Brain Cipher's leak-site claim (Dec 2024).
- Deloitte paid $5M toward costs. Later settlement figures vary by source.

Sources: [TechTarget](https://www.techtarget.com/healthtechsecurity/news/366624210/Rhode-Island-publishes-RIBridges-hack-investigation-details), [Ocean State Media](https://www.oceanstatemedia.org/news-and-culture/ribridges-firewall-worked-but-forensic-report-says-hundreds-of-alarms-went-unnoticed?p=21), [Governor's release](https://governor.ri.gov/press-releases/third-party-findings-ribridges-data-breach-released), [Cybersecurity Dive](https://www.cybersecuritydive.com/news/deloitte-5m-rhode-social-services/739309/), [GovInfoSecurity](https://www.govinfosecurity.com/rhode-island-slams-deloitte-over-ribridges-data-breach-a-28416).

**Design lessons:**
1. **Non-production must contain no real PII** (synthetic data only) and must be **network-isolated from production**, with no shared VPN, no shared AD domain, and no trust paths.
2. **Phishing-resistant MFA** (FIDO2/PIV) on every remote and admin path, vendor accounts included. Use short-lived, just-in-time privileged access.
3. **Alerting is only as good as triage.** Define detections as code, route them to a 24×7 SOC with **contractual response SLAs**, and track MTTA/MTTR as a reported KPI to the state.
4. **Egress control:** default-deny outbound, block consumer cloud storage, and treat RMM tools as application-allowlist exceptions only.
5. **Data inventory per record per system** so that breach scoping is exact. The misnotification errors came from not knowing whose data lived in which files.
6. **Minimize bulk data at rest:** no ad-hoc file shares or CSV extracts. Exports must be logged, encrypted, and expiring.
7. **The state owns the keys and the logs**, not the vendor. Use customer-managed KMS keys and a state-controlled SIEM tenant.

## B2. Data classification (drives everything)

| Class | Examples | Regimes | Handling |
|---|---|---|---|
| **FTI** | IRS income from the Hub (§6103(l)(21)); IEVS/BEER IRS data (§6103(l)(7)) | Pub 1075 + all below | Separate schema/DB and separate KMS key per code authority. ABAC by code authority. No contractor access for (l)(7). Labeled in UI, notices and exports. **Prefer not persisting raw FTI:** store the verification outcome ("income verified within reasonable compatibility: yes/no") plus a pointer, and treat the raw response as transient where policy allows **[design choice; confirm with IRS Safeguards]**. |
| **SSA-provided data** | SSN verification, SSI/RSDI amounts, quarters | IEA/TSSR | Tagged `source=SSA`. Use restricted to the IEA purpose. Logged. |
| **PHI** (Medicaid) | Disability determinations, LTSS functional assessments, pregnancy, medical bills for spend-down | HIPAA | Minimum-necessary role scoping. |
| **SNAP case data** | Household composition, income, ABAWD status | 7 CFR 272.1(c) | Use limited to persons connected with administration. Separate disclosure log. |
| **PII (general)** | Name, DOB, SSN, address | RIGL 11-49.3 + all above | Field-level encryption for SSN and bank account numbers. Tokenize SSN for joins. |
| **Public** | Rules, parameters, code, synthetic data | none | Lives in the public repo. |

Implement classification as **column-level metadata** in SQLAlchemy models (e.g., `info={"class": "FTI", "authority": "6103(l)(21)"}`). It drives:
- automatic audit hooks
- serializer redaction in Pydantic (`exclude` by role)
- log scrubbing
- export controls
- the data inventory report

## B3. Compliance controls checklist mapped to architecture decisions

Control IDs are NIST 800-53 Rev 5 families as used by ARC-AMPE.

| # | Control area (800-53) | Requirement source(s) | Architecture decision | Owner / evidence |
|---|---|---|---|---|
| 1 | **AC-2, AC-2(3), AC-11, AC-12** account management, inactivity, session lock | ARC-AMPE v1.02 (60-day non-consumer disable, 15-minute lock); v1.03 15-month consumer disable (secondary only) | IdP (state Entra/Okta) with SCIM provisioning. A nightly job disables inactive worker accounts at 60 days and consumer accounts at 15 months. Frontend idle lock at 15 minutes; server session TTL. | IdP config in IaC; disable-job logs |
| 2 | **AC-3, AC-6** least privilege, ABAC | Pub 1075 IES (FTI by code authority), 272.1(c), HIPAA minimum necessary | Policy engine (OPA/Cedar, or an in-app policy module) evaluating role, program assignment, data class, code authority and case assignment. Postgres **row-level security** as defense in depth; separate DB roles for FTI schemas. | Policy-as-code tests |
| 3 | **IA-2(1)(2), IA-2(8)** MFA, phishing-resistant | ARC-AMPE; RIBridges lesson | FIDO2/PIV for workers and admins. Consumers get MFA (TOTP/passkeys) after identity proofing. **No password-only VPN; use ZTNA instead.** | IdP policy export |
| 4 | **IA-12** identity proofing | ARC-AMPE v1.02 IA-12(01): supervisor or sponsor authorization for all accounts, consumers included (v1.03 drops it for proofed consumers, secondary only) | Remote proofing at NIST 800-63-3/4 IAL2 via a state or vendor service, or Login.gov if available to states **[unverified]**. | Proofing vendor ATO |
| 5 | **AU-2, AU-3, AU-12** audit events, **including reads** | ARC-AMPE; HIPAA 164.312(b); Pub 1075 (FTI access logging) | **Read-access audit middleware:** every API response containing classified fields emits `{actor, role, on_behalf_of, action, resource_type, resource_ids, fields_classes, purpose/case_id, code_authority, ip, request_id, ts}`. Emitted from the **serializer layer**, so new endpoints are covered automatically. Includes search queries (query terms hashed) and bulk exports. | Audit schema doc; coverage test asserting every route carrying PII emits events |
| 6 | **AU-4, AU-11** storage capacity and retention | ARC-AMPE v1.02 AU-11: all audit records 90 days online, archived **10 years** (45 CFR 155.1210); v1.04 1-year IT / 10-year business split is secondary only; Pub 1075 audit retention **[unverified: 7 years]**; HIPAA documentation 6 years | Write-once object storage (S3 Object Lock in compliance mode or equivalent) with 10-year lifecycle on business audit records. SIEM hot tier 90 days. | Bucket policy IaC |
| 7 | **AU-9, AU-10** protection and non-repudiation | ARC-AMPE | Audit stream goes to a **separate account/tenant** the app cannot write to except by append. Hash-chained batches with signed digests. | Integrity verification job |
| 8 | **AU-6, SI-4, IR-4** monitoring and response | ARC-AMPE; Pub 1075; RIBridges lesson | SIEM owned by the state. Detections as code (UEBA: a worker viewing an unusual number of cases, VIP or employee-record access, after-hours FTI access). **On-call SLA:** critical alerts acknowledged within 15 minutes. | Runbooks; alert MTTA metrics |
| 9 | **IR-6, IR-2(3)** breach reporting and training | ARC-AMPE (IR-02(03) new); Pub 1075 (IRS/TIGTA notification **[unverified: 24-hour rule in 11-2021]**); RIGL 11-49.3 (30 days for agencies); HIPAA breach rule (60 days); CMS reporting within 1 hour of discovery (ARC-AMPE v1.02 IR-06, confirmed) | Incident playbook with a **per-regime notification matrix**. Record-level data lineage so affected individuals can be enumerated exactly. | Tabletop exercise reports |
| 10 | **SC-8, SC-13, SC-28** encryption | Pub 1075 (FIPS 140-validated), ARC-AMPE | TLS 1.2+ with FIPS modules (FIPS-enabled base images; Postgres on a FIPS-validated cloud service). AES-256 at rest with **customer-managed KMS**. Envelope field encryption for SSN, bank data and FTI blobs. | Crypto inventory |
| 11 | **SC-7** boundary protection and egress | ARC-AMPE; RIBridges lesson | Private subnets, no public DB. Default-deny egress with an allowlist (Hub, SSA, IdP, notice vendor). WAF. **Non-prod in a separate account/VPC with no peering to prod.** | Network diagrams in SSP |
| 12 | **CM-2, CM-6, CM-7, CM-8** baselines and inventory | ARC-AMPE; Pub 1075 (SCSEM checks) | Everything in IaC (Terraform/OpenTofu). CIS/STIG-hardened images. Drift detection. Automated asset inventory. | IaC repo (private overlay) |
| 13 | **SA-8(31), CM-4** security impact analysis | ARC-AMPE v1.02 (an SIA and a PIA for every change; v1.03 SIA only, secondary) | A PR template section labeled "Security impact," required for changes to auth, data classes, crypto or integrations. CODEOWNERS for security review. | PR history |
| 14 | **SA-11, SA-15, SR-3, SR-4** dev security and supply chain | ARC-AMPE SR family; OpenSSF | See §B4: SAST, DAST, SCA, SBOM, signing, Scorecard. | CI artifacts |
| 15 | **CA-2, CA-7, CA-8** assessment, ConMon, pentest | ARC-AMPE (more effectiveness testing than MARS-E, per Coalfire); IRS onsite reviews; SSA triennial | Independent assessor before go-live. Annual pentest. Monthly ConMon/POA&M. Write the SSP in **OSCAL** so it stays version-controlled. | OSCAL SSP |
| 16 | **PL-2** SSP; **PT** family / **RA-8** PIA | ARC-AMPE Vol II SSP template; E-Gov/state PIA | Public repo holds a *template* control-implementation narrative for code-level controls. The state's private overlay holds environment specifics. | OSCAL component definitions published upstream |
| 17 | **MP-6, SI-12** sanitization and retention | 7 CFR 272.1(f) (SNAP ≥3 yrs); Medicaid records (42 CFR 431.17; federal grant record retention 3 yrs under 2 CFR 200.334 **[unverified applicability]**); ARC-AMPE 10-year business audit; RI State Archives schedules **[unverified]**; Pub 1075 FTI destruction | **Retention engine:** a per-record-class policy table (citation-backed, same YAML pattern as rules), legal-hold flags, and scheduled purge with a purge audit. FTI purged as soon as no longer needed. | Retention policy YAML + purge logs |
| 18 | **PS-3, PS-6, AT-2/3** personnel | Pub 1075 (background checks, annual disclosure awareness training); SSA; ARC-AMPE | Users with FTI access get a role flag that requires current training and background attestation dates. Access auto-suspends on expiry. | Training attestations in IdP attributes |
| 19 | **Contractor access to FTI** | Pub 1075 IES: (l)(7) agencies may not let contractors access FTI; 45-day notice for (l)(21) contractor re-disclosure | Vendor and ops roles **cannot decrypt FTI keys** (KMS key policy). Break-glass only through a state employee with logging. Keep open-source contributors and vendor devs fully away from production data. | KMS key policies |
| 20 | **Cloud hosting** | FedRAMP (20x Class C / legacy Moderate); IRS cloud guidance (notification to Safeguards before FTI in cloud **[unverified: 45-day]**) | Host on a FedRAMP-authorized IaaS/PaaS (e.g., a GovCloud-class region). The state holds the account. Data residency in the US. | FedRAMP package references |
| 21 | **Accessibility** | ADA Title II (Apr 26, 2027), HHS 504 (May 11, 2027), WCAG 2.1 AA | USWDS components, axe-core in CI (fail on serious/critical), manual screen-reader test scripts per release, accessible PDF notices (tagged PDF/UA), VPAT/ACR. | CI reports, ACR |
| 22 | **Language access** | Title VI, §1557 §92.11 (top 15 RI languages), SNAP bilingual rules | i18n from day 1 (ICU messages). Notice templates keyed by reason code × language. Top-15-languages tagline component. Interpreter-need flag on the case. Translation memory in the repo (public, no PII). | Language coverage report |
| 23 | **Privacy notices and consent** | HIPAA NPP, Privacy Act-style notices for Hub/SSA data, §1557 | Consent and attestation records versioned with notice-text hash. | |
| 24 | **Explainability and due process** | Medicaid fair hearing (42 CFR 431 subpart E); SNAP notices (7 CFR 273.10(g)/273.13) **[unverified cites]** | Determination trace persisted (§A4.3). Notices generated from reason codes plus citations. Hearing replay tool. | Trace store |

## B4. Public open-source repo: rules of the road

### B4.1 Must never be in the repo
- Any real PII, PHI, FTI or SSA data, **including in test fixtures, screenshots, logs, issue text, and Jupyter outputs**. Also no "anonymized" real records: re-identification risk is high and FTI cannot leave the boundary.
- Secrets of any kind: API keys, Hub/SSA certificates and keys, DB URLs with credentials, JWT signing keys, KMS key ARNs tied to production.
- **Environment-specific security config:** production IPs and hostnames, firewall rules, IdP tenant IDs, SIEM detection thresholds, and the specific UEBA rules (publishing them lets attackers evade them).
- The state's SSP and POA&M contents, pentest results, vulnerability details before fix, Hub interface control documents and SSA TSSR text if under distribution restrictions **[verify each ICD's marking]**, and IRS SSR content.
- Proprietary code or data from vendors, and AGPL code (see A2.3).

**Pattern:** public `core` repo (Apache-2.0) + **private state "overlay" repo** (IaC, env config, detections, SSP specifics) + **secrets manager** (cloud KMS/Secrets Manager or Vault). The app reads secrets via workload identity; there are no static credentials.

### B4.2 Secrets hygiene
- GitHub **secret scanning + push protection** on the repo, plus `gitleaks` as a pre-commit hook and in CI.
- `.env` files are git-ignored. Ship `.env.example` with dummy values only.
- OIDC federation from GitHub Actions to the cloud, so there are no long-lived cloud keys in CI. **Production deploys come from the private overlay pipeline, not the public repo's Actions.**
- Rotation runbook. Any leaked secret is treated as compromised even if the commit is rewritten.

### B4.3 Synthetic data
- **Synthea** (Apache-2.0; output data public domain) for health and clinical-flavored records: disability, LTSS conditions, Medicare enrollment ([Synthea DPG wiki](https://github.com/synthetichealth/synthea/wiki/DPG), [MITRE overview](https://mitre.github.io/fhir-for-research/modules/synthea-overview)).
- **Custom household generator** (Python, seeded and reproducible) for E&E-specific structures that Synthea lacks:
  - tax households vs SNAP households
  - irregular income
  - self-employment
  - shelter costs
  - immigration statuses
  - resources (MSP/LTSS)
  - RI towns and ZIPs
- **SSNs** must be drawn from never-issued ranges (e.g., area 9xx or 000) **[unverified: confirm SSA invalid ranges]**, so synthetic data cannot collide with real people. Names come from public frequency tables. Addresses are fictional or USPS test addresses.
- **Mock Hub/SSA/IRS services** return synthetic verification responses. The contract shapes come from public specs only.
- Golden rule-test households are synthetic, hand-authored by policy staff.

### B4.4 Threat modeling
- **STRIDE** per data flow (consumer portal, worker portal, Hub, SSA, notices/print vendor, MMIS, EBT), plus **LINDDUN** for privacy threats (linkability across programs, over-collection).
- Keep it in the repo as threat-model-as-code (e.g., OWASP Threat Dragon or pytm). Review it per major feature.
- Assume the attacker reads the source (Kerckhoffs's principle). Security must never depend on code secrecy.
- Verification target: **OWASP ASVS L2** for all apps, **L3** for auth, FTI and admin paths **[recommendation]**.
- Key threats to model:
  - insider browsing (celebrity or ex-partner lookups)
  - account takeover on consumer accounts to redirect benefits/EBT
  - synthetic identity fraud
  - Hub credential misuse
  - vendor or support-staff lateral movement (RIBridges)
  - bulk exfiltration via reports and exports
  - rules tampering. Parameter changes alter eligibility for thousands, so require dual approval and signed releases.

### B4.5 Supply chain and SBOM
- **OpenSSF Scorecard** GitHub Action, with the badge published. Target ≥8/10 ([Scorecard](https://github.com/ossf/scorecard)).
- Branch protection on `main`:
  - ≥2 reviews, one from CODEOWNERS
  - required status checks
  - **signed commits** (gitsign/Sigstore or SSH signing)
  - linear history
  - no force-push
- **Dependabot** (pip, npm, GitHub Actions, Docker) plus grouped updates. **Pin Actions by SHA.**
- **SAST:** CodeQL (Python, TS) and Semgrep. **SCA:** pip-audit and npm audit/OSV-Scanner. **Container scanning:** Trivy/Grype. **IaC scanning:** Checkov in the overlay repo. **DAST:** OWASP ZAP against a synthetic environment.
- **SBOM:** CycloneDX or SPDX for every release (Python and npm plus container). Attach to releases and sign with **Sigstore cosign**. **SLSA Build L3** provenance via GitHub's reusable workflows **[target]**.
- Lockfiles: `uv.lock`/`poetry.lock` with hashes (`--require-hashes`), and `package-lock.json`. Use minimal, distroless or FIPS base images.
- `SECURITY.md` with a private vulnerability reporting channel (GitHub PVR), a CVD policy, and a supported-versions table.
- License compliance: `reuse lint` or ScanCode in CI. **Block GPL/AGPL in runtime dependencies** via a license allowlist.

## B5. Audit logging design ("who viewed what PII")

- **Scope:** create, read, update, delete, search, export, print, and the generation and reprint of notices. Admin actions. Authentication events. Rules and parameter deployments.
- **Mechanism:**
  - FastAPI middleware sets the request context (actor, purpose, case).
  - A SQLAlchemy `do_orm_execute`/loader event hook plus a **Pydantic serializer hook** list which classified fields left the server.
  - One event per response, with resource IDs. Values are never stored in the log.
- **Purpose of use:** workers must have the case assigned, or must enter a reason (break-the-glass) to open other cases. The reason is logged and triggers review.
- **Consumer-facing transparency (optional, recommended):** "who accessed my record" for HIPAA accounting-of-disclosures style requests.
- **Storage and retention:** see controls #6–#7. Business audit records are kept 10 years (ARC-AMPE v1.04). The log store is separate from the app DB.
- **FTI-specific:** every FTI view is tagged with code authority, so the annual SSR and IRS inspections can be answered by query.
- **Review:** weekly automated anomaly reports, and supervisor attestation of their staff's access patterns.

## B6. Data retention by program (initial policy table; confirm with RI counsel and State Archives)

| Record class | Minimum retention | Source |
|---|---|---|
| SNAP case records | ≥3 years from month of origin. IPV disqualification records indefinitely (until death or age 80 notice). | [7 CFR 272.1(f)](https://www.law.cornell.edu/cfr/text/7/272.1) |
| Medicaid case records | 3 years after final expenditure report, per federal grant rules (2 CFR 200.334), plus state schedule. Longer under audit, litigation or appeal. | **[unverified: confirm 42 CFR 431.17 + 2 CFR 200.334 applicability and RI schedule]** |
| Business audit records (ARC-AMPE) | 10 years (90 days online) | [Coalfire v1.04](https://coalfire.com/the-coalfire-blog/cms-releases-arc-ampe-ae-version-1-04); 45 CFR 155.1210 |
| IT/system audit logs (ARC-AMPE) | 90 days online / 1 year offline | same |
| HIPAA policies and documentation | 6 years | 45 CFR 164.316(b)(2) **[unverified cite check]** |
| FTI | Only as long as needed for the authorized purpose, then destroyed per Pub 1075 sanitization. FTI audit logs per Pub 1075 **[unverified: 7 years]**. | [Pub 1075](https://www.irs.gov/pub/irs-pdf/p1075.pdf) |
| Determination traces, notices | Retain with the case record (longest program applicable). Keep through appeal exhaustion. | design |

Implement this as a citation-backed YAML policy evaluated by a purge job, using the same effective-dating machinery as the rules engine.

---

## Open questions / next verification steps
1. Get official CMS **ARC-AMPE v1.04** documents via the CMS/CCIIO portal and confirm the AU-04/AU-11 values and any 2026 revisions.
2. Pub 1075: track finalization of the **Rev. 12-2026 draft**, especially the AI section, cloud and contractor changes, and the effective date.
3. RI-specific items:
   - hybrid-entity designation (EOHHS/DHS)
   - current ETSS policy list
   - State Archives retention schedules for DHS/EOHHS
   - whether 2025 bill H5301 changed the 11-49.3 notification window
4. Counsel opinion on the AGPL boundary for the out-of-process PolicyEngine oracle.
5. Current SSA TSSR version, and which SSA exchanges RI uses for MSP/LIS (SDX/BENDEX/leads data).
6. Catala Python backend maturity before committing to the pilot.
