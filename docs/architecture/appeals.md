# Fair hearings and appeals

Issue #47. Code: `api/app/services/hearings.py`, `api/app/models/hearings.py`,
`api/app/routes/hearings.py`, `api/app/schemas/hearing.py`; the notices:
`api/app/services/hearing_notices.py`, `api/app/notices/hearing.py`, words in `api/notices/hearing/`.
Migrations `0034`, `0039`. Builds on
[determinations.md](determinations.md), [medicaid-notice.md](medicaid-notice.md) and
[snap-notice.md](snap-notice.md).

A household that disagrees with a SNAP, MSP, EAD, LTSS or MAGI decision can ask for a fair
hearing. This owns the request, its scheduling and the hearing officer's decision — it never
rewrites the determination under appeal or its eligibility segments; a reversal or modification
only points a worker to the application and month to redecide, through the ordinary
determine/grant pipeline.

## The tables

Insert-only tables, following the `determination`/`notice_delivery` pattern (#23, #130): one
immutable intake fact, with events layered on top, read by latest.

| Table | Model | Holds |
|---|---|---|
| `hearing_request` | `HearingRequest` | Who asked, against which determination, when, how, why, and whether benefits continue |
| `hearing_schedule` | `HearingSchedule` | When it (or an optional Adjustment Conference) is set for; a later row for the same request reschedules it |
| `hearing_decision` | `HearingDecision` | The hearing officer's outcome; one a `round` (`uq_hearing_decision_round`) |
| `hearing_decision_text` | `HearingDecisionText` | What the hearing officer wrote about it, in one language; the latest counts |
| `hearing_reopening` | `HearingReopening` | The hearing goes on after all: the decision it names no longer stands |
| `hearing_notice` | `HearingNotice` | That a notice of the day, or of the decision, was given, to whom, how and when |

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
3. not yet decided against the household (`UPHELD`, `DISMISSED` or `NO_SHOW` end it; `WITHDRAWN` ends
   it, but for a SNAP household that withdrew by word of mouth only once its days to take that back
   are over: 7 CFR 273.15(k)(2)(v);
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
    redecide_month=date(2027, 1, 1),   # required for REVERSED or MODIFIED, refused otherwise
    written=Written(...),              # required on the merits and for DISMISSED
    withdrawn_orally=None,             # required for a SNAP WITHDRAWN
)
```

**A hearing is decided once** (`AlreadyDecidedError`, 409), unless it is [reopened](#reopening). **Nothing here mutates a `Determination` or an `EligibilitySegment`.** A reversal
or modification only names the application and month a worker redecides — the same pattern
[task-queues.md](task-queues.md) already uses for a renewal: "a link, with the month pre-selected,"
never a rule or endpoint of its own. The new determination that results goes through the ordinary
`determine`/`grant` pipeline like any other redecision.

**A no-show has its own outcome** (`no_show`, #367): dismissed because the household did not appear,
without good cause (42 CFR 431.223(b); 7 CFR 273.15(j)(1)(ii)). It ends continued benefits as a dismissal
does. FNS-366B counts it with withdrawn requests. One recorded before that is `dismissed` like any other.
It is refused before the hearing's day and time, and unless the household, and every representative who
gets a copy, was given the notice of that day in time (`not_told_in_time`): a hearing is held only after
adequate notice (42 CFR 431.240(a)(2); 7 CFR 273.15(l); decision of 2026-12-25). For any other outcome the
page only warns.

**Separation of duties** (42 CFR 431.10(b)): deciding is a hearing officer's authority, kept off
the worker and supervisor roles entirely. `Permission.HEARING_DECIDE` is held only by
`Role.HEARING_OFFICER`; `Permission.HEARING_RECORD` (asking and scheduling) is held by
`Role.ELIGIBILITY_WORKER` and `Role.SUPERVISOR`, never by the hearing officer. A hearing officer
reads and replays the determination under appeal (`Permission.DETERMINATION_READ`,
`DETERMINATION_REPLAY`) but holds none of the broader worker bundle — no `PERSON_WRITE`,
`IDENTIFIER_REVEAL`, `EVIDENCE_RECORD` or `NOTICE_RECORD`.

## Reopening

A decision that was undone stays on record; every reader uses the one that stands (`stands()`).

- **`POST …/reinstate`** (`hearing:record`): a SNAP household that withdrew by word of mouth asked for
  its hearing back (7 CFR 273.15(j)(2); 210-RICR-10-05-2 §2.3.8(B)(4)(b)). It has 10 days from
  receiving the letter that confirms the withdrawal (`snap.hearing.withdrawal_days`); a later one is
  recorded too, since the agency may take it. The time to decide the hearing starts again on the day it
  asked, for the reports too, and delays from before that day no longer count. Reinstating doesn't undo
  a reduction that already took effect.
- **`POST …/vacate-dismissal`** (`hearing:decide`): the hearing officer found good cause for not
  appearing (210-RICR-10-05-2 §2.3.1(E)(3), (4)). The time limit goes on from the request.

Either way the hearing needs a new day, and the notice of it.

## Notices

Two notices, for the household and a copy for each representative who gets one: every representative of
a SNAP household, because the hearing office copies them on everything (210-RICR-10-05-2 §2.3.1(B),
(F)(1)); of a Medicaid applicant, those who may receive notices.

| `kind` | About | What it has to say | To be given |
|---|---|---|---|
| `scheduled` | The day set for the hearing itself, never an adjustment conference | 7 CFR 273.15(l), (p); 218-RICR-20-00-1 §1.23(I)(1); 42 CFR 431.240(a), 431.242; 210-RICR-10-05-2 §2.3.1(B), (Q); R.I. Gen. Laws 42-35-9(b) | 15 days before it, for every program (`hearing.notice_days`; SNAP's own rule asks for 10; decision of 2026-12-25). Any time before it for an expedited one, or when a SNAP household asked for less (`less_notice`) |
| `decision` | How it ended: decided, withdrawn or dismissed | 7 CFR 273.15(j)(2), (q); 42 CFR 431.244(d), (e), 431.245; 210-RICR-10-05-2 §2.3.2, §2.3.3; R.I. Gen. Laws 42-35-12, 42-35-15 | A SNAP withdrawal by word of mouth within 10 days. No other last day is modeled |

**In the hearing officer's own words.** A decision on the merits quotes its findings of fact, reasons,
evidence, rules and effect; a dismissal, its reasons. The officer enters them in each language the notice is
given in, translated by a person (decision of 2026-12-25): without them the notice in that language is refused
(`not_translated`). A text can be corrected until the notice was given in its language
(`already_given`).

A notice says the same each time it is read, but for how to reach the hearing office and legal aid
(`NOTICE_HEARING_OFFICE_*`, `NOTICE_LEGAL_AID_*`). It names the rules of the decision appealed from the rule
that decided and the words of its reason codes, never from the trace, and nothing but the rule when that decision
used federal tax information. One given late is recorded all the same; `day_notice.in_time` says that it was.
After changing a wording, run `python -m tests.hearing_samples` and read the samples it rewrites.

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
| `POST /v1/hearings/{id}/decision-text` | `hearing:decide` | The decision's words in another language, or corrected |
| `POST /v1/hearings/{id}/reinstate` | `hearing:record` | A SNAP household takes its withdrawal back |
| `POST /v1/hearings/{id}/vacate-dismissal` | `hearing:decide` | Good cause for not appearing |
| `GET /v1/hearings/{id}/notice?kind=&language=&representative=` | `determination:read` | The notice of the day, or of the decision |
| `GET`, `POST /v1/hearings/{id}/notice/given` | `determination:read`, `notice:record` | That it was given |
| `GET /v1/hearings/{id}/officer-view` | `hearing:decide` | The record beside the replayed trace |
| `GET`, `POST /v1/hearings/{id}/delays` | `determination:read`, `hearing:record` | Why it is late, when the law excuses it: a postponement, for one ([delays.md](delays.md), #367) |

Every read records a disclosure, the same columns the schema shows. All these tables
carry `pii`/`phi` audit data classes: a request's
reason can touch disability, income or other facts that led to the appeal.

## The pages

- **Asking** (`frontend/src/case/AskForHearing.tsx`, on the decision's page, `hearing:record`): who
  asked, when the decision is about a SNAP household; the day they asked, which is never filled in,
  because benefits go on, and the hearing is to be decided, by that day and not by the day it is
  typed; how; whether benefits go on (yes unless the household said no); and, for Medicaid, whether
  it is expedited.
- **The hearing** (`/hearings/{id}`): the staff who record hearings set and change its day there
  (`frontend/src/case/ScheduleHearing.tsx`), record delays and take a SNAP withdrawal back; the hearing
  officer decides it, writes the decision in each language (`WrittenDecision.tsx`) and can cancel a no-show's
  dismissal. Whether the household was told, and the links to the notices (`/hearings/{id}/notices/scheduled`
  and `/decision`, on the page every notice has), are in `HearingNotices.tsx`. Both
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

**What makes a Medicaid hearing "expedited"**: that the time an ordinary one takes could jeopardize the
person's life, health or ability to attain, maintain or regain maximum function (42 CFR 431.224(a);
210-RICR-10-05-2 §2.4.3(A)). `expedited` is a flag a worker sets by hand; nothing here infers it.

## Not covered yet

- **Other letters about a hearing:** that a request was received (210-RICR-10-05-2 §2.2.1(A)(7)(a)(13)),
  and whether one to expedite it was granted (42 CFR 431.224(b); 210-RICR-10-05-2 §2.4.3(G)).
- **Expedited appeals of people with Medicare and Medicaid in 3 working days** (210-RICR-10-05-2
  §2.4.3(F)(2)): every expedited Medicaid hearing has the 7 of `medicaid.hearing_decision_days`. SNAP's
  own expedited hearings, for households about to move (7 CFR 273.15(i)(2)), have no limit here.
- **Notifying within 60 days.** 7 CFR 273.15(c)(1) counts to the day the household is notified of the
  decision; `decide_by` and the compliance report count to the decision.
- **Asking the hearing office to reconsider, and review in court.** The notice says how; neither is recorded.
- **Applicants reading these notices at `/my-records`.** Staff give them, by hand or by mail.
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
