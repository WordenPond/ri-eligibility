# Bitemporal evidence

How facts about people are stored (ADR 0005). Code: `api/app/db/temporal.py`, `api/app/db/temporal_ddl.py`, `api/app/services/evidence.py`.

## Two kinds of time

| Column | Type | Meaning |
|---|---|---|
| `valid_period` | `daterange [)` | When the fact is true in the world |
| `recorded_period` | `tstzrange [)` | When the system believed this row: from its insert transaction to the transaction that superseded it (open = current) |

This lets a determination be **replayed exactly as it was made**: `as_of(valid_at=benefit_month, known_at=determination_time)`. That matters for appeals, QC, and retroactive coverage after corrections.

## Identity

- `id`: one row version.
- `fact_id`: one logical fact. All corrections of it share this.
- `lineage_id`: one stream of facts over time, e.g. "Ana's job at Synthetic Grocery". Changes add new facts to the same lineage.

## Operations (`EvidenceRepository`)

| Operation | Use when | Effect |
|---|---|---|
| `record` | A new fact | New fact, new lineage (or a new period in an existing lineage) |
| `correct` | We were wrong | Supersede the current version; insert a new version of the **same fact** |
| `change` | The world changed on a date | Cut the fact at the effective date; a **successor fact** carries the change |
| `end` | The fact stopped being true | Correct the end date (retract if it ends on its first day) |
| `retract` | Entered in error, or shown to be wrong | Stop believing it; no replacement. What shows that can be kept on a closing version (below) |
| `as_of` / `timeline` / `history` | Reads | By valid date and known-at time / across a lineage / all versions of a fact |

Example: wages of $520 from Jan 1. On Jul 1 they rose to $600, which is a **change**. Later we learn the January figure was actually $540, which is a **correction** of the first fact. A determination made in March still replays with $520, because that's what was known then.

**Closing versions.** `retract` with a provenance adds a version of the fact with an **empty**
`recorded_period`. It holds the source and date of the proof that the fact was never so. The system
never believed it, so no `as_of` or `timeline` returns it. `history` does, last.

## Guarantees enforced by PostgreSQL

- **Append-only:** a trigger forbids every UPDATE except closing an open `recorded_period`, and forbids DELETE unless `SET LOCAL rie.allow_purge = 'on'`, which is reserved for legally required purges.
- **One current version per fact:** `EXCLUDE (fact_id =, recorded_period &&)`.
- **No overlapping facts in a lineage at the same time:** `EXCLUDE (lineage_id =, valid_period &&, recorded_period &&)`.
- Every fact has a start date, and its valid period isn't empty.

## Adding an evidence table

1. Subclass `EvidenceBase` and add payload columns only.
2. In the Alembic migration, create the table, then run every statement from `bitemporal_ddl("<table>")`.
3. Add any business singletons as extra exclusion constraints. For example, one legal name per person at a time: `EXCLUDE (person_id =, name_use =, valid_period &&, recorded_period &&)`.
4. Changing `GUARD_FUNCTION` requires a new migration. A test fails if the deployed function drifts from the code.
