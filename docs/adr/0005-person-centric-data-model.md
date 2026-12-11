# 0005. Person-centric, bitemporal data model with derived program units

- Status: Accepted (2026-12-11; maintainers directed Phase 1 implementation to proceed)
- Date: 2026-12-11

## Context
One system must determine MAGI Medicaid, non-MAGI/ABD/LTSS Medicaid, Medicare Savings Programs and SNAP for the same people, and it must be extensible to more programs. These programs group the same people differently:
- MAGI households are formed per person from tax relationships (42 CFR 435.603(f)).
- SNAP households are formed from who purchases and prepares food together, plus mandatory members (7 CFR 273.1).
- LTSS looks at the spousal pair.

Retroactive coverage, renewals, appeals and quality control all need to know what was true at a given time and what the agency knew at that time. See [research 04](../research/04-data-model.md) and [synthesis](../research/00-synthesis.md) §4.

## Decision
- **Source of truth** is a person graph: Person, Identifier, typed and directed effective-dated Relationships, Residence, living group and meal group. A typed **evidence** layer sits on top of it.
- **Every evidence row is bitemporal:** a valid-time `daterange` plus a recorded-time `tstzrange`. Each row also carries its source and verification status, and distinguishes corrections from changes. Rows are append-only; history is kept in trigger-maintained history tables.
- **Program units are derived** by rules modules at determination time and frozen into **immutable Determinations**. Each Determination stores the ruleset version, an input snapshot, the units, the result and the explanation trace. Units are never stored as hand-maintained truth.
- **Lifecycle entities** are separate from facts: Application, Program Case, Determination, Eligibility Segment, Benefit/Issuance, Notice, Appeal, Task, Document and Consent.
- **Extensibility:** core concepts live in strict relational tables. Program-specific attributes go in JSONB, validated by a versioned fact-type registry generated from Pydantic. No entity-attribute-value (EAV) tables.
- **Interoperability** (FHIR, NIEM 6, T-MSIS, X12 834, Federal Data Services Hub, MMA/buy-in, NAC) is handled by mapping layers. These formats are not the internal model.
- **Security in the schema:** every field carries a data-classification tag (PII/PHI/FTI/SSA) that drives encryption, row-level security, logging and export. SSNs use application-layer envelope encryption plus a blind index.

## Implementation

The bitemporal evidence mechanics are described in [docs/architecture/bitemporal-evidence.md](../architecture/bitemporal-evidence.md). Exclusion constraints use btree_gist, which works on PostgreSQL 15+, rather than PG 18 `WITHOUT OVERLAPS`, because they express the combined valid-and-recorded-time overlap rule directly.

## Consequences
- More up-front modeling and query complexity, because of temporal joins.
- Retroactive and replayable determinations, appeals and QC become straightforward.
- Adding a program does not require rewriting the core schema.
- Requires PostgreSQL 18 for `WITHOUT OVERLAPS`, or GiST exclusion constraints on earlier versions.
