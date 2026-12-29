# 0006. Rules as cited, effective-dated Python with YAML parameters

- Status: Accepted by the project owner (2026-12-27)
- Date: 2026-12-11

## Context
Rules change frequently, for example under P.L. 119-21 through 2028. Each rule must cite its law and be explainable in notices and at hearings. Reviewers must be able to test rules, and the rules code must stay compatible with Apache-2.0. Options evaluated were hand-coded Python, OpenFisca, PolicyEngine-US, DMN/Drools, Oracle Policy Automation, IBM ODM, Catala and LLM-assisted authoring. See [research 05](../research/05-rules-engine-and-compliance.md) Part A.

## Decision
- Rules are typed Python functions (Pydantic in and out), registered with `id`, `program`, `citation` and `effective` range. The evaluator selects rule versions by the relevant date: benefit month, application date, or renewal date.
- Parameters are stored as dated YAML in Git, in an OpenFisca-compatible shape. CI rejects any value missing a citation and any overlapping effective periods. Parameters are loaded into Postgres with bitemporal tracking.
- Every determination emits an explanation trace: a criteria tree, inputs with their evidence source, parameter values with citations, and reason codes mapped to notice templates. The trace is persisted with the git SHA and a parameter snapshot hash so the determination can be replayed.
- Golden test cases are written in YAML that policy reviewers can author, plus property-based tests.
- PolicyEngine-US (AGPL-3.0) is used only as an out-of-process, non-gating CI oracle. It is never imported or distributed.
- A Catala pilot for the SNAP allotment chain is optional, in phase 2.
- LLM output may only produce draft parameters and tests, marked `llm-draft` until a human approves them. LLMs are never used at runtime.

## Consequences
- We own and maintain the engine, which is small.
- Policy staff review YAML and generated decision tables rather than code.
- The AGPL boundary needs a legal opinion (#58) before the oracle job is enabled. The oracle is built (#26, [policyengine-oracle.md](../architecture/policyengine-oracle.md)): PolicyEngine's own published image, unmodified and pinned by digest, reached over HTTP only, behind the flag `POLICYENGINE_ORACLE`, which is off by default and refused in production. The boundary is set out in [licensing.md](../licensing.md).
