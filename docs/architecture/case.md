# Case: continuity across renewals

Issue #45. ADR [0008](../adr/0008-case-continuity.md). Code: `api/app/services/cases.py`,
`api/app/models/case.py`, migrations `0026`, `0027`. Builds on
[determinations.md](determinations.md) and [snap-application.md](snap-application.md).

A case links a later filing to the coverage it continues, and caches when the next renewal is
due. It does not own a determination, a segment, a notice or an appeal — those keep the keys they
already have (`application_id`, `determination_id`). It is additive, not a parent of anything
already built.

## The tables

The model is `Case` (`app/models/case.py`); the table is `eligibility_case`, not `case`, because
`case` is a reserved SQL keyword.

| Column | Meaning |
|---|---|
| `program` | One case per person per program, not per filing |
| `case_head_person_id` | Who the case is about |
| `opened_from_application_id` | The application that opened it, a real foreign key |
| `renewal_due_date` | Recomputed from the latest determination's own derived renewal date, never hand-maintained. If this and the determination ever disagree, the determination wins |
| `status` | `open` or `closed` |

**`application_case`** links a filing to the case it continues, one row per person: an
application with several applying people (MSP, EAD, LTSS can decide more than one person on one
filing) can continue a different case for each. `application.continues_case_id`, a single column,
cannot represent that — it existed briefly (migration `0026`) and was replaced by this join
table (`0027`) before any program but SNAP used it. Insert-only, and set once: a person's link
for an application never changes once `CaseService.continue_or_open` has recorded it.

**Merges are resolved on every lookup.** `of_application` and `open_for` search under every
person record that has since merged into the one asked about (`PersonService.records_of`, the
same pattern #182 uses), not just the exact id given — a case opened before a recertification's
person records were merged (`tests.test_snap_determinations._again`) would otherwise be
unreachable under the surviving id.

## Who opens one, and when

There is no single chokepoint every program passes through, because not every program grants
eligibility the same way:

- **SNAP never calls `grant`** — it has no `EligibilitySegment`; `certification_start` and
  `certification_end` live only inside a determination's `values`, re-read fresh every time.
  `SnapDeterminationService.determine` opens or continues the case directly, only on the first
  approval of an application (`not changes.decided_before(row)`), never on a later-month
  redecision of the same application and never for a demo decision. The renewal date comes from
  `conclusions(row)["certification_end"]`.
- **MSP, EAD and LTSS** call `DeterminationService.grant` through `SsiEligibility.grant`
  (`app/services/ssi_eligibility.py`), which already runs exactly when a determination passes.
  Once `grant` actually adds a new period — not on a decision that passes but grants nothing,
  because a better group already covers it — `SsiEligibility` opens or continues the case for
  that person and program, found by `CaseService.open_for` (person + program alone: these three
  programs already have `EligibilitySegment` history to key off, unlike SNAP, which has to scan
  prior applications itself).
  - EAD and LTSS open **one shared case**, not two: they are ranked within the same `Program`
    value (`Program.NON_MAGI_MEDICAID`), because LTSS replaces EAD and never both are current at
    once (`ssi_eligibility.RANKS`).
  - Medicaid has no notice of adverse action yet (#44), so a later decision that gives less is
    recorded and changes nothing (`medicaid_changes.py`); it therefore never reaches the case
    hook either, since `grant` returns nothing granted for it.

```python
cases = CaseService(session)
case = cases.continue_or_open(
    program=Program.SNAP,
    application=application,            # the application that just passed
    person_id=applicant_id,
    continues_application_id=found,     # the prior application this one recertifies, or None
    renewal_due_date=certification_end,
)
```

`continues_application_id=None` (or `existing_case=None`, when the caller already has the case
by some other means) opens a new case, with `application` as `opened_from_application_id`. Given
one, its case is reused and `renewal_due_date` is updated on it (an audited `UPDATE`, only when
the value actually changes).

## Finding the prior application (SNAP)

`SnapDeterminationService.recertifies(application, known_at)` finds the prior application this
one recertifies, if any: the same query `certified_until` already used for expedited-service
screening (273.2(i)(4)(iv)), now also returning *which* application matched, not only the date.
When more than one prior application still certifies the household, the one with the later end
wins.

**RI has no 30-day late-filing grace period** (218-RICR-20-00-1 §1.7(A)(2);
[docs/research/03-snap.md](../research/03-snap.md) §4.4): the moment a certification period
expires, the next filing is a new *initial* application, not a recertification. It is prorated by
the same formula as any other initial application, and opens a case of its own — nothing links it
to the one before it.

## Not built yet

- A worker's screen for a case or its renewal date (#45, #48).
- `CaseService.due_for_renewal` exists (open cases of a program due on or before a date) but has
  no caller yet; it is for #48's task queue.
- MAGI's application and determination pipeline does not exist at all (#42); MAGI renewal (and
  MAGI's own Case wiring) waits on that.
- The MSP/EAD/LTSS and MAGI renewal rules themselves — the policy research is in
  [docs/research/01-ri-medicaid-medicare.md](../research/01-ri-medicaid-medicare.md) §4.3, §7.3;
  the expansion-adult 6-month renewal cycle is self-executing federal law (SSA §1902(e)(14)(L),
  SMD #26-001) from 2027-01-01, **not yet codified in 210-RICR-30-00-3**, which still says 12
  months — a rule implementing it cites the federal statute, not that section.
