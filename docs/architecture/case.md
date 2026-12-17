# Case: continuity across renewals

Issue #45. ADR [0008](../adr/0008-case-continuity.md). Code: `api/app/services/cases.py`,
`api/app/models/case.py`, migration `0026`. Builds on [determinations.md](determinations.md) and
[snap-application.md](snap-application.md).

A case links a later filing to the coverage it continues, and caches when the next renewal is
due. It does not own a determination, a segment, a notice or an appeal — those keep the keys they
already have (`application_id`, `determination_id`). It is additive, not a parent of anything
already built.

## The table

The model is `Case` (`app/models/case.py`); the table is `eligibility_case`, not `case`, because
`case` is a reserved SQL keyword.

| Column | Meaning |
|---|---|
| `program` | One case per person per program, not per filing |
| `case_head_person_id` | Who the case is about |
| `opened_from_application_id` | The application that opened it. Not a foreign key: a hard FK here and `application.continues_case_id` pointing the other way would be a cycle between the two tables. Set only from a committed `application.id` by `CaseService`, never from client input |
| `renewal_due_date` | Recomputed from the latest determination's own derived renewal date, never hand-maintained. If this and the determination ever disagree, the determination wins |
| `status` | `open` or `closed` |

`application.continues_case_id` is nullable: null for a first-time application, set once a
decision finds the filing continues an existing case.

## Who opens one, and when

There is no single chokepoint every program passes through, because not every program grants
eligibility the same way:

- **MSP, EAD and LTSS** call `DeterminationService.grant` to record an `EligibilitySegment` —
  the right place to open or reuse a case, since it already runs exactly when a determination
  passes — but as of #45's SNAP-only slice, `grant` does not open or reuse a case yet for these
  three programs. Wiring it is still open work, not done by calling `grant` alone.
- **SNAP never calls `grant`** — it has no `EligibilitySegment`; `certification_start` and
  `certification_end` live only inside a determination's `values`, re-read fresh every time.
  `SnapDeterminationService.determine` opens or continues the case directly, only on the first
  approval of an application (`not changes.decided_before(row)`), never on a later-month
  redecision of the same application and never for a demo decision. The renewal date comes from
  `conclusions(row)["certification_end"]`.

```python
cases = CaseService(session)
case = cases.continue_or_open(
    program=Program.SNAP,
    application=application,            # the application that just passed
    continues_application_id=found,     # the prior application this one recertifies, or None
    case_head_person_id=applicant_id,
    renewal_due_date=certification_end,
)
```

`continues_application_id=None` opens a new case, with `application` as
`opened_from_application_id`. Given one, its case is reused and `renewal_due_date` is updated on
it (an audited `UPDATE`, only when the value actually changes).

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

- **MSP, EAD and LTSS do not open or reuse a case at all yet.** `SsiEligibility.grant` (called
  from `ssi_applications.py` and `medicaid_changes.py`) writes an `EligibilitySegment` but never
  calls `CaseService`. This is the actual prerequisite for renewing any of the three, not the
  renewal rule itself.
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
