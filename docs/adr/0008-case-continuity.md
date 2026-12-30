# 0008. A thin Case for continuity across renewals, not a re-hosting of determinations

- Status: Accepted by the project owner (2026-12-27)
- Date: 2026-12-17

## Context

Issue #45 (renewals and recertifications, including SNAP recertification and Medicaid's 6-month
expansion-adult renewals) needs a renewal somewhere to continue the coverage of an earlier
application, and a place to hold "when is this due again" so a worker's task queue (#48) can
remind someone before it lapses. Neither exists today: `Application` ([docs/architecture/snap-application.md](../architecture/snap-application.md))
is a lean filing record (program, date, applicant, status) with no notion of what came before it,
and `certification_end` is correctly derived rule output inside a `Determination`'s values
(`app/rules/programs/snap/certification.py`), never stored state.

[Research 04](../research/04-data-model.md) sketched a `case` table before this codebase's actual
architecture existed: `case_id, program_code, status, case_head_person_id, assigned_office,
assigned_worker, certification_period, renewal_due_date, open_period`, with `determination`,
`benefit`, `notice`, `appeal` and `task` all foreign-keyed to it. That sketch predates [ADR
0005](0005-person-centric-data-model.md)'s derived-program-units rule and the model as built:

- `Determination.application_id` is already nullable, and `EligibilitySegment` has **no**
  `application_id` or `case_id` at all — it is keyed by `person_id` + `program` + `period`, linked
  only to the `determination_id` that granted it ([docs/architecture/determinations.md](../architecture/determinations.md)).
  A person's segment history already outlives any single application; no case concept is needed
  for eligibility itself to continue.
- `SnapClock` ([docs/architecture/snap-clock.md](../architecture/snap-clock.md)) is entirely the
  30/60-day *initial filing* timeliness clock, computed per `application_id` from that
  application's own determinations and notices. A recertification is a new filing with its own
  30-day clock; this must not change.
- NAC's per-event tracking (`Event = Literal["application", "member_add"]`,
  `app/services/nac_queries.py`) queries people at a specific event on a specific application.
  Recertification is naturally a third event on the *new* application, not something that needs
  to look backward across a case.
- No `task`, `benefit`/`issuance`, case-scoped `notice`, or case-scoped `appeal` table exists
  (#48, #44, #130 cover pieces of these against `determination_id`/`application_id` today).

Importing research 04's `case` as drafted would move `determination`, `notice`, `benefit` and
`appeal` off the keys they already have and onto a `case_id`, duplicating state that is already
correctly derived or already correctly keyed — the "hand-maintained table that duplicates
derived facts" CLAUDE.md rule 3 forbids. It would also be sized for Medicaid/MSP/LTSS renewals
that have not been researched yet (non-MAGI/ABD/MSP/LTSS renewal has no research section as of
this ADR), which cuts against designing for requirements not yet understood.

## Decision

**`case` is additive and narrow: continuity and renewal scheduling only.** It does not own a
determination, a segment, a notice, a benefit or an appeal; those keep the keys they have today
(`application_id`, `determination_id`).

- **`case`**: `case_id`, `program`, `case_head_person_id`, `opened_from_application_id`,
  `renewal_due_date`, `status`. Opened the first time an application for that person and program
  passes; one case per person per program, not per filing.
  - **The hook is program-defined, not one shared method.** SNAP does not call `grant` at all —
    it has no `EligibilitySegment`, and `certification_start`/`certification_end` live only
    inside a determination's `values`, re-read fresh every time
    (`app/services/snap_determinations.py`). SNAP opens or reuses its case directly in
    `SnapDeterminations.determine`, when `row.outcome is Outcome.PASS`, reading
    `certification_end` from that same determination's conclusions. Each program's service owns
    the one line that opens its case; there is no single chokepoint every program passes through.
  - **MSP, EAD, LTSS and MAGI open or continue a case from `SsiEligibility.grant`** (built
    2026-12-17, after first confirming by reading `grant` and its callers in
    `ssi_applications.py`/`medicaid_changes.py` that neither imported `CaseService` nor called
    `continue_or_open`, even though the ADR's first draft described this as already done). `grant`
    is the right hook — exactly where a passing determination is recorded — but only once it
    actually adds a new period, not on a decision that passes yet grants nothing because a better
    group already covers it. EAD and LTSS share one case, since they are ranked within one
    `Program` value (`Program.NON_MAGI_MEDICAID`) and never both current at once; MAGI's own groups
    never replace each other either. The first draft of this ADR assumed `grant` was both
    universal (wrong for SNAP) and already wired for the segment-based programs (wrong for all
    three); both are corrected here. MAGI picked up the same hook for free when its application
    pipeline (#42, #269) was built afterward, since `SsiEligibility.grant` is shared by every
    `ApplicationService` subclass and keyed only on `program` — nothing MAGI-specific was needed.
- **`application_case` links a filing to the case it continues, one row per person.** A single
  `application.continues_case_id` column, this ADR's first attempt, cannot represent an
  application that decides more than one person (MSP, EAD and LTSS can): each needs its own link
  to its own case. The column existed briefly and was replaced by this join table before any
  program but SNAP used it. Everything else about the application — its own determinations, its
  own `SnapClock`, its own NAC event — is unchanged.
- **`renewal_due_date` is recomputed, not hand-maintained.** Each determination made against a
  case's application recomputes it from that determination's own derived renewal date (SNAP's
  `certification_end`; `abd.period_end` for MSP/EAD/LTSS, #231; `magi.eligibility_period` for
  MAGI, #42/#269) and writes the new value. It is a cache of derived state for scheduling and
  worklists, not a second source of truth — if it and the latest determination ever disagree, the
  determination wins.
- **A recertification is a new `Application` row**, not an edit to the old one. It gets the
  normal intake, determination and notice machinery for free, and the new NAC event is
  `recertification` beside `application` and `member_add`.
- **Nothing already built moves.** `SnapClock`, NAC's query/resolution/notice flow, and the
  notice and appeal machinery stay exactly as keyed today. Determinations and segments keep
  accruing exactly as they do now; `case` is a thin pointer alongside them, not a parent of them.

## Consequences

- Issue #45 has a concrete place to link a new filing to the coverage it continues, and a field
  for a task queue (#48) to watch. SNAP, MSP, EAD, LTSS and MAGI all open or continue one now, and
  each program's own rule already sets how long a period lasts before renewal is due
  (`abd.period_end` since #231; `magi.eligibility_period` since #42/#269). The renewal *process*
  itself — ex parte renewal, a prepopulated form, and the notice that coverage ended because a
  renewal wasn't completed (#44) — is what #45 still needs; see
  docs/research/01-ri-medicaid-medicare.md §4.3/§7.3 for the renewal research, done since this
  ADR's first draft.
- A worker's "is this case due for renewal" view reads one row (`case.renewal_due_date`) instead
  of re-deriving it from the latest determination on demand, at the cost of keeping that one
  cache column correct on every relevant determination.
- Because `case` does not re-host determinations, segments or notices, this ADR requires no
  changes to #37 (NAC), #44 (Medicaid notices), #130 (notice delivery) or #159 (the SNAP clock).
  Their code and docs are unaffected.
- A `case` is scoped to one person and one program. A household with several programs (e.g. SNAP
  and MSP) has several cases, consistent with program units already being derived separately per
  program rather than shared.
- If Medicaid's 6-month renewal or another program later needs something a bare `renewal_due_date`
  cannot express, this ADR's case stays the stable, narrow base to extend from — it does not need
  to be redesigned, only added to.
