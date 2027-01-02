# 04: People-centric, extensible data model for an open-source Rhode Island E&E system

*Research track 04. Prepared 2026-12-11. Scope: Medicaid (MAGI and non-MAGI/ABD/LTSS), MSP / Part D LIS, and SNAP, with room for RI Works/TANF, CCAP, LIHEAP and WIC later. Stack: PostgreSQL, FastAPI, SQLAlchemy 2.0, Pydantic v2, React.*

Citation conventions: every external claim carries a source URL. **[unverified]** marks claims that come from background knowledge, or that I could not confirm against a primary source during this research pass. Treat those as hypotheses to check before you rely on them.

---

## 0. TL;DR recommendation

1. **Model people and facts, not programs.** The durable core is a **Person graph**: Person, Identifier, Relationship and Residence. Around it sits a typed **Evidence (fact) layer**: income, expenses, assets, disability, immigration, tax-filing intent and so on. Every fact carries **valid time** (when it is true in the world), **recorded time** (when the system learned it), **source**, and **verification status**. This is the Cúram "participant + case evidence, correction vs. succession" idea, implemented openly with Postgres range types.
2. **Households are derived, never entered as the truth.** The worker or client records *facts*: who lives with whom, who buys and prepares food together, who expects to file taxes and claim whom, and who is married to whom. Each program's rule module derives its own **assistance unit** from those facts *at determination time*: a MAGI household per person, a SNAP household, a spousal pair for LTSS, an SSI-style couple for ABD. The derived unit is frozen into an **immutable Determination record** along with the rule version and an input snapshot. This follows the PolicyEngine/OpenFisca "persons + multiple group entities" pattern, extended with time and provenance.
3. **Separate the case lifecycle from the facts.** The flow is Application → Program Case → Determination (immutable) → Eligibility Segment (person × program × eligibility group × period) → Benefit/Issuance, with Notices, Appeals, Tasks and Documents hanging off it.
4. **Postgres techniques.**
   - `daterange` valid periods with `WITHOUT OVERLAPS` temporal keys (PG 18) or GiST exclusion constraints.
   - System-versioned history tables kept by triggers, so the facts are bitemporal.
   - An append-only domain-event/outbox table. Do not use full event sourcing.
   - Row-level security for office and role scoping, and FTI isolation.
   - Application-layer envelope encryption plus blind indexes for SSN and other high-risk PII. Do not use pgsodium, which is pending deprecation.
   - Monthly partitioning of audit and event tables.
5. **Extensibility.** Core concepts are strict relational tables. Program-specific detail goes in `attributes JSONB`, validated against a versioned **fact-type registry** (JSON Schema generated from Pydantic models). Do not use EAV. To add a program, you add rows (program, eligibility groups, fact types, notice templates) and a rules module. No core schema rewrite is needed.
6. **Interop is a mapping layer, not the internal model.**
   - Map to FHIR (Patient/RelatedPerson/Group/Coverage/Consent/Provenance).
   - Map to NIEM 6 (`nc:Person`, `hs:` associations).
   - Map to T-MSIS ELG segments, X12 834, and the Federal Data Services Hub verification services.
   - None of these standards is a good *internal* model for multi-program E&E.

---

## 1. Survey of standards

