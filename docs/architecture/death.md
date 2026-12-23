# A person's death

Issue #52. Code: the fact type `death` (`api/app/facts/types.py`), `api/app/services/deaths.py`,
`api/app/routes/death.py`. Tests: `api/tests/test_death.py`, and the death cases in
`api/tests/test_mma.py`.

A death is a fact about the person: the fact type `death`, valid from the day of death and never
ending. Its only attribute is who reported it: `ssa`, `vital_records`, `facility`, `family` or
`other`. How the worker knows is its provenance: a document (a death certificate), the worker's
own finding, a collateral contact, or SSA's data.

| Request | What it does |
|---|---|
| `POST /v1/people/{id}/death` | `{"died_on", "reported_by", "source"}`: the person died that day. `201` with the record's `lineage_id` only, so nothing about the person is sent back |
| `POST /v1/people/{id}/death/retraction` | `{"source"}`: the death was reported in error, and the person is alive. `204` |

Both need `evidence:record`, so workers and supervisors, never assisters, applicants or
representatives.

- **Refused:**
  - a day after today (`422 future_date`);
  - a day before the date of birth on record (`422 before_birth`);
  - a second death while one is on record (`409 already_recorded`). Retract the first to correct
    the day.
  - An unknown person, or a retraction with no death on record, is `404`.
- **Never written over:** a report of death can be wrong. A retraction keeps the death in history,
  believed from when it was recorded until it was retracted, with what showed it was wrong.
- **Merged records:** a death on any record merged into a person is that person's.

## What reads it

- **Dual status and the MMA file** ([mma.md](mma.md)): someone is dual through the month they
  died in and in no month after. The MMA file has one record a person and month (MAPD State User
  Guide v13.0 §§5.2, 7). A death recorded since the last daily file sends an `N` record for each
  month after it. A death retracted since then sends those months again.
- **The buy-in exchange** (#52, next): the code 53 deletion, whose "effective date ... must be the
  month and year of death" (CMS Pub. 100-24 ch. 4 §4.7.1; ch. 2 §2.6.2.1).

A death decides nothing and ends no segment by itself: the files above read it directly.
