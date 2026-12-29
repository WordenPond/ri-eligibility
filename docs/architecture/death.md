# A person's death

Issue #52. Code: the fact type `death` (`api/app/facts/types.py`), `api/app/services/deaths.py`,
`api/app/services/death_endings.py`, `api/app/routes/death.py`, the rule `medicaid.alive`
(`api/app/rules/programs/medicaid/death.py`). Tests: `api/tests/test_death.py`,
`api/tests/test_death_endings.py`, the death cases in `api/tests/test_mma.py`, and
`api/golden/medicaid/alive.yaml` with a death case in each Medicaid application's golden file.

A death is a fact about the person: the fact type `death`, valid from the day of death and never
ending. Its only attribute is who reported it: `ssa`, `vital_records`, `facility`, `family` or
`other`. How the worker knows is its provenance: a document (a death certificate), the worker's
own finding, a collateral contact, or SSA's data.

| Request | What it does |
|---|---|
| `POST /v1/people/{id}/death` | `{"died_on", "reported_by", "source"}`: the person died that day. `201` with the record's `lineage_id` and `decided` (below): ids and codes, nothing about the person |
| `POST /v1/people/{id}/death/retraction` | `{"source"}`: the death was reported in error, and the person is alive. `200` with `decided` |

Both need `evidence:record` and `determination:create`, so workers and supervisors, never
assisters, applicants or representatives.

Both are on the person's page ([case-view.md](case-view.md)), which then links to each decision made
because of it. To confirm a death, or correct its day, it is taken back and recorded again.

**Confirmed** means the source is `document` (a death certificate) or `ssa_sves` (SSA's data):
"factual information confirming the death" (42 CFR 431.213(a)), as the Death Master File is
from 2027 (Social Security Act 1902(ww)(1)(B)(i), P.L. 119-21 §71104). Such a death is recorded as
verified. A report from a facility or family, or a worker's own finding, is recorded unverified,
is read by the MMA and buy-in files as below, and ends no coverage.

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
- **The buy-in exchange** ([buy-in.md](buy-in.md)): coverage that stops at a death is deleted
  with code 53, whose "effective date ... must be the month and year of death" (CMS Pub. 100-24
  ch. 4 §4.7.1; ch. 2 §2.6.2.1).

## Coverage ends

- **When:** a person is eligible through the month they died in and for no month after it
  (`medicaid.alive`, failing `MEDICAID-DECEASED`). Buy-in, and so the Medicare Savings Programs,
  ends "on the last day of the month in which the individual dies" (42 CFR 407.48(a),
  406.26(c)(1)). For full Medicaid no federal or Rhode Island rule found sets the day: eligibility
  here is a month at a time, a month counts when someone was eligible on any day of it (42 CFR
  435.915(b)), and nothing is paid for services after a death (1902(ww)(1)(B)(iii)). So the month
  of death stays covered, the reading that favors the person; T-MSIS reports the day of death
  itself as the enrollment's end (validation rule 2522), which the T-MSIS file will do from the
  fact.
- **Each application rule** (`msp.application`, `abd.ead_application`, `ltss.application`,
  `magi.application`) ends with `living(...)`, as it does with `renewing(...)`: it adds the step
  only when a confirmed death came before the month decided, so every decision already stored
  replays as it was. `ApplicationService.determine` passes each person's death on record when the
  decision is made.
- **At once:** recording a confirmed death decides, on every application whose coverage of the
  person (on any merged record) goes on past the month of death, the month after it
  (`DeathEndings.end`). `decided` lists each: its `determination_ids`, or `waiting` with the code
  of why it couldn't be decided yet (`parameters_not_reviewed`, for example), and a worker decides
  it later the usual way.
- **No advance notice:** the notice may be sent no later than the date of action (42 CFR
  431.213(a)). The termination still waits for its notice to be recorded as given (and every copy
  due to a representative), but then takes effect from the month decided however late it is, and
  is never refused as too late (`MedicaidChanges.change`, `NoticeService.record_given`). Rhode Island's
  appeal rules (210-RICR-10-05-2) have no exception of their own; the federal one applies.
- **Reported in error:** retracting the death decides again each month that failed for it
  (`DeathEndings.restore`); a month that passes is granted again from the day the coverage ended
  (1902(ww)(1)(C): "re-enroll such individual ... retroactive to the date of such
  disenrollment"), for a period counted from that month, which can run past the old one.
- **SNAP** reads no death yet: its notice exemption covers only a household whose members have all
  died (7 CFR 273.13(b)(2); 218-RICR-20-00-1 §1.14), and a member's death is a change to report.