### 1.1 NIEM (NIEM Open 6.0) and its Human Services domain
- **What it is:** an XML/JSON exchange vocabulary. NIEM Model 6.0 and NDR 6.0 were approved as OASIS Standards, announced Dec 2025 ([OASIS press release](https://www.oasis-open.org/?p=13433); [NIEM 6.0 release notes](https://niem.github.io/niem-releases/6.0)).
- **License:** spec under CC BY 4.0, associated code under Apache 2.0 ([NIEM Model v6.0](https://docs.oasis-open.org/niemopen/niem-model/v6.0/niem-model-v6.0.html)).
- **Human Services (hs) domain:**
  - Stewarded by HHS/ACF ([niem.gov HS](https://niem.gov/node/40)).
  - Scope covers case, placement, eligibility, provider, employment and financial data ([archived HS page](https://webarchive.library.unt.edu/web/20130215050832/https://www.niem.gov/communities/hs/Pages/about-hs.aspx)).
  - Includes types such as `hs:CaseParticipantType` and `hs:PersonOtherKinAssociationType` ([NIEM 4.2 hs:CaseParticipantType](https://niem.github.io/model/4.2/hs/CaseParticipantType/index.html); [NIEM 5.0 hs:PersonOtherKinAssociationType](https://niem.github.io/model/5.0/hs/PersonOtherKinAssociationType)).
  - CYFS content was folded into HS ([niem.gov](https://niem.gov/node/40)).
- **What it offers us:**
  - The **association pattern**: relationships are first-class objects with their own dates and types, such as `ParentChildAssociation`.
  - The `nc:Person` core.
  - A neutral vocabulary for state-to-state and state-to-ACF exchanges.
- **Fit:** good for **exchange mapping and naming**. It is a poor internal schema: it is document-oriented, it has no rules or determination semantics, and it has no bitemporal or provenance model.

### 1.2 ACF NHSIA and the Interoperability Toolkit
- **NHSIA** is an architecture framework with seven viewpoints: Overview, Project, Information, Capability, Business, Systems and Infrastructure ([ACF NHSIA definition](https://acf.gov/nhsia-definition)).
- The **Interoperability Toolkit** (2011/2012 editions) is a compendium of documents for connecting human-services and health systems ([archived ACF interoperability page](https://webarchive.library.unt.edu/web/20170125004418/https://www.acf.hhs.gov/about/interoperability)). Related ACF resources include a Confidentiality Toolkit and cost-allocation guidance ([ACF 2016 webinar](https://peerta.acf.hhs.gov/sites/default/files/uploaded_files/1st_ACF%20Interoperability%20Brief%20OFA%20Webinar%20August%202016.pdf)).
- ACF issued an RFI on *Development of Interoperability Standards for Human Service Programs* in Oct 2024 ([89 FR, 2024-24924](https://www.govinfo.gov/content/pkg/FR-2024-10-28/html/2024-24924.htm)).
- **Fit:** useful for principles such as "client-centric, shared person index, consent-driven sharing" and for cost-allocation framing. There is no concrete, implementable data model. The NHSIA Information Viewpoint's level of detail is **[unverified]**, since the source pages are archived.

### 1.3 HL7 FHIR (R4/R4B/R5) and IGs
| Resource | Relevance | Notes |
|---|---|---|
| **Patient / Person / RelatedPerson** | Person identity across systems; RelatedPerson carries `relationship` codes to a Patient. | Person ↔ Patient linking is FHIR's MPI pattern **[unverified detail]**. |
| **Group** (R5) | Closest FHIR analogue to a household/unit. | `membership` = `definitional` or `enumerated`. `member.entity`, `member.period` and `member.inactive` give an **effective-dated membership**. `characteristic` has value/exclude/period. Maturity 3, Trial Use ([FHIR R5 Group](https://hl7.org/fhir/R5/group.html)). |
| **Coverage** | Represents Medicaid/MSP coverage outward, e.g. to MCOs and providers. | Use for outbound projection of eligibility segments. |
| **CoverageEligibilityRequest/Response** | **Not** for public-program eligibility determination. The scope is "a request of an insurer" to check coverage, benefits and preauthorization. Maturity 2, Trial Use ([FHIR R4 CoverageEligibilityRequest](https://hl7.org/fhir/R4/coverageeligibilityrequest.html)). | Do not model determinations on it. |
| **Consent** (R5) | Base `decision` permit/deny plus nested `provision` exceptions (actor, action, purpose, data), plus `regulatoryBasis` ([FHIR Consent](https://www.hl7.org/fhir/consent.html)). | A good template for our consent table. |
| **Provenance / AuditEvent** | Who, what, when and how for data and actions. | Template for evidence source and audit. |
- **Gravity SDOH Clinical Care IG:** STU 2.x on FHIR R4, with an STU3 ballot in progress. It depends on US Core 3.1.1/6.1.0/7.0.0 and references IHE audit (ATNA) ([SDOH Clinical Care IG](https://hl7.org/fhir/us/sdoh-clinicalcare/); [build](https://build.fhir.org/ig/HL7/fhir-sdoh-clinicalcare/en/)). It is relevant for referrals into benefits (screening → referral → "enroll in SNAP" goals), not for eligibility data.
- **Da Vinci IGs** (PDex, CRD, DTR, PAS) are payer–provider clinical/administrative exchanges. Their relevance to E&E is low **[unverified: not researched in depth]**.
- **License:** the FHIR specification is published under CC0 **[unverified in this pass]**.
- **Fit:** excellent **outbound/inbound interop**. As an internal model it is weak: it does not cover means-tested facts (income, assets, household rules), and its eligibility resources are insurer-oriented.

### 1.4 X12 270/271 and 834
- **834** is the HIPAA Benefit Enrollment and Maintenance transaction (005010X220A1). Each member `INS` loop contains up to 99 `HD` coverage segments, with `DTP` begin and end dates (e.g. DTP 348 benefit begin, 303 maintenance effective) ([SC 834 companion guide](https://www.procurement.sc.gov/files/Attachment_8_--_834_Dental_Companion_Guide.pdf); [Stedi 834 guide](https://www.stedi.com/edi/x12-003040/834)). State Medicaid agencies publish companion guides for MCO enrollment, e.g. [Virginia DMAS](https://vamedicaid.dmas.virginia.gov/sites/default/files/2024-10/MES-EDI-834-Companion-Guide_SEP2024.pdf) and [Indiana](https://www.in.gov/medicaid/providers/files/834-mce-benefit-enrollment-and-maintenance-transaction.pdf).
- **270/271** is the eligibility inquiry and response used by providers. In practice the MMIS answers these from the eligibility segments the E&E system sends it **[unverified for RI's current architecture]**.
- **License:** X12 implementation guides are licensed, paid documents **[unverified]**.
- **Fit:** an output format. Our **Eligibility Segment** and **Plan Enrollment** entities must be able to generate 834 add, change and term transactions. That means you need stable member IDs, effective-dated coverage segments, and maintenance reason codes.

### 1.5 CMS MITA data architecture
- MITA has three architectures: Business, Information and Technical. The Information Architecture contains a **Conceptual Data Model**, which shows major business information objects in business terms, and a **Logical Data Model**, a detailed version of the CDM that guides service-interface design. States are expected to extend both with state-specific content ([MITA 3.0 Part II Ch. 3 CDM](https://www.hhs.gov/guidance/document/part-ii-information-architecture-chapter-3-conceptual-data-model); [Ch. 4 LDM](https://www.hhs.gov/guidance/sites/default/files/hhs-guidance-documents/CMS/part-ii-chapter-4-logical-data-model-3.0.pdf); [Ch. 1 IA intro](https://www.hhs.gov/guidance/sites/default/files/hhs-guidance-documents/CMS/part-ii-chapter-1-ia-introduction-3.0.pdf)).
- The subject areas include Member/Applicant, Provider, Contractor, Care, Financial, etc. The exact entity list is **[unverified: PDF not read in full]**.
- CMS has since shifted certification toward outcomes-based Streamlined Modular Certification. The current weight of MITA artifacts in APD review is **[unverified]**.
- **Fit:** use it as a checklist for subject-area coverage and vocabulary alignment in APD documentation. It is not detailed enough to build from.

### 1.6 T-MSIS Eligible (ELG) file
- The T-MSIS Eligible file has 21 segments, ELG00001 through ELG00022 (ELG00019 is absent). They include Primary Demographics (ELG00002, the parent; others join on state + MSIS ID), Variable Demographics, Contact Info, **Eligibility Determinants (ELG00005)**, Health Home, Lock-in, MFP, State Plan Option, Waiver, LTSS, Managed Care, Ethnicity, Race, Disability, 1115A, HCBS, **Enrollment Time Span (ELG00021)** and **ELG-Identifiers (ELG00022)** ([T-MSIS v4 ELG layouts](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/)).
- ELG00005 needs a **separate record each time the eligibility group changes**, and each record covers its own effective time span ([ELG00005](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/eligibility-determinants/)).
- **Fit:** a hard requirement on the **shape of eligibility outputs**. They must be person-level and effective-dated, carry an eligibility group code (the 42 CFR 435 group), and carry waiver/plan participation spans. Design the Eligibility Segment so it projects directly onto ELG00005 and ELG00021.

### 1.7 Federal Data Services Hub
- The Hub brokers verification services:
  - **SSA Composite**: SSN, citizenship, identity, DOB, and SSA income ([Kansas KEES help](https://content.dcf.ks.gov/ees/KEESWebHelp/Social_Security_Administration_(SSA).htm)).
  - **VLP**: DHS/SAVE lawful presence, qualified non-citizen and five-year-bar indicators ([Medicaid.gov FAQ](https://www.medicaid.gov/faq/2020-04-14/93266); [KEES VLP](https://content.dcf.ks.gov/ees/KEESWebHelp/Verify_Lawful_Presence_(VLP).htm)).
  - **Verify Current Income** (Equifax) and **non-ESI MEC** checks ([KY legislative briefing](https://apps.legislature.ky.gov/CommitteeDocuments/396/37920/08%2027%202025%203.StateBasedExchangeDataSources.pdf)).
- Some services are composite and some are atomic ([Medicaid.gov FAQ](https://www.medicaid.gov/faq/2020-04-14/93276)).
- Overview: [Responsive Gov](https://responsivegov.org/research/the-federal-data-services-hub-the-eligibility-engine-powering-medicaid-health-insurance-marketplaces/).
- The exact request/response XML/JSON schemas are distributed to states under ISA/CMA and are not public **[unverified]**.
- **Fit:** this drives the **Verification** entity design. Each Hub call becomes a `verification_request` and `verification_response`, with the raw payload stored encrypted. Each extracted value becomes evidence with `source = FDSH:SSA` etc., which has implications for FTI and IRS data.
- **MSP/LIS:** SSA sends **LIS "leads" data**, and that transmission *initiates* an MSP application ([SSA Act §1144](https://ssa.gov/OP_Home/ssact/title11/1144.htm); [CMS SMD 10-003](https://www.medicaid.gov/Federal-Policy-Guidance/downloads/SMD10003.PDF); [CA DHCS 25-07](https://www.dhcs.ca.gov/es/services/medi-cal/eligibility/letters/Documents/25-07.pdf)). The model therefore needs Application `channel = SSA_LIS_LEAD`, with the leads data stored as third-party evidence.

### 1.8 Open Referral HSDS and Schema.org GovernmentService
- **HSDS 3.x:**
  - Models organization, service, location, and service_at_location, with schedules expressed as RFC 5545 RRULEs ([HSDS logical model](https://openreferral.readthedocs.io/en/3.0/hsds/logical_model.html)).
  - Licensed **CC BY-SA 4.0** ([license](https://openreferral.readthedocs.io/en/latest/about/license.html)).
  - **Fit:** use it only for an optional "office / community partner / assister directory". It is not part of the client data model.
- **Schema.org GovernmentService:** `serviceOperator`, `audience`, `areaServed` ([schema.org/GovernmentService](https://schema.org/GovernmentService)). It is useful for public program-catalog SEO pages and irrelevant to the data model.

---

## 2. Survey of implementations

### 2.1 PolicyEngine-US / OpenFisca
- **Entities:** `person`, `tax_unit`, `spm_unit`, `family`, `marital_unit` and `household`.
  - Each person carries membership IDs for every group entity, and results can be mapped between entities.
  - SNAP/TANF are calculated on the SPM unit, and EITC/CTC on the tax unit ([policyengine.py US docs](https://policyengine.github.io/policyengine.py/country-models-us)).
  - OpenFisca group entities have **roles** (`Entity.ROLE`, `has_role`) ([OpenFisca entities docs](https://openfisca.readthedocs.io/en/latest/coding-the-legislation/50_entities.html)).
  - PolicyEngine-core adds `containing_entities` ([policyengine-core entities](https://policyengine.github.io/policyengine-core/python_api/entities.html)).
- **License:** both **policyengine-us** and **openfisca-core** are **AGPL-3.0** ([PolicyEngine-US repo](https://github.com/PolicyEngine/policyengine-us); [openfisca-core repo](https://github.com/openfisca/openfisca-core)). That is compatible with an open-source public project. AGPL network-use obligations apply if the code is modified and served.
- **Key lessons:**
  - The **"one person set, many simultaneous groupings"** design is exactly right for multi-program E&E.
  - These are *microsimulation* models. They have no notion of evidence, verification, time-varying facts within a period, or case lifecycle.
  - SPM unit ≠ SNAP household. Their SNAP unit approximates 7 CFR 273.1, and production eligibility needs its own derivation.
  - Use them as a reference for *rule decomposition* and as a cross-check calculator (e.g. "shadow-run" determinations). Do not use them as the system-of-record model.

### 2.2 IBM Cúram (now Merative) Social Program Management
- **Participant/case evidence:** evidence is maintained from two "equal perspectives": each record relates to a **participant** (who it describes) and to a **case** (where it supports entitlement) ([Cúram Case and Participant Evidence](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/Superseded/CuramTemporalEvidenceGuide/c_TEMPEV_OverviewCase.html)).
- **Lifecycle:** evidence is *In Edit* → *Active* → *Superseded*.
  - A **correction** leaves the effective-date-of-change unchanged. It shares the correction ID and supersedes the prior record: "fix the past".
  - A **succession** changes the effective date. It shares the succession ID with a new correction-set ID and does *not* supersede earlier records: "the world changed" ([Cúram Evidence Correction and Succession](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/Developers/DesigningCuramEvidenceSolutions/c_TEMPEVSOL_Architecture2EvidenceCorrectionSuccession1.html); [Modify Evidence](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/Superseded/CuramTemporalEvidenceGuide/c_TEMPEV_MaintenanceModify.html); [Merative FAQ](https://www.merative.com/support/curam/how-to/faqs-about-evidence-corrections-and-changes-over-time)).
  - This is **bitemporality expressed in business terms**: correction = transaction-time change, succession = valid-time change.
- **Verification:** a separate Verification Engine attaches verification requirements to evidence types. Participant-level verifications don't block case activation, while case-level verifications can ([Cúram Verifications](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/BusinessAnalysts/CommonEvidenceAndTempEvidenceFiles/c_TEMPEV_OverviewVerifications.html); [Capturing Evidence](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.1/en/html/BusinessAnalysts/CuramVerificationGuide/c_VER_CaseworkersCapturing.html)).
- **Dynamic Evidence:** evidence types are defined by administrators as metadata with versioned type definitions ([Dynamic Evidence lifecycle](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/Administrators/CuramDynamicEvidenceConfigurationGuide/c_DYNAMCONFIG_AdministrationLifecycle.html)). This is the precedent for our fact-type registry with JSONB.
- **CER rules:** a rules engine propagates evidence into rule objects, and attribution periods drive entitlement ([Inside Cúram E&E using CER](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.1/en/html/Developers/InsideCuramEligibilityAndEntitlementUsingCER/c_INSEECER_Understanding1Overview4.html)).
- There is a dedicated spousal-impoverishment resource assessment for LTC ([Cúram LTC Guide](https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/BusinessAnalysts/CuramLTCProgramGuide/c_CRMLTCP_Programoverview1SpousalImpoverishmentResourceAssess1.html)).
- **License:** proprietary. **Fit:** it is the best-documented *conceptual* precedent. We adopt its evidence semantics with open, simpler machinery.

### 2.3 Salesforce Public Sector Solutions
- The Application & Authorization data model includes `IndividualApplication`, `Benefit`, `BenefitAssignment` and `PartyRelationshipGroup` ([PSS developer guide](https://developer.salesforce.com/docs/atlas.en-us.246.0.psc_api.meta/psc_api/psc_data_model_application_authorization.htm)). The page returned 403 to automated fetch, so object names come from search snippets.
- **PartyRelationshipGroup:**
  - Represents a household or group.
  - Has Type (Group/Household), Category (e.g. "Meals together", "Staying under same roof") and GroupSize.
  - Relates to `AccountContactRelation`, `ContactContactRelation` and `PartyRoleRelation` ([PartyRelationshipGroup](https://developer.salesforce.com/docs/atlas.en-us.industries_reference.meta/industries_reference/sforce_api_objects_partyrelationshipgroup.htm); [Group membership & households](https://developer.salesforce.com/docs/atlas.en-us.psc_api.meta/psc_api/group_membership_and_households_standard_objects.htm)).
- **Lesson:** the "Meals together" category shows that SaaS vendors model the SNAP purchase-and-prepare concept as a *group attribute*. We instead model it as a *fact between people*, so that different programs can derive different units from it.
- **License:** proprietary.

### 2.4 Microsoft Dynamics 365 Government Accelerator / Common Data Model
- An industry data model and sample apps covering "applicants apply for a benefit", approvals, and fund tracking. It is published on GitHub ([Industry-Accelerator-Government](https://github.com/microsoft/Industry-Accelerator-Government); [MS Learn overview](https://learn.microsoft.com/nl-nl/dynamics365/industry/accelerators/government-overview)).
- The generic CDM docs are archived ([CDM release note](https://docs.microsoft.com/en-us/business-applications-release-notes/April19/cdm-data-integration/common-data-model-cdm)).
- The license is described as an open-source license; the specific license is **[unverified]**.
- **Fit:** low. It is generic, Dataverse-centric, and has no means-tested household logic.

### 2.5 Nava PBC (Strata)
- **Nava Strata** is an Apache-2.0 open-source suite and target architecture for government services. It includes a Rails SDK aimed at multi-page intake applications and case-management workflows ([navapbc/strata-sdk-rails](https://github.com/navapbc/strata-sdk-rails); [Nava Strata announcement](https://www.navapbc.com/news/strata-open-source-government-service)).
- Nava Labs built caseworker AI tools on Strata ([Nava news](https://www.navapbc.com/news/ai-caseworker-tools)).
- Its specific data-model primitives (Case, ApplicationForm, Task, BusinessProcess) are **[unverified]**: the docs folder was not read.
- **Fit:** it is Rails, not Python, so it is not reusable directly. It is worth reviewing for case/task/business-process patterns and intake-form state machines.

### 2.6 Code for America, 18F, USDS, DBN, MyFriendBen, BDT
- **Code for America:** GetCalFresh was historically *not* open-sourced, while many other CfA projects are MIT-licensed ([former CfA engineering director's post](https://frontdoorbenefits.substack.com/p/from-inspiration-to-acceleration)). The Safety Net Blueprint gives guidance-level material ([CfA Safety Net Blueprint](https://www.codeforamerica.org/safetynetblueprint/about/)). There is no published reusable data model.
- **18F eligibility-rules-service:** an archived prototype (Oct 2021), followed by `snap-js-api-prototype` and `wic_rules` ([18F blog](https://18f.gsa.gov/2018/10/16/exploring-a-new-way-to-make-eligibility-rules-easier-to-implement); [18F/wic_rules](https://github.com/18f/wic_rules); [18F/snap-js-api-prototype](https://github.com/18F/snap-js-api-prototype); [rapid policy as code](https://18f.gsa.gov/2020/05/12/rapid-implementation-of-policy-as-code)). The lesson is that the rules API takes a flat household JSON and returns eligibility plus *explanations*. Keep the rules boundary pure and stateless.
- **Digital Benefits Network (Beeck Center), Rules as Code CoP:** advocates an open standard and syntax for eligibility rules. As of the sources found there is **no published shared screener data schema**. mRelief's schema is built around household-size income limits, asset limits, and categorical eligibility ([DBN Benefit Eligibility Rules](https://beeckcenter.georgetown.edu/wp-content/uploads/2022/02/Benefit-Eligibility-Rules.pdf); [Cross-sector insights](https://digitalgovernmenthub.org/publications/cross-sector-insights-from-the-rules-as-code-community-of-practice/); [mRelief](https://digitalgovernmenthub.org/publications/mrelief/)).
- **MyFriendBen:** an open-source screener ("benefits-api") inspired by AccessNYC that calls the PolicyEngine API ([README](https://gh.hhj520.top/MyFriendBen/benefits-api/blob/main/README.md); [Gary Community Ventures case study](https://garycommunity.org/case-study/myfriendben/)). License **[unverified]**.
- **Benefits Data Trust:** was re-platforming its screener toward a standardized configurable platform ([DGH](https://digitalgovernmenthub.org/get-involved/rules-as-code-interest-area/)). BDT announced wind-down in 2024 **[unverified]**.
- **USDS:** no public E&E data model found **[unverified]**.

### 2.7 Deloitte RIBridges (incumbent)
- RIBridges (formerly UHIP) is Deloitte-operated and holds Medicaid, SNAP, TANF, CCAP and HealthSource RI data.
- A 2024 breach used compromised Deloitte credentials. The actor was inside from July 2024 and accessed 28 systems, affecting about 650k people. Exposed data included SSNs, bank details, addresses and DOBs ([RI state alert](https://admin.ri.gov/ribridges-alert); [third-party findings](https://governor.ri.gov/press-releases/third-party-findings-ribridges-data-breach-released); [Deloitte $5M](https://governor.ri.gov/press-releases/deloitte-provides-5-million-state-rhode-island)).
- RI has stated it intends to transition to a new system (same sources).
- Its internal data model is not public **[unverified]**.
- **Implication for the model:** minimize stored PII. Use field-level encryption with separate keys, tokenize SSN and bank accounts, store FTI separately, log reads, and use least-privilege RLS. A full database dump must not yield plaintext SSNs.

---

## 3. Comparison matrix

| Source | Type | License | Person/party | Relationships | Program units/household | Evidence + verification | Temporal / bitemporal | Determination & explainability | Interop value | Fit as internal model |
|---|---|---|---|---|---|---|---|---|---|---|
| NIEM 6 (nc + hs) | Exchange vocab | CC BY 4.0 / Apache 2.0 | Strong (`nc:Person`) | Strong (Association types) | Weak | Weak | Date ranges on assoc. only | None | High (ACF/state) | Low |
| NHSIA / ACF Toolkit | Architecture | Public gov | Conceptual | Conceptual | — | — | — | — | Medium (APD framing) | Very low |
| FHIR R4/R5 (+US Core, SDOH) | API/resource | CC0 [unverified] | Strong | RelatedPerson only to Patient | `Group` (enumerated, member.period) | Provenance, Consent good | Periods; no tx-time | None for public programs | High (health, MCO, HIE) | Low–Medium |
| X12 834/270/271 | EDI | Licensed [unverified] | Member | Subscriber/dependent | — | — | Coverage DTP dates | — | Required (MMIS/MCO) | None |
| MITA CDM/LDM | Reference model | Public gov | Member/applicant | Basic | — | — | — | — | APD/certification | Low (too abstract) |
| T-MSIS ELG | Reporting layout | Public gov | MSIS ID | — | — | — | Effective spans | Elig group codes | Required (CMS) | Output shape only |
| FDSH services | Verification APIs | Restricted | SSN/DOB | — | — | Defines verification sources | — | — | Required | Drives Verification |
| HSDS 3 | Directory | CC BY-SA 4.0 | — | — | — | — | — | — | Low | N/A |
| PolicyEngine/OpenFisca | Rules engine | AGPL-3.0 | Person | Implicit via group roles | **Excellent** (multi-entity) | None | Period-keyed variables | Calc trace | Medium (cross-check) | Medium (rules layer) |
| Cúram SPM | COTS | Proprietary | Strong participant model | Strong | Case groups | **Excellent** (participant/case evidence, verification engine) | **Correction vs succession** | CER rules, decision snapshots | — | Conceptual template |
| Salesforce PSS | SaaS | Proprietary | Account/Contact/Individual | ContactContactRelation | PartyRelationshipGroup (meals-together category) | Partial | Limited | Limited | — | Low |
| MS Gov Accelerator | Low-code | Open (license unverified) | Contact | Basic | — | — | — | — | Low | Low |
| Nava Strata | Framework (Rails) | Apache-2.0 | [unverified] | [unverified] | — | — | — | — | — | Patterns only |
| 18F / MyFriendBen / mRelief | Screeners & rules APIs | Mostly open | Flat household JSON | Minimal | Single household | Self-attested only | None | Explanations (18F) | — | Low |

**Conclusion:** no off-the-shelf model covers all four of these needs:
- (a) a multi-program people graph;
- (b) evidence with verification and bitemporality;
- (c) program-specific derived units;
- (d) immutable, explainable determinations.

The recommendation below combines four pieces:
- **Cúram-style evidence semantics**
- the **OpenFisca/PolicyEngine-style multi-entity derivation**
- **FHIR/NIEM-aligned naming** for mapping
- **Postgres-native temporal tooling**

---

## 4. Recommended conceptual model

### 4.1 Design principles
1. **Person is the hub.** Everything about a human being is evidence attached to a Person and valid for a period. A Person exists once, resolved via the MPI, no matter how many applications, cases or programs they appear in.
2. **Facts are bitemporal and attributed.** Each fact carries the following:

   | Field | Meaning |
   |---|---|
   | `valid_period` (daterange) | When the fact is true in the world |
   | `recorded_period` (tstzrange) | When this row version was the system's belief |
   | `source` | One of `SELF_ATTESTED`, `CASEWORKER`, `FDSH_SSA`, `FDSH_VLP`, `TWN_EQUIFAX`, `SWICA`, `SSA_LIS_LEAD`, `SVES/BENDEX`, `IEVS_IRS` (FTI), `DOCUMENT`, `COLLATERAL_CONTACT` |
   | `verification_status` | `UNVERIFIED`, `PENDING`, `VERIFIED`, `DISCREPANT`, `REASONABLY_COMPATIBLE`, `NOT_REQUIRED` |
   | `reported_by_person_id` | Who reported the fact |
   | `reported_on` | When it was reported |

3. **Corrections vs. changes (Cúram semantics):**
   - A *correction* closes `recorded_period` on the old row version and inserts a new version with the same `fact_id` and the same `valid_period`.
   - A *change* (succession) splits `valid_period`: the old version ends at the effective date and a new version starts there, with the same `fact_lineage_id`.
   - Both are append-only. Nothing is physically updated or deleted, except for legally required purges.
4. **Units are derived.** Program households and units are outputs of rules. They are persisted only inside Determinations, plus an optional "current derived unit" cache for UI and worklists.
5. **Determinations are immutable and reproducible.** Each one records:
   - `rule_package` and version (git SHA)
   - `as_of_recorded_time` (the transaction time of the evidence read)
   - the benefit period evaluated
   - the full input snapshot (JSONB, hash-addressed)
   - outputs, reason codes and explanation trace

   Re-running with the same inputs and version must give an identical result. This is the core of appeals, QC/PERM/MEQC and SNAP QC.
6. **Programs are data.** Program, eligibility groups, fact types, verification requirements, notice templates and unit types live in a registry. Rule modules are code packages, versioned and referenced by ID.
7. **Classification-aware storage.** Every column/fact type is tagged with a data class: `PUBLIC`, `PII`, `PHI`, `FTI`, `SSA`, `42CFR2`. That tag drives encryption, RLS, logging and export rules (IRS Pub 1075 for FTI **[unverified specifics; Pub 1075 text not retrieved]**).

### 4.2 Entity catalogue (key attributes and relationships)

**Identity and people**

| Entity | Key attributes | Notes |
|---|---|---|
| `person` | `person_id` (UUID), `mpi_status`, `created_at`, `deceased_date`, `merged_into_person_id` | Thin anchor. Names, DOB, sex and SSN are *evidence* (`person_name`, `person_demographic`), because they change and need verification. |
| `person_name` | `person_id`, `name_use` (legal/preferred/alias/maiden), given/middle/family/suffix, `valid_period`, source, verification | Supports FHIR `HumanName.use`. |
| `person_demographic` | `person_id`, `dob`, `sex_at_birth`, `gender_identity` (optional), `race[]`, `ethnicity[]`, `preferred_language`, `needs_interpreter`, `valid_period` | Race/ethnicity map to T-MSIS ELG00015/16 ([layouts](https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/)). |
| `person_identifier` | `person_id`, `id_type` (SSN, MSIS_ID, MBI, A_NUMBER, I94, DL, STATE_CLIENT_ID, LEGACY_RIBRIDGES_ID, EBT_CARD_HASH), `value_ciphertext`, `value_blind_index`, `last4`, `issuer`, `valid_period`, verification | SSN is encrypted with a separate key. Lookup uses an HMAC blind index. |
| `identity_link` | `source_record_id`, `person_id`, `match_score`, `match_method` (deterministic/probabilistic/manual), `linked_by`, `recorded_period` | MPI: links source records (application persons, inbound feeds) to golden Persons. Supports unmerge. |
| `identity_proofing` | `person_id`, `ial_level`, `method` (remote RIDP/Experian, in-person, document), `result`, `performed_at` | For account holders and applicants. |
| `user_account` | `account_id`, `idp_subject`, `person_id` (nullable), `role_type` (client, authorized rep, assister, worker) | Login identity ≠ Person. |

**Relationships, residence, contact**

| Entity | Key attributes | Notes |
|---|---|---|
| `relationship` | `relationship_id`, `from_person_id`, `to_person_id`, `rel_type` (SPOUSE, DOMESTIC_PARTNER, PARENT, STEP_PARENT, ADOPTIVE_PARENT, FOSTER_PARENT, CHILD…, SIBLING, HALF_SIBLING, STEP_SIBLING, GRANDPARENT, CARETAKER_RELATIVE, LEGAL_GUARDIAN, AUTH_REP, OTHER_RELATIVE, UNRELATED), `valid_period`, source, verification | **Directed and typed.** A trigger or view enforces the inverse (PARENT↔CHILD). Effective-dated so that marriage, divorce and adoption are captured. Maps to NIEM associations and FHIR RelatedPerson.relationship. |
| `tax_filing_intent` | `person_id`, `tax_year`, `expects_to_file`, `filing_status` (MFJ/MFS/HoH/Single/QSS), `joint_filer_person_id`, `valid_period` | MAGI evidence (42 CFR 435.603(f)). |
| `tax_dependent_claim` | `claimant_person_id`, `dependent_person_id`, `tax_year`, `expected` (bool), `claimed_on_last_return` (bool), `valid_period` | Directed. This is how tax households are formed. |
| `address` | `address_id`, normalized lines, city, state, zip, county/FIPS, `geocode`, `usps_validated` | Shared physical object. |
| `residence` | `person_id`, `address_id`, `residence_type` (home, mailing, temporary, institution), `living_arrangement` (own home, nursing facility, ICF, group home, homeless, shelter, incarcerated), `valid_period`, verification | **Co-residence is derived** from overlapping residence at the same address, or set explicitly with a `living_group` fact (below). |
| `living_group` | `living_group_id`, `valid_period`; members via `living_group_member(person_id, valid_period)` | Explicitly records "these people live together", because addresses are messy (multiple units, homelessness). |
| `meal_group` (SNAP P&P) | `meal_group_id`, `valid_period`; members via `meal_group_member` | The 7 CFR 273.1(a) "purchase and prepare together" fact ([7 CFR 273.1](https://www.law.cornell.edu/cfr/text/7/273.1)). |
| `parental_control` | `child_person_id`, `controlling_person_id`, `valid_period` | 273.1(b)(1)(iii) child under 18 under parental control of a non-parent. |
| `contact_point` | `person_id`, `channel` (phone/email/SMS/postal), value (encrypted), `use`, `preferred`, `consent_to_text`, `valid_period` | TCPA consent for SMS. |
| `communication_preference` | `person_id`, language, alternate format (large print, braille), electronic notice opt-in (+ date), `valid_period` | Drives notices. |

**Financial evidence**

| Entity | Key attributes | Notes |
|---|---|---|
| `employment` | `person_id`, employer (org ref), `start_date`/`end_date`, `hours_per_week`, `self_employed`, `valid_period` | Parent of earned income. |
| `income` | `income_id`, `person_id`, `income_type` (wages, SE, SSA_RSDI, SSI, UI, pension, child support recvd, alimony (pre-2019 divorce), interest, rental, VA, TANF, in-kind, lump sum…), `employment_id?`, `amount`, `frequency`, `amount_monthly_normalized`, `is_expected_change`, `valid_period`, `attributes JSONB` | Program-specific countability is a rule. Store gross facts only. |
| `expense` | `person_or_unit_id`, `expense_type` (shelter: rent/mortgage/property tax/insurance; utility (SUA eligibility); dependent care; child support paid; medical (elderly/disabled SNAP; Medically Needy spend-down); student loan interest, alimony paid (MAGI deductions)), amount, frequency, `paid_by_person_id`, `valid_period` | |
| `resource` (asset) | `resource_id`, `resource_type` (bank acct, vehicle, real property, life insurance CSV, burial fund, trust, annuity, retirement acct…), `fmv`, `equity`, `encumbrance`, `account_number_ciphertext`, `valid_period` | |
| `resource_ownership` | `resource_id`, `person_id`, `ownership_share`, `valid_period` | Many-to-many: joint ownership is common. |
| `asset_transfer` | `person_id`, `resource_id?`, `transfer_date`, amount, FMV, recipient, `for_less_than_fmv` | 60-month LTSS look-back. |

**Status / condition evidence**

| Entity | Key attributes | Notes |
|---|---|---|
| `citizenship_immigration` | `person_id`, `status` (citizen, national, LPR, refugee/asylee, parolee, …), document type/number (encrypted), `entry_date`, `five_year_bar_met`, `qualified_noncitizen`, `sponsor_person_id?` (SNAP deeming), `valid_period`, verification (FDSH VLP/SAVE case number) | |
| `disability` | `person_id`, `disability_source` (SSA determination, state MRT/DDS, self-attested, physician), `onset_date`, `blind`, `ssa_disability_date`, `valid_period`; PHI-classed | ABD Medicaid, SNAP elderly/disabled rules, MSP. Maps to T-MSIS ELG00017. |
| `medical_condition / functional_assessment` | `person_id`, `assessment_type` (nursing facility level of care, HCBS waiver), score/result, `assessment_date`, `valid_period`; PHI | LTSS clinical eligibility. |
| `pregnancy` | `person_id`, `expected_due_date`, `number_expected`, `end_date`, `valid_period` | Counts as +N in MAGI household size for the pregnant woman. |
| `institutional_stay` | `person_id`, facility org, `admit_date`, `discharge_date`, `continuous_period_id` | Spousal impoverishment "snapshot" at the first continuous ≥30-day stay ([Indiana guidance](https://www.in.gov/iltcp/medicaid/spousal-impoverishment-protection-law/); [Medicaid.gov](https://www.medicaid.gov/medicaid/eligibility-policy/spousal-impoverishment)). |
| `student_status` | `person_id`, `school`, `full_time`, `valid_period` | SNAP student rules; MAGI child age-21 option. |
| `work_requirement_status` | `person_id`, program, `exemption_reason`, `hours`, `valid_period` | SNAP ABAWD, plus Medicaid community engagement per the 2025 federal law **[unverified for RI implementation timing]**. |
| `incarceration` | `person_id`, facility, `valid_period` | |
| `medicare_entitlement` | `person_id`, MBI (identifier), `part_a_start`, `part_b_start`, `part_d_plan`, `premium_free_a`, `buy_in_status`, source (BENDEX/SVES/state buy-in file) | MSP and LIS. |
| `other_coverage` (TPL/MEC) | `person_id`, carrier, `policy_holder_person_id`, coverage type (ESI, Medicare, VA, TRICARE, Marketplace), `valid_period`, source (FDSH non-ESI MEC) | Map to FHIR `Coverage`. |
| `program_participation_external` | `person_id`, program (SSI, SSDI, TANF-other-state, WIC), `valid_period`, source | Categorical eligibility, SSI-related Medicaid. |
| `sanction_disqualification` | `person_id`, program, reason (IPV, drug felony, fleeing felon…), `valid_period` | SNAP ineligible members (273.1(b)(7)). |

**Evidence machinery**

| Entity | Key attributes | Notes |
|---|---|---|
| `fact_type` (registry) | `fact_type_code`, `table_name`, `attributes_json_schema` (versioned), `data_class`, `verification_requirements` (per program), `owner_program?` | Pydantic models → JSON Schema → stored here. |
| `verification_requirement` | `program_id`, `fact_type_code`, condition, `acceptable_sources[]`, `due_days`, `postpone_allowed` (e.g. SNAP expedited) | Data-driven. |
| `verification` | `verification_id`, `fact_row_ref` (table, fact_id, version), method (electronic/doc/collateral/self-attestation-accepted), `source_system`, `request_id`, result, `reasonable_compatibility` (bool + threshold applied), `performed_by`, `performed_at` | Many verifications per fact. |
| `external_data_request/response` | `request_id`, service (FDSH_SSA_COMPOSITE, FDSH_VLP, FDSH_VCI, FDSH_NON_ESI_MEC, SWICA, SAVE, PARIS, NAC, eDRS…), `person_ids[]`, `requested_at`, `payload_ciphertext`, status, `data_class` (FTI/SSA/…), retention policy | Raw payloads are stored encrypted and separately, which is the auditable chain for FTI. |
| `document` | `document_id`, `person_id?`, `case_id?`, doc type, object-store key, SHA-256, `received_channel`, OCR/extraction status, `retention_until`, `data_class` | Linked to verifications via `document_link`. |
| `evidence_change_report` | `report_id`, `case_id`, `reported_by`, `reported_at`, channel, summary | Groups fact edits that came in together (SNAP 10-day reporting, Medicaid change reporting). |

**Case lifecycle**

| Entity | Key attributes | Notes |
|---|---|---|
| `application` | `application_id`, type (initial, renewal, change report, LIS lead, SSA transfer, account transfer from FFM/HealthSourceRI), channel (web, paper, phone, in person, assister, SSA lead), `filed_date` (protected filing date), `signed_by`, `primary_applicant_person_id`, status, `programs_requested[]` | The *submission*. Immutable once submitted; edits become evidence. |
| `application_person` | `application_id`, `person_id`, `is_applying`, `role` (primary, member, non-applicant, auth rep), `raw_answers JSONB` (the as-submitted form) | Keeps the original attestation for appeals. |
| `program` (registry) | `program_code` (MA_MAGI, MA_ABD, MA_LTSS, MSP_QMB/SLMB/QI, LIS, SNAP, RIW/TANF, CCAP, LIHEAP, WIC), `funding_streams`, active | |
| `eligibility_group` (registry) | `program_code`, `group_code` (e.g. 42 CFR 435.119 adult group; T-MSIS ELIGIBILITY-GROUP code), description, `valid_period` | |
| `case` | `case_id`, `program_code`, status, `case_head_person_id`, `assigned_office`, `assigned_worker`, `certification_period` (SNAP), `renewal_due_date`, `open_period` | One case per program or program family, the same "integrated case + program delivery" pattern as Cúram **[unverified naming]**. A person can be in many cases. |
| `case_member` | `case_id`, `person_id`, role, `valid_period` | Who the case is *about*. This is **not** the eligibility unit. |
| `determination` | `determination_id`, `case_id`, trigger (application, change, renewal, mass update/COLA, appeal decision, worker override), `benefit_period` (daterange), `as_of_tx_time`, `rule_package`, `rule_version`, `input_snapshot_id`, `outputs JSONB`, status (draft/final/superseded), `approved_by`, `created_at` | **Immutable.** Superseded rather than updated. |
| `determination_input_snapshot` | `snapshot_id`, `sha256`, `payload JSONB` (encrypted if FTI-bearing), `fact_versions[]` (table, fact_id, version) | Content-addressed. Ensures a determination is reproducible. |
| `assistance_unit` | `unit_id`, `determination_id`, `unit_type` (MAGI_HH, SNAP_HH, SPOUSAL_PAIR, SSI_COUPLE, TANF_AU, CCAP_FAMILY…), `for_person_id` (MAGI is per-person), `size` | Derived. Frozen in the determination. |
| `assistance_unit_member` | `unit_id`, `person_id`, `member_role` (applicant, spouse, tax dependent, counted non-applicant, excluded/ineligible member: income deemed, sponsor) , `counts_in_size`, `income_counted`, `reason_codes[]` | Explains "why is grandma in/out of the household". |
| `eligibility_result` | `determination_id`, `person_id`, `program_code`, `eligibility_group_code`, outcome (eligible/ineligible/pending), `reason_codes[]`, `fpl_percent`, `budget JSONB` | Per person, per program, per determination. |
| `eligibility_segment` | `segment_id`, `person_id`, `program_code`, `eligibility_group_code`, `valid_period`, `source_determination_id`, `retro` (bool), `recorded_period` | **The effective-dated outcome timeline.** Non-overlapping per person+program (temporal key). Feeds MMIS/834/T-MSIS ELG00005/ELG00021. |
| `benefit` / `issuance` | `benefit_id`, `case_id`, `program_code`, `benefit_month`, amount (SNAP allotment, TANF grant), type (regular, supplement, restored, prorated), `source_determination_id`, `issued_at`, EBT ref | SNAP and cash. Medicaid is coverage, not an amount. |
| `patient_liability / spend_down` | `person_id`, `valid_period`, amount, type (post-eligibility treatment of income (PETI), spend-down), `source_determination_id` | LTSS and Medically Needy. |
| `plan_enrollment` | `person_id`, plan/MCO, `valid_period`, reason, 834 control number | Feeds 834. |
| `notice` | `notice_id`, `case_id`, `person_ids[]`, template code+version, `determination_id?`, language, channel, `generated_at`, `mailed_at`, `document_id`, `adverse_action` (bool), `timely_notice_date` | Rendered PDF stored as a Document. |
| `appeal` (fair hearing) | `appeal_id`, `case_id`, `appellant_person_id`, `contested_determination_id`, `filed_date`, `continued_benefits` (aid paid pending), status, `hearing_date`, `decision`, `decision_determination_id` | Point-in-time replay relies on the snapshot. |
| `task` | `task_id`, type, `case_id?`, `person_id?`, `due_at`, SLA clock, assignee/queue, status, `related_entity_ref` | Verification due, interview, renewal, data match alert. |
| `interview / contact_log` | `case_id`, `person_id`, type, datetime, outcome | SNAP interview requirement. |
| `consent` | `consent_id`, `grantor_person_id`, `scope` (data sharing, e-notice, renewal using IRS data, authorized rep, SSA LIS lead), `decision` permit/deny, `provisions JSONB` (actor, purpose, data classes, period), `regulatory_basis`, `valid_period`, signature document | Shaped after FHIR Consent ([FHIR Consent](https://www.hl7.org/fhir/consent.html)). |
| `authorized_representative` | `represented_person_id`, `rep_person_id or org_id`, powers, `valid_period`, consent ref | |
| `organization` | `org_id`, type (employer, facility, MCO, CBO/assister, school), identifiers (FEIN, NPI) | Party subtype. |
| `audit_event` | `event_id`, ts, actor, `on_behalf_of`, action (READ/CREATE/UPDATE/EXPORT/LOGIN/DISCLOSE), entity ref, purpose of use, `data_classes[]`, client IP, request id | Includes **reads** of PII/FTI. Shaped after FHIR AuditEvent. |
| `domain_event` (outbox) | `event_id`, `aggregate_type/id`, `event_type`, payload, ts | Integration fan-out (MMIS, EBT, notices). Not the system of record. |

### 4.3 Mermaid ER diagram (core)

```mermaid
erDiagram
    PERSON ||--o{ PERSON_NAME : has
    PERSON ||--o{ PERSON_DEMOGRAPHIC : has
    PERSON ||--o{ PERSON_IDENTIFIER : has
    PERSON ||--o{ IDENTITY_LINK : "resolved from"
    PERSON ||--o{ RELATIONSHIP : "from"
    PERSON ||--o{ RELATIONSHIP : "to"
    PERSON ||--o{ RESIDENCE : has
    ADDRESS ||--o{ RESIDENCE : at
    PERSON ||--o{ LIVING_GROUP_MEMBER : in
    LIVING_GROUP ||--o{ LIVING_GROUP_MEMBER : has
    PERSON ||--o{ MEAL_GROUP_MEMBER : in
    MEAL_GROUP ||--o{ MEAL_GROUP_MEMBER : has
    PERSON ||--o{ CONTACT_POINT : has
    PERSON ||--o{ TAX_FILING_INTENT : declares
    PERSON ||--o{ TAX_DEPENDENT_CLAIM : "claims / claimed"
    PERSON ||--o{ EMPLOYMENT : has
    EMPLOYMENT ||--o{ INCOME : produces
    PERSON ||--o{ INCOME : receives
    PERSON ||--o{ EXPENSE : pays
    RESOURCE ||--o{ RESOURCE_OWNERSHIP : "owned via"
    PERSON ||--o{ RESOURCE_OWNERSHIP : owns
    PERSON ||--o{ CITIZENSHIP_IMMIGRATION : has
    PERSON ||--o{ DISABILITY : has
    PERSON ||--o{ MEDICARE_ENTITLEMENT : has
    PERSON ||--o{ OTHER_COVERAGE : has
    PERSON ||--o{ INSTITUTIONAL_STAY : has
    FACT_TYPE ||--o{ VERIFICATION_REQUIREMENT : "requires"
    VERIFICATION }o--|| EXTERNAL_DATA_REQUEST : "may use"
    VERIFICATION }o--o{ DOCUMENT : "supported by"
    INCOME ||--o{ VERIFICATION : "verified by"

    APPLICATION ||--o{ APPLICATION_PERSON : includes
    PERSON ||--o{ APPLICATION_PERSON : "appears in"
    APPLICATION }o--o{ CASE : "opens / updates"
    PROGRAM ||--o{ CASE : "administers"
    PROGRAM ||--o{ ELIGIBILITY_GROUP : defines
    CASE ||--o{ CASE_MEMBER : has
    PERSON ||--o{ CASE_MEMBER : "is"
    CASE ||--o{ DETERMINATION : has
    DETERMINATION ||--|| INPUT_SNAPSHOT : "computed from"
    DETERMINATION ||--o{ ASSISTANCE_UNIT : derives
    ASSISTANCE_UNIT ||--o{ ASSISTANCE_UNIT_MEMBER : has
    PERSON ||--o{ ASSISTANCE_UNIT_MEMBER : "counted as"
    DETERMINATION ||--o{ ELIGIBILITY_RESULT : yields
    ELIGIBILITY_RESULT }o--|| ELIGIBILITY_GROUP : "in"
    DETERMINATION ||--o{ ELIGIBILITY_SEGMENT : "establishes"
    PERSON ||--o{ ELIGIBILITY_SEGMENT : has
    DETERMINATION ||--o{ BENEFIT_ISSUANCE : authorizes
    PERSON ||--o{ PLAN_ENROLLMENT : has
    DETERMINATION ||--o{ NOTICE : triggers
    NOTICE ||--|| DOCUMENT : "rendered as"
    CASE ||--o{ APPEAL : has
    APPEAL }o--|| DETERMINATION : contests
    CASE ||--o{ TASK : has
    PERSON ||--o{ CONSENT : grants
    PERSON ||--o{ AUTHORIZED_REPRESENTATIVE : "represented by"
```

(Not shown: `audit_event`, `domain_event` and all `*_history` tables. Every evidence table has `valid_period`, `recorded_period`, `source`, `verification_status` and `attributes JSONB`.)

---

## 5. Deriving MAGI and SNAP households from the same graph

### 5.1 The shared facts
For each person *p* and each benefit month *m*, the rules layer reads the evidence that is valid in *m*, as of transaction time *t*:
- `relationship(p, q, type)`: spouse, parent, step-parent, sibling, child, and so on.
- co-residence: `living_group` membership, or overlapping `residence` at the same address.
- `tax_filing_intent(p, year)` and `tax_dependent_claim(claimant, dependent, year)`.
- `meal_group` (purchase & prepare), `parental_control`.
- age (from DOB), `pregnancy`, `student_status`, `disability`, `citizenship_immigration`, `sanction_disqualification`, `institutional_stay`.

### 5.2 MAGI household (per person: 42 CFR 435.603(f))
Source: [42 CFR 435.603](https://www.law.cornell.edu/cfr/text/42/435.603).

```
for each applicant p:
  if p is a tax filer AND not claimed as a dependent:           # (f)(1)
      HH(p) = {p} ∪ {spouse if joint filer} ∪ {all q: tax_dependent_claim(p, q)}
  elif p is claimed as a dependent by c:                         # (f)(2)
      if exception applies (non-spouse/non-child dependent; child living
         with both parents who don't file jointly; child claimed by
         non-custodial parent):  -> non-filer rule
      else HH(p) = HH(c)
  else (non-filer):                                              # (f)(3)
      HH(p) = {p} ∪ co-resident {spouse, children < 19 (21 if FT student, state option)}
              ∪ (if p < 19/21) co-resident {parents, siblings < 19/21}
  married couples living together are always in each other's HH # (f)(4)
  pregnant member counts as 1 + number of expected children      # 435.603(b) family size [unverified paragraph]
```

- The result is **one `assistance_unit(type=MAGI_HH, for_person_id=p)` per applicant**. A grandmother, her adult daughter and a grandchild can therefore produce three *different* MAGI households from one set of facts.
- **Household income** = the sum of MAGI of members who are expected to be required to file, excluding income of children/tax dependents not expected to be required to file (435.603(d)(2)) [unverified paragraph cite]. "Required to file" is computed from income facts against the IRS filing threshold for the tax year (a rules parameter).

### 5.3 SNAP household (7 CFR 273.1)
Source: [7 CFR 273.1](https://www.law.cornell.edu/cfr/text/7/273.1).

```
start: connected components of persons who (a) co-reside in month m AND (b) share meal_group
then force-merge mandatory groupings regardless of meal_group (273.1(b)(1)):
  - spouses
  - person < 22 living with natural/adoptive/step parent
  - child < 18 under parental_control of another member
allow split: elderly (60+) person unable to purchase/prepare due to permanent
  disability (+ spouse) as separate HH if others' income ≤ 165% FPL      (273.1(b)(2))
mark members excluded but whose income/resources may be deemed (273.1(b)(7)):
  ineligible noncitizens, ineligible students, IPV/drug felony/ABAWD-time-limit
  disqualified, SSA-number refusals, institution residents (with exceptions)
```

- The result is **one `assistance_unit(type=SNAP_HH)`**. Its members have roles: `ELIGIBLE`, `EXCLUDED_INCOME_DEEMED` and `NON_MEMBER` (roomers, boarders, live-in attendants).
- **Same people, different unit.** Example: two adult siblings who live together and buy food together.
  - SNAP: one household.
  - MAGI: two separate households, because they are non-filers, are not each other's tax dependents, and have no spouse/child relationship.
  - The model stores *facts*, so both results fall out without conflicting data entry.

### 5.4 Other units from the same graph
- **LTSS spousal pair:**
  - Built from `relationship(SPOUSE)`, the `institutional_stay` continuous period, and `resource_ownership` (both spouses).
  - The CSRA snapshot date is the start of the first continuous ≥30-day institutionalization ([SSA §1924 spousal impoverishment via Medicaid.gov](https://www.medicaid.gov/medicaid/eligibility-policy/spousal-impoverishment); [Indiana](https://www.in.gov/iltcp/medicaid/spousal-impoverishment-protection-law/)).
  - The snapshot is itself stored as a frozen `determination_input_snapshot` and referenced in later determinations.
- **ABD/SSI-methodology couple:** spouses living together. Deeming from an ineligible spouse or parent uses the same relationship and residence facts.
- **MSP/LIS:** individual or couple (spouse living together), with Medicare entitlement evidence.
- **Future:**
  - TANF/RI Works assistance unit: caretaker relative + dependent children + specified relatives.
  - CCAP family: parents/caretakers + children needing care.
  - LIHEAP household: everyone at the address sharing utilities.
  - WIC: the individual category plus the economic unit.

  All are new `unit_type` values with new rule functions, and no schema change is needed.

### 5.5 Where derived units live
- They are persisted inside each **Determination**, which makes them immutable and explainable.
- A `current_assistance_unit` materialized view gives the latest active unit per case for UI and worklists, refreshed on each new determination.
- A worker **override** (e.g. "treat as separate SNAP household because they purchase and prepare separately") is never an edit to the derived unit. It is a **fact edit** to `meal_group`, with source=CASEWORKER and a justification. The next determination re-derives the unit, which keeps the audit trail honest.

---

## 6. Temporal, audit and determination mechanics in PostgreSQL

### 6.1 Valid time (business effective dates)
- Use `daterange` for valid periods. Use `[start, end)` half-open ranges, with `NULL`/infinity for open-ended.
- **PG 18** supports temporal keys: `PRIMARY KEY (fact_lineage_id, valid_period WITHOUT OVERLAPS)` and `FOREIGN KEY (..., PERIOD valid_period) REFERENCES ... (..., PERIOD valid_period)`. These require `btree_gist` ([PG docs: temporal tables](https://www.postgresql.org/docs/current/ddl-temporal-tables.html); [Neon PG18 temporal constraints](https://neon.com/postgresql/18/temporal-constraints)).
- PG 19 is adding `UPDATE/DELETE … FOR PORTION OF` ([PG 19 devel docs](https://www.postgresql.org/docs/19/ddl-temporal-tables.html)).
- Until PG 19 is GA, implement "split a period" in the application/service layer, a repository function in SQLAlchemy.
- On PG ≤ 17, the equivalent is `EXCLUDE USING gist (person_id WITH =, program_code WITH =, valid_period WITH &&)`.
- Example: `eligibility_segment` must not overlap per (person, program) among *current* rows:

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;
ALTER TABLE eligibility_segment
  ADD CONSTRAINT elig_seg_no_overlap
  EXCLUDE USING gist (person_id WITH =, program_code WITH =, valid_period WITH &&)
  WHERE (superseded_at IS NULL);
```

  `WITHOUT OVERLAPS` cannot take a partial `WHERE`. That is why the bitemporal approach below keeps *current* rows in the main table and moves superseded versions to history.

### 6.2 Transaction time (recorded/system time) and bitemporality
- Each evidence table `X` has a sibling `X_history` with identical columns plus `recorded_period tstzrange`.
- A `BEFORE UPDATE OR DELETE` trigger copies the old row into history, closing its `recorded_period` at `now()` (the pattern used by the `temporal_tables` / `periods` extensions; [periods extension](https://github.com/ludios/periods); [Xata: Postgres as temporal DB](https://xata.io/blog/postgres-as-a-temporal-db)).
- The main table holds the *current belief* for every valid period. Together the two tables answer: "what did we believe on 2026-03-01 about May 2025 income?"
- Corrections update in place (the history row captures the old belief). Successions insert a new valid-period row and shorten the prior one.
- Determinations record `as_of_tx_time`, plus the exact `(fact_id, version)` list in the snapshot. That keeps replay exact even if history were mishandled.

### 6.3 State tables + outbox, not pure event sourcing
- Full event sourcing (rebuilding state from events) carries heavy operational cost, and the GDPR-style "forget me" requirement and purge-by-retention rules are hard to apply to immutable event streams.
- Bitemporal state tables already give replayability for eligibility.
- Use a **transactional outbox** (`domain_event`) for integrations: MMIS 834, EBT issuance, notices, analytics CDC. Consumers can be idempotent workers or Debezium.

### 6.4 Explainability record
`determination.outputs` holds:
- per-person results;
- the derived units with member reasons;
- the full **budget**: gross income by source, disregards, deductions, net, FPL %, limit;
- a **trace**: rule IDs, citations and parameter values, e.g. "7 CFR 273.9(d)(6) shelter cap = $X for FY2027".

Store parameters (FPL tables, SUA, standard deductions, CSRA limits) in a versioned `rule_parameter` table with `valid_period`, or alongside rules as code with versioned YAML (the PolicyEngine pattern). Either way the determination references the version. Notices render reasons from reason codes and trace data, so notice content is reproducible for hearings.

### 6.5 Row-level security and data classes
- Use RLS policies keyed on session settings (`SET LOCAL app.user_id`, `app.roles`, `app.office_ids`, `app.purpose`), set by FastAPI middleware per transaction.
- Policies:
  - Workers see cases in their office/queue or with an assigned task.
  - Clients see only their own `person_id` and household-linked records, where consent allows.
  - Assisters see only applications they are linked to.
- **FTI** (IRS data obtained via IEVS/FDSH) goes in separate tables or schema (`fti.*`) with stricter RLS, separate encryption keys, and read-audit on every access. This follows Pub 1075 commingling/labeling expectations, **[unverified: Pub 1075 specifics not retrieved; confirm against current IRS Pub 1075]**.
- SSA-sourced data is under the CMS/SSA CMA, with similar treatment.
- 42 CFR Part 2 data is unlikely in E&E but can be classed if present.

### 6.6 Encryption and tokenization
- **Application-level envelope encryption** for high-risk fields: SSN, A-number, bank account/routing, document numbers, raw FDSH payloads, contact values.
  - Use AES-GCM with per-data-class DEKs wrapped by a cloud KMS/HSM KEK.
  - Implement as SQLAlchemy `TypeDecorator` columns.
  - The database never sees keys, so a DB dump or compromised DBA credential yields ciphertext (the lesson from the RIBridges breach, above).
- **Blind index** (`HMAC-SHA256(key_bi, normalized_ssn)`) supports equality search and MPI matching. Store `last4` separately for display.
- **pgcrypto:** usable for one-off server-side needs, but it requires sending keys to the DB, so avoid it for core PII **[design judgement]**.
- **pgsodium:** pending deprecation per Supabase; do not adopt ([Supabase pgsodium](https://supabase.com/docs/guides/database/extensions/pgsodium)).
- Disk/TDE encryption at rest and TLS in transit are table stakes, not substitutes.

### 6.7 Auditing
- **Three layers:**
  1. `pgaudit` for DDL/role/privileged statements.
  2. Trigger-based history tables, which give data-change audit plus bitemporality.
  3. An **application `audit_event`** for reads and disclosures with purpose-of-use. Only the app knows *who looked at whose SSN and why*, which FTI and HIPAA accounting-of-disclosures require.
- Ship audit to an append-only, separately-permissioned store (WORM bucket / SIEM).

### 6.8 Partitioning
- Range-partition `audit_event`, `domain_event`, `external_data_request/response` and `*_history` by month.
- `determination` and `determination_input_snapshot` can be partitioned by year.
- Partitioning enables retention purges by `DROP PARTITION`, which matters for FTI/SSA destruction schedules.
- Core person/evidence tables at RI scale (~400k Medicaid + ~150k SNAP people **[unverified]**) do not need partitioning.

---

## 7. Extensibility: adding programs without schema rewrites

| Need | Mechanism |
|---|---|
| New program (e.g. LIHEAP) | Insert `program` + `eligibility_group` rows; add a rules package (`rules/liheap/…`) exposing `derive_units()` and `determine()`; add `verification_requirement` and `notice_template` rows. |
| New fact about a person (e.g. "heating fuel type", "child care provider") | Prefer a **new `fact_type`** stored in the generic `person_fact` table: `(fact_id, person_id or unit-ref, fact_type_code, valid_period, attributes JSONB, source, verification_status)`, with the JSON Schema registered and enforced by Pydantic in the API and by a `CHECK (jsonb_matches_schema(...))` via `pg_jsonschema` **[unverified extension availability on target Postgres host]**. Promote to a dedicated typed table only if heavily queried or cross-program. |
| New attribute on an existing typed fact (e.g. a WIC-specific income flag) | `attributes JSONB` on `income`, keyed under a program namespace (`{"wic": {...}}`), with the schema versioned in `fact_type`. |
| New relationship type | Insert into `relationship_type` code table (with inverse code). |
| New unit type | New `unit_type` code + rule function; stored in generic `assistance_unit`. |
| New verification source | New `external_service` code + adapter; responses land in generic request/response tables. |
| New output interface (e.g. CCAP provider payment) | New outbox consumer. |

**Why not EAV:** EAV loses typing, constraints and query performance, and it makes analytic SQL painful. JSONB with registered JSON Schemas keeps one row per fact, supports GIN indexing, and maps naturally to Pydantic v2 discriminated unions (`fact_type_code` as discriminator).

**Why not JSONB for everything:** money, dates, person references and valid periods must be real columns. They need FK integrity, temporal constraints, RLS predicates and encryption.

---

## 8. Interoperability mapping (internal → external)

| Internal | FHIR R4/R5 | NIEM 6 | X12 | T-MSIS | FDSH / other |
|---|---|---|---|---|---|
| `person` + name/demographic | `Patient` (Medicaid member), `Person` (cross-system), `RelatedPerson` (non-member) | `nc:Person`, `nc:PersonName`, `nc:PersonBirthDate` | 834 NM1/DMG | ELG00002, ELG00003, ELG00015/16 | SSA Composite request |
| `person_identifier` | `Identifier` (system URIs for SSN, MSIS, MBI) | `nc:PersonSSNIdentification`, `nc:IdentificationType` | REF*0F / REF*23 | MSIS-IDENTIFICATION-NUM, ELG00022 | — |
| `relationship` | `RelatedPerson.relationship` (v3-RoleCode); `Patient.link` for identity | `nc:PersonAssociation`, `hs:ParentChildAssociation` etc. | INS02 relationship code | — | — |
| `residence`/`address` | `Address` with `period` | `nc:Location`, `nc:Address` | N3/N4 | ELG00004 | — |
| `assistance_unit` | `Group` (type=person, membership=enumerated, member.period) ([R5 Group](https://hl7.org/fhir/R5/group.html)) | `hs:` case participant / household association | — | — | — |
| `income`, `expense`, `resource` | `Observation` (SDOH profiles) **[unverified fit]** or custom | NIEM HS/Core financial types **[unverified exact names]** | — | — | VCI, SSA income, IRS (FTI) |
| `disability` | `Condition` / `Observation` | `nc:PersonDisability…` **[unverified]** | — | ELG00017 | SSA disability |
| `citizenship_immigration` | US Core / extension | `nc:PersonCitizenship`, immigration types **[unverified]** | — | ELG00002 citizenship/immigration fields **[unverified]** | VLP/SAVE |
| `medicare_entitlement`, `other_coverage` | `Coverage` | — | 834 HD (other coverage COB loops) | ELG00003 dual status **[unverified]** | non-ESI MEC; BENDEX |
| `eligibility_segment` | `Coverage` (payor = state Medicaid, `period`, `class` = elig group/plan) | `hs:` eligibility **[unverified]** | 834 HD + DTP 348/349 | **ELG00005**, **ELG00021** | — |
| `plan_enrollment` | `Coverage.class` (plan) | — | 834 HD03/REF | ELG00014 | — |
| `consent` | `Consent` (decision, provision, regulatoryBasis) | `nc:` consent **[unverified]** | — | — | SSA LIS lead consent |
| `verification`, evidence source | `Provenance` (agent, entity, activity) | `nc:SourceIDText`-style metadata **[unverified]** | — | — | Request/response logs |
| `audit_event` | `AuditEvent` (IHE BALP) | — | — | — | — |
| Referral in (SDOH) | Gravity `ServiceRequest`/`Task` ([SDOH CC IG](https://hl7.org/fhir/us/sdoh-clinicalcare/)) | — | — | — | — |

**Checked since against the primary sources (2026-12-28, #49).** The FHIR column is now code, with
what each record becomes, in [fhir.md](../architecture/fhir.md). In NIEM 6.0 (`niem-model`
6.0-ps02): `nc:PersonAssociation`, `nc:PersonSSNIdentification`, `nc:PersonResidenceAssociation`,
`hs:ParentChildAssociation` and `hs:Eligibility` exist; there is no `nc:PersonDisabilityType`, no
household type in `hs:`, and no consent element in either namespace. The NIEM column is code too,
in [niem.md](../architecture/niem.md), and differs from the table where the model does: coverage is
`hs:SocialServiceProgram` (`hs:Eligibility` says only which programs someone may be considered
for), other coverage is `hs:HealthInsurance`, and the source of a record is `nc:Metadata`.

**Recommendation:**
- Expose a read-only **FHIR R4 façade** for Patient, RelatedPerson, Coverage, Group and Consent. Use it for MCOs, HIE (CurrentCare in RI **[unverified relevance]**) and CMS interoperability rules.
- Use NIEM JSON-LD (NIEM 6 supports JSON) for ACF/inter-state human-services exchanges.
- Generate X12 834 and T-MSIS from `eligibility_segment` and `plan_enrollment` via the outbox.
- Keep mapping specs as code (e.g. `interop/fhir/*.py` Pydantic → `fhir.resources`) with contract tests.

---

## 9. Open questions and risks
1. **Rules engine choice** (separate track): PolicyEngine-US is AGPL and microsimulation-oriented. It is acceptable for an open-source project, but production E&E needs period-precise, evidence-aware evaluation and RI-specific policy. Consider PolicyEngine-style variable graphs in a project-owned package, with PolicyEngine as a shadow calculator.
2. **MPI:** buy (e.g. an open-source MPI such as OpenEMPI/Senzing) or build simple deterministic + probabilistic (Splink) matching **[unverified option evaluation]**. The model supports either via `identity_link`.
3. **Retro and partial-month logic:** Medicaid allows up to 3 months retro coverage. Removing retro for some populations under the 2025 federal law has RI-specific implications **[unverified]**. Segments with `retro=true` and determination `benefit_period` handle this.
4. **Data migration from RIBridges:** legacy case and evidence data will lack valid-time and source quality. Import it with `source = LEGACY_MIGRATION` and `verification_status = INHERITED`.
5. **FTI isolation:** decide early whether the system stores FTI at all, or uses IRS data only transiently for reasonable compatibility and stores just the result. Storing only the outcome significantly reduces Pub 1075 scope **[design judgement; verify with IRS Office of Safeguards]**.
6. **Explainability vs. privacy:** input snapshots duplicate PII. Encrypt snapshot payloads with the highest data-class key present, and give them their own retention clock tied to appeal and audit windows.

---

## 10. Source index (primary URLs used)
- NIEM 6: https://niem.github.io/niem-releases/6.0 · https://docs.oasis-open.org/niemopen/niem-model/v6.0/niem-model-v6.0.html · https://www.oasis-open.org/?p=13433 · https://niem.gov/node/40
- NHSIA: https://acf.gov/nhsia-definition · https://webarchive.library.unt.edu/web/20170125004418/https://www.acf.hhs.gov/about/interoperability · https://www.govinfo.gov/content/pkg/FR-2024-10-28/html/2024-24924.htm
- FHIR: https://hl7.org/fhir/R5/group.html · https://hl7.org/fhir/R4/coverageeligibilityrequest.html · https://www.hl7.org/fhir/consent.html · https://hl7.org/fhir/us/sdoh-clinicalcare/
- X12 834: https://www.stedi.com/edi/x12-003040/834 · https://vamedicaid.dmas.virginia.gov/sites/default/files/2024-10/MES-EDI-834-Companion-Guide_SEP2024.pdf
- MITA: https://www.hhs.gov/guidance/document/part-ii-information-architecture-chapter-3-conceptual-data-model · https://www.hhs.gov/guidance/sites/default/files/hhs-guidance-documents/CMS/part-ii-chapter-4-logical-data-model-3.0.pdf
- T-MSIS: https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/ · https://www.medicaid.gov/tmsis/dataguide/v4/file-segment-layouts/elg-eligible/eligibility-determinants/
- FDSH: https://www.medicaid.gov/faq/2020-04-14/93266 · https://content.dcf.ks.gov/ees/KEESWebHelp/Federal_HUB.htm · https://responsivegov.org/research/the-federal-data-services-hub-the-eligibility-engine-powering-medicaid-health-insurance-marketplaces/
- MSP/LIS leads: https://ssa.gov/OP_Home/ssact/title11/1144.htm · https://www.medicaid.gov/Federal-Policy-Guidance/downloads/SMD10003.PDF
- Regulations: https://www.law.cornell.edu/cfr/text/42/435.603 · https://www.law.cornell.edu/cfr/text/7/273.1 · https://www.medicaid.gov/medicaid/eligibility-policy/spousal-impoverishment
- PolicyEngine/OpenFisca: https://policyengine.github.io/policyengine.py/country-models-us · https://github.com/PolicyEngine/policyengine-us · https://github.com/openfisca/openfisca-core · https://openfisca.readthedocs.io/en/latest/coding-the-legislation/50_entities.html
- Cúram: https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/Developers/DesigningCuramEvidenceSolutions/c_TEMPEVSOL_Architecture2EvidenceCorrectionSuccession1.html · https://public.dhe.ibm.com/software/solutions/curam/6.0.5.0/en/html/Superseded/CuramTemporalEvidenceGuide/c_TEMPEV_OverviewCase.html · https://www.merative.com/support/curam/how-to/faqs-about-evidence-corrections-and-changes-over-time
- Salesforce PSS: https://developer.salesforce.com/docs/atlas.en-us.industries_reference.meta/industries_reference/sforce_api_objects_partyrelationshipgroup.htm · https://developer.salesforce.com/docs/atlas.en-us.246.0.psc_api.meta/psc_api/psc_data_model_application_authorization.htm
- Microsoft: https://github.com/microsoft/Industry-Accelerator-Government
- Nava: https://github.com/navapbc/strata-sdk-rails · https://www.navapbc.com/news/strata-open-source-government-service
- 18F/DBN/CfA/MyFriendBen: https://18f.gsa.gov/2018/10/16/exploring-a-new-way-to-make-eligibility-rules-easier-to-implement · https://github.com/18f/wic_rules · https://beeckcenter.georgetown.edu/wp-content/uploads/2022/02/Benefit-Eligibility-Rules.pdf · https://frontdoorbenefits.substack.com/p/from-inspiration-to-acceleration · https://garycommunity.org/case-study/myfriendben/
- HSDS / Schema.org: https://openreferral.readthedocs.io/en/latest/about/license.html · https://schema.org/GovernmentService
- RIBridges: https://admin.ri.gov/ribridges-alert · https://governor.ri.gov/press-releases/third-party-findings-ribridges-data-breach-released
- Postgres: https://www.postgresql.org/docs/current/ddl-temporal-tables.html · https://neon.com/postgresql/18/temporal-constraints · https://supabase.com/docs/guides/database/extensions/pgsodium · https://github.com/ludios/periods
