# Fair hearings and appeals

Issue #47. Code: `api/app/services/hearings.py`, `api/app/models/hearings.py`,
`api/app/routes/hearings.py`, `api/app/schemas/hearing.py`. Migration `0031`. Builds on
[determinations.md](determinations.md), [medicaid-notice.md](medicaid-notice.md) and
[snap-notice.md](snap-notice.md).

A household that disagrees with a SNAP, MSP, EAD, LTSS or MAGI decision can ask for a fair
hearing. This owns the request, its scheduling and the hearing officer's decision — it never
rewrites the determination under appeal or its eligibility segments; a reversal or modification
only points a worker to the application and month to redecide, through the ordinary
determine/grant pipeline.

## The tables

Three insert-only tables, following the `determination`/`notice_delivery` pattern (#23, #130): one
immutable intake fact, with events layered on top, read by latest.

| Table | Model | Holds |
|---|---|---|
| `hearing_request` | `HearingRequest` | Who asked, against which determination, when, how, why, and whether benefits continue |
| `hearing_schedule` | `HearingSchedule` | When it (or an optional Adjustment Conference) is set for; a later row for the same request reschedules it |
| `hearing_decision` | `HearingDecision` | The hearing officer's outcome; at most one per request (`uq_hearing_decision_request`) |

`hearing_request.determination_id` is always set: a worker resolves which decision is being
appealed before recording the request, the same way `NoticeDelivery` always points to one
determination — this is a deliberate simplification over a looser "I disagree with my notice"
intake that has no triage state modeled anywhere else in this codebase.

## Asking for a hearing

```python
hearings = HearingService(session)
row = hearings.request(
    determination,                  # the decision being appealed
    person_id=determination.person_id,
    requested_on=date.today(),
    channel=HearingChannel.PHONE,
    reason="disagree with the income used",
    continued_benefits_elected=True,  # the default
)
```

**Recorded even when late.** Lateness decides whether benefits continue
(`within_continuation_window`), never whether the request itself is kept: a household can ask for
a hearing at any time, and 42 CFR 431.221/7 CFR 273.15(c)(1) only bound the window for a timely
one, not whether a late one may be heard at all.

**Continuation of benefits defaults differently by program**, by the user's documented reading of
the two citations:
- **Medicaid** (MSP, EAD, LTSS, MAGI): continues automatically for any timely request unless the
  household declines (42 CFR 431.230 reads as "if the request is made before the date of action,"
  with no separate election described). `continued_benefits_elected` defaults to `True`.
- **SNAP**: research 03 §4.6/§8.2 frames this as a trackable "continued-benefits flag" the
  household elects at intake; the same column carries it, set by the worker taking the request.

## Continuation of benefits

`HearingService.pending_continuation(application_id, person_id, program)` is exactly the function
[medicaid-notice.md](medicaid-notice.md) and [snap-changes.md](snap-changes.md) used to say was
missing: a hearing request against this application and person that is

1. requested in time (`within_continuation_window`: on or before the day a reduction or
   termination takes effect — `medicaid.adverse_action_days` or `snap.adverse_action.days`, both
   already cited and reused here, never re-derived);
2. with continuation elected; and
3. not yet decided against the household (`UPHELD` or `DISMISSED` end it; `WITHDRAWN` ends it;
   `REVERSED`/`MODIFIED` are superseded by the redecision, not by this check).

`None` when nothing blocks the change.

**`MedicaidChanges.take_effect`** and **`SnapChanges.take_effect`** call this before ending or
granting anything. The notice is still recorded as given — that is a fact about what the household
was told, not about whether the change may proceed — only the reduction or termination itself is
held up. SNAP checks per person: a household member nobody asked a hearing for is still ended on
schedule, while the one whose hearing is pending keeps their period. Medicaid applications decide
one person at a time, so there is only one person to check.

## Scheduling

```python
hearings.schedule(
    hearing,
    scheduled_for=datetime(2027, 1, 15, 10, tzinfo=RHODE_ISLAND),
    adjustment_conference=False,  # SNAP's optional preceding step
    location="DHS office, Providence",
)
```

A later call for the same request reschedules it; `latest_schedule` reads the most recent row.
**The Adjustment Conference** (SNAP, RI §1.23, optional) is modeled minimally, as a flag on the
schedule and nothing more: research 03 §4.6 says only that it is optional and that households are
told about Rhode Island Legal Services, with no further RICR citation for its process. Resolving
the dispute there is recorded as a withdrawn hearing request (below); it has no distinct outcome of
its own.

## Deciding

```python
hearings.decide(
    hearing,
    outcome=HearingOutcome.REVERSED,   # UPHELD, MODIFIED, WITHDRAWN, DISMISSED or NO_SHOW
    decided_on_day=date.today(),
    rationale="income was miscounted; see corrected evidence",
    redecide_month=date(2027, 1, 1),   # required for REVERSED or MODIFIED, refused otherwise
)
```

**A hearing is decided once** (`AlreadyDecidedError`, 409): `hearing_decision` allows at most one
row per request. **Nothing here mutates a `Determination` or an `EligibilitySegment`.** A reversal
or modification only names the application and month a worker redecides — the same pattern
[task-queues.md](task-queues.md) already uses for a renewal: "a link, with the month pre-selected,"
never a rule or endpoint of its own. The new determination that results goes through the ordinary
`determine`/`grant` pipeline like any other redecision.

**A no-show has its own outcome** (`no_show`, #367): dismissed because the household did not appear,
without good cause (42 CFR 431.223(b); 7 CFR 273.15(j)(1)(ii)). It ends continued benefits as a dismissal
does. FNS-366B counts it with withdrawn requests. One recorded before that is `dismissed` like any other.
Vacating a dismissal for good cause (210-RICR-10-05-2 §2.3.1(E)(3)) isn't modeled: a hearing is decided
once.

**Separation of duties** (42 CFR 431.10(b)): deciding is a hearing officer's authority, kept off
the worker and supervisor roles entirely. `Permission.HEARING_DECIDE` is held only by
`Role.HEARING_OFFICER`; `Permission.HEARING_RECORD` (asking and scheduling) is held by
`Role.ELIGIBILITY_WORKER` and `Role.SUPERVISOR`, never by the hearing officer. A hearing officer
reads and replays the determination under appeal (`Permission.DETERMINATION_READ`,
`DETERMINATION_REPLAY`) but holds none of the broader worker bundle — no `PERSON_WRITE`,
`IDENTIFIER_REVEAL`, `EVIDENCE_RECORD` or `NOTICE_RECORD`.

## The hearing officer's view

`GET /v1/hearings/{id}/officer-view` (`hearing:decide`) returns the hearing record beside
`DeterminationService.replay(determination_id)` — does today's system reproduce the appealed
decision exactly, and if not, what differs? The same FTI refusal `replay` already enforces applies
unchanged: a hearing officer without `fti:read` gets 403, inherited rather than re-solved here.

## The API

| Route | Permission | What |
|---|---|---|
| `POST /v1/hearings` | `hearing:record` | Record a request |
| `GET /v1/hearings/{id}` | `determination:read` | The request with its latest schedule and decision |
| `GET /v1/hearings?application_id=` | `determination:read` | Every request against an application |
| `POST /v1/hearings/{id}/schedule` | `hearing:record` | Record or change when it is set for |
| `POST /v1/hearings/{id}/decide` | `hearing:decide` | Record the hearing officer's decision |
| `GET /v1/hearings/{id}/officer-view` | `hearing:decide` | The record beside the replayed trace |
| `GET`, `POST /v1/hearings/{id}/delays` | `determination:read`, `hearing:record` | Why it is late, when the law excuses it: a postponement, for one ([delays.md](delays.md), #367) |

Every read records a disclosure, the same columns the schema shows. `HearingRequest`,
`HearingSchedule` and `HearingDecision` all carry `pii`/`phi` audit data classes: a request's
reason can touch disability, income or other facts that led to the appeal.

## The pages

- **Asking** (`frontend/src/case/AskForHearing.tsx`, on the decision's page, `hearing:record`): who
  asked, when the decision is about a SNAP household; the day they asked, which is never filled in,
  because benefits go on, and the hearing is to be decided, by that day and not by the day it is
  typed; how; whether benefits go on (yes unless the household said no); and, for Medicaid, whether
  it is expedited.
- **The hearing** (`/hearings/{id}`): the staff who record hearings set and change its day there
  (`frontend/src/case/ScheduleHearing.tsx`) and record delays; the hearing officer decides it. Both
  see the day it is set for and the day to decide it by. A time sent without its zone is the time
  in Rhode Island.
- **The task list** has every hearing not over yet ([task-queues.md](task-queues.md#hearings-hearings)).

## Deadlines

`decide_by` on a hearing (`app/services/hearing_deadline.py`) is its program's limit below, extended
by the delays on record that the law excuses, worked out as the compliance report does
([delays.md](delays.md)). It is null when the figure is not on record or not reviewed, and while such
a delay goes on (`on_hold`).

| Figure | Value | Citation | Enforced how |
|---|---|---|---|
| Medicaid request window | 30 days, from 5 days after mailing | `medicaid.hearing_days`; 210-RICR-10-05-2 §2.2.1(A)(9); 42 CFR 431.221(d) | Shown in the notice (already built); not refused here — a late request is still recorded |
| SNAP request window | 90 days | `snap.hearing.days`; 7 CFR 273.15(g) | Same |
| Medicaid decision deadline | 90 days ordinary, 7 working days expedited | `medicaid.hearing_decision_days`; 42 CFR 431.244(f)(1)(ii), (f)(3)(i) | Not enforced as a system deadline — shown as a due date (`business_days_after` for the expedited track; working days, skipping weekends, federal holidays not modeled) |
| SNAP decision deadline | 60 days | `snap.hearing.days`; 7 CFR 273.15(c)(1) | Same |
| Continuation window | On or before the date of action / within the notice period | 42 CFR 431.230; 7 CFR 273.15(k) | Enforced: gates `pending_continuation` |

**What makes a Medicaid hearing "expedited"** (42 CFR 431.244(f)(3)(i)'s 7-working-day track) has no
found citation defining the trigger, unlike SNAP's expedited-service screening, which is fully
cited and implemented. `expedited` is a flag a worker sets by hand; nothing here infers it.

## Not covered yet

- **The hearing decision notice to the household** (42 CFR 431.244(f); 7 CFR 273.15(q)): only the
  internal record of the decision (`hearing_decision`) exists. Writing a rendered, translated,
  cited notice of the outcome is left where #44 left every other unbuilt notice — a cited gap, not
  a guess, since the exact required content elements for this one were not worked out in research.
- **Decision-deadline enforcement.** The 90/60/7-day figures are shown as due dates; nothing is
  refused, and nobody is warned, when one has passed. There is no existing pattern in this codebase for enforcing a
  *decision* deadline on a human process step (the application clocks enforce *agency* decision
  deadlines, not a hearing officer's).
- **The 8 exceptions to advance notice and the fraud-shortened notice** (42 CFR 431.213, 431.214;
  7 CFR 273.13(b)): `medicaid_changes.py` and `snap_changes.py` already say nothing detects these
  triggers. A hearing being pending doesn't change that — it only adds a second reason
  `take_effect` can hold still, beside a notice given too late.
- **IPV / administrative disqualification hearings** (7 CFR 273.16): a different track than a fair
  hearing on eligibility; out of scope for the research this issue cites.
- **Telling the household the day of its hearing.** Recording the day tells nobody: there is no
  notice of it, and the page says so.
