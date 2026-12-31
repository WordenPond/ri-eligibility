# Reports and metrics

#332 to #334 and #399, after [ADR 0012](../adr/0012-reporting-package.md) and
[research 07](../research/07-reporting-requirements.md). Totals for supervisors, counted from the
records by the `reports` worker when someone asks, and kept. Nothing is sent, and no report is a
State or federal filing. A report run to be submitted is kept apart, for good
([below](#reports-run-to-be-submitted)).

Each report has a `GET` and a `POST` with the same address:

| Report | Its period | What it gives |
|---|---|---|
| `/v1/reports/caseload` | `since&until` | Volume, processing time, approvals and denials, notices and renewals, by program. Our own plain measures |
| `/v1/reports/fns-366b` | `fiscal_year&quarter` | Lines 3 to 7 of FNS-366B, for a quarter of a federal fiscal year (which begins October 1) |
| `/v1/reports/performance-indicators` | `year&month` | CMS Performance Indicators 5 and 7 to 12, for a calendar month |
| `/v1/reports/compliance` | `since&until` | How the time limits in the law were kept, by program. Our own measures |
| `/v1/reports/eligibility-processing` | `year&month` | CMS Eligibility Processing Data, the monthly report, metrics 1 to 13 |
| `/v1/reports/eligibility-processing-update` | `year&month` | The same month again, with what became of the renewals then pending |

| Endpoint | What it does |
|---|---|
| `POST` a report, `?as_of` too | Asks for it to be counted, as of now unless `as_of` says otherwise: `202` with the request |
| `GET` a report, `?as_of` too | The latest count of the period (`as_of` the latest count as of that moment): `200`, with `counted_at` and `preparing` (a newer one is being counted). `202` with the request while the first is counted, `404` `not_counted` when nobody asked |
| `GET /v1/reports/requests/{id}` | A request: `preparing`, `counted` or `refused` (`count_failed`, `updates_another_report`), and the run it made |
| `POST /v1/reports/runs` | Asks for a federal report to be run and kept: `202` with the request, whose `run` names it once counted |
| `GET /v1/reports/runs?before`, `/runs/{id}` | The reports kept, newest first, and one of them |
| `GET /v1/reports/runs/{id}/worksheet?copy=agency\|others` | One as CSV, to enter it from, or to give to others |

Code: `app/reports/` (`records.py` is shared; one module for each report; `worker.py` counts),
`app/services/report_requests.py`, `app/schemas/reports.py`, `app/routes/reports.py`.

## Counted by a worker, and kept

A report reads every decision of its period, and at a State's volumes that takes minutes, not the
second a page may take ([load-test.md](load-test.md), #399). So the API never counts one. It records
what was asked for, and the `reports` service counts it (ADR 0012, as changed on 2026-12-31).
- **`report_request`** (insert-only): the report, its period, `as_of`, whether it is to be kept as a
  run, which run it updates, who asked and when. Asking again for what is already waiting gives the
  same request, so a page that is reloaded counts nothing twice. A run to keep is always new.
- **The worker** (`python -m app.reports.worker`, its own container in every Compose file) takes the
  oldest requests waiting, one at a time. Each is held by a transaction-level advisory lock, so two
  workers never count one, and one that stops leaves it to the next. It counts as `report-worker`,
  for the purpose `reporting`, on behalf of whoever asked, and records the count as written by it in
  the audit log.
- **`report_count`** (insert-only): what it counted, the same totals the API used to give, with when
  it started and finished and the release; or why it couldn't (`count_failed`, logged with the
  request's id and nothing of the error's message). A count is never replaced: a newer one is
  another request.
- **What is kept is totals**, about nobody, as a run is. A count for the screen and a run differ
  only in that a run is also kept in `report_run`, can be updated, and has a worksheet.
- A count shows what was on record at its `as_of`. Counting again is a button on the page; nothing
  counts by itself, and no job runs on a schedule.

Not here: CMS-64, which reports spending this system doesn't have, and files about people (T-MSIS is
in [tmsis.md](tmsis.md), the MMA and buy-in files in [mma.md](mma.md) and [buy-in.md](buy-in.md)).

## On screen

`/reports` lists the five and `/reports/{name}` shows one (`frontend/src/pages/ReportsPage.tsx`), behind
`report:run`; only those who hold it see the link in the menu.
- The period is in the address: days for `caseload` and `compliance` (the last 30 unless chosen), a
  quarter for `fns-366b` and a month for the other two. Only months and quarters that are over are
  offered, the latest first shown. The page shows the latest count of the period and when it was
  counted. "Count this report" (or "Count again, as of now") asks for a new one; while it is counted
  the page says so and looks again every few seconds, and the count before stays shown.
  `as_of` can be chosen only through the API.
- What can't be measured says "Not measured", never zero, with the reason.
- `caseload` and `compliance` are ours, so their words are in English and Spanish (`reports` in the
  locale files). The lines of a federal form and their notes are shown as the API gives them, in
  English and marked so.
- Every report says that it is no filing, that small numbers must not leave the agency, when it was
  counted, and what DEMO MODE left out.

## Which decisions count

`Records` in `app/reports/records.py` is the one place that says so. Every report starts from it.
- **Never a demo.** What DEMO MODE decided was never real ([demo-mode.md](demo-mode.md)). An
  application with only demo decisions counts as not decided. Each report says how many it left out
  (`demo_decisions_left_out`), and carries `demo: true` while the system is in DEMO MODE.
- **Only what was recorded by `as_of`** (now, unless asked). The same period and `as_of` give the
  same figures again, with one exception: a merge of two records changes the person in place, so a
  past count can change with it.
- **People through merges.** Two records of one person are one person.
- **Only the rules that decide an application:** `snap.eligibility`, `magi.application`,
  `abd.ead_application`, `ltss.application` and `msp.application`.
- **Days are days in Rhode Island.**
- **What a decision concluded, and the SNAP values in its input, are read from
  `determination_report`** ([determinations.md](determinations.md#what-reports-read)), never from
  the snapshot or the trace, which take a read from disk each. Only `engagement.py` reads whole
  traces, of the few decisions whose community engagement was shown.

An application counts once as decided:
- For SNAP, that is its first approval or denial. For Medicaid, it is the first one for each person
  applying.
- A decision on a month before the application (retroactive coverage) is part of it. It stands for
  the application only while there is no other.

A **renewal** is due in the month a period of eligibility ends with its term. A period that a later
decision cut short is not due. One that went on because a notice came too late (42 CFR 431.211) was
due at its own term. For SNAP it is the household's certification period, due once.

**Denials** are split in `app/reports/reasons.py`:
- *procedural*: what was needed never came, such as proof, an interview or a renewal form;
- *established*: the person or household doesn't qualify on what is known.

One established reason is enough. Every declared reason code is in one list, and a test fails for a
new one that isn't.

## What can't be measured is blank

A line is null, never zero, and `blank` names an entry of `explanations` that says why. CMS asks for
this in so many words. A line that departs from the form's definition has a `note` the same way.
- **A figure nobody has reviewed is not used** outside DEMO MODE, so the lines that need it are
  blank. The time limits are on record only from their effective dates: an approval filed before
  then leaves the late bands of that line blank.
- **A decision that used federal tax information** is counted, but a report may not read its trace.
  The lines that need the trace (9n to 9p) are then blank.

## FNS-366B, lines 3 to 7

Definitions: the form (10/22) and its instructions (08/25/2022).

| Line | How it is counted here |
|---|---|
| 3 | First decisions on applications that recertify nothing. Late after 30 days (7 CFR 273.2(g)(1)), also for expedited ones: the instructions determine each line independently |
| 4 | First decisions on recertifications. Late after the period's last day for a household that applied by the 15th of that month (273.14(c)(2), (d)(2)); otherwise after 30 days (273.14(e)(1)) |
| (b) | **Only denials for ineligibility**, as the instructions say. Procedural denials are left out, with a note |
| 5 | 3 plus 4; blank when either is |
| 6a | Approvals entitled to expedited service, late after 7 days (273.2(i)(3)(i)). Whether the benefits were received isn't recorded, and the line says so |
| 6b | 0: in Rhode Island an application after the period ended is a new initial one (218-RICR-20-00-1 section 1.7(A)(2)), so it is in 6a |
| 7(a) | Requests for a hearing made in the quarter. All of line 7 is SNAP only, and never about a demo decision |
| 7(b) | Hearings held in the quarter: those decided on the merits (upheld, reversed or modified), on the day last scheduled, or the day decided when none was recorded. An adjustment conference is no hearing |
| 7(c), (d) | Of 7(b), upheld and reversed. The form has no line for *modified*; the note says so |
| 7(e) | Decisions made in the quarter more than 60 days after the request (273.15(c)(1)). A postponement the household asked for extends that by as many days, 30 at most (273.15(c)(4); [delays.md](delays.md)). Withdrawn requests and no-shows are in 7(f) only |
| 7(f) | Withdrawn requests, and those dismissed because the household did not appear (`no_show`), as the instructions say |

## CMS Performance Indicators

Definitions: the Data Dictionary (effective June 2026) and CMS's questions and answers (2025-09-30).

| Indicator | How it is counted here |
|---|---|
| 5 | Applications when received; programs asked for together are one. Those an applicant filed online themself are 5c. How the others arrived isn't recorded (5d to 5g blank), and the marketplace's are elsewhere (5n blank) |
| 7 | Individuals whose period ends in the month, whatever was decided, MSP included |
| 8 | Individuals covered on the last day, each once, non-MAGI first. MSP is a limited benefit, so it is left out. Coverage that goes on while its renewal isn't decided counts (42 CFR 435.930(b)) |
| 9, 10 | Every final determination of the month: at application, at renewal, or other. Ineligible only when no other kind of Medicaid was found or is on record |
| 9n to 9p, 10m to 10o | From January 2027, when community engagement begins. 10m counts `MAGI-CE-NOT-MET`; 10n counts `MAGI-CE-NOT-ANSWERED` when no established reason stands beside it (then it is 10o). Both are blank when a decision to count has `MAGI-CE-NOT-SHOWN`, for a month before July 2027: which of the two it was isn't recorded ([community-engagement.md](community-engagement.md#not-met-or-not-answered)) |
| 11 | Applications and renewals waiting at the end of the month: type `A`, a mix of applications and individuals |
| 12 | Days from receipt to the determination at application. A non-MAGI one after a MAGI one on the same filing is timed from that one. Day 30 is in 12k ("within 30 days"). Hours aren't recorded, so the same day is 12f |

CHIP lines are blank: no decision records whether title XXI funds the coverage. The Medicaid lines
that include such people say so.

## CMS Eligibility Processing Data

Definitions: the Data Report Specifications, version 5 (June 2026). Everything is as of the last day
of the month, whatever happened since.

| Metric | How it is counted here |
|---|---|
| 1 to 3 | Blank: only for applications from before the State's unwinding period |
| 4 | Beneficiaries with a renewal initiated in the month, whenever it is due: its first electronic check or first decision ([renewal.md](renewal.md#when-a-renewal-is-initiated)) |
| 5 | Beneficiaries whose period ends in the month, each once, MSP included, but for renewals nobody had begun by its end: the metric is the sum of 5a to 5d, and leaves them out |
| 5a | Renewed by the end of the month, or found to have another kind of Medicaid. 5a(2) when a renewal form was given before the decision; otherwise 5a(1), ex parte |
| 5b | Decided as not eligible for an *established* reason ([which decisions count](#which-decisions-count)) |
| 5c | Coverage ended for want of what was asked: only once the notice was given and the end takes effect with the period. Until then the renewal is pending (5d), as when a form comes back in time |
| 5d | The rest: begun and not completed |
| 6 | The month (`YYYY-MM`) those due were initiated in. The form takes one: the month most were, the earliest of equals, with every month and its count in the note |
| 7 | Beneficiaries with a renewal begun and due, in this month or any before, and not completed by its end. One whose coverage a decision on another month continues has nothing outstanding |
| 8 | Medicaid hearings not decided 90 days after the request, expedited ones too: the form's own count, not the legal limit |
| 9 to 11 | From January 2027, how people renewed in the adult group met community engagement, as for 9n to 9p above |
| 12, 13 | Of 5b, those with `MAGI-CE-NOT-MET`; of 5c, those with `MAGI-CE-NOT-ANSWERED`. Blank, as 10m and 10n are, when one to count has `MAGI-CE-NOT-SHOWN` |

A check made before it was recorded which renewal it was for (#365) can't tell when, or whether, a
renewal was begun. Where that changes a count, 4 and 6 are blank; 5, 5d and 7 include the renewal
and their note says so.

Someone with two kinds of Medicaid due is one beneficiary: retained if either is renewed, otherwise
pending while either is.

### The update three months later

Section III of the specifications: the month's report again "as of" the last day of the third month
after it (November's is as of February 28), due on the 15th after that. It is refused until that
month is over.
- **Metrics 5 to 5d and 9 to 13** take in what became of the renewals that were pending (5d). Metric 5
  itself doesn't change. What is still pending stays in 5d.
- **The first outcome counts.** "These updates do not include a revised outcome for a renewal that
  reached a final disposition": neither a renewal form sent back after coverage ended nor a change in
  circumstances alters it.
- **The other metrics** stay as of the end of the month.
- **A correction isn't an update.** What was recorded late about the month itself shows in both when
  they are run again. CMS then asks for this in the notes: "The data also reflect corrections not
  previously reported."

## How the time limits were kept

`app/reports/compliance.py`. Each measure is a list of things that had to be done by a day. One
counts **in the period its last day falls in**: in time, excused, late, or not done yet. Something still
open on its last day isn't counted until that day is over.

| Measure | From, and by when | Law | Figure |
|---|---|---|---|
| `snap_application` | Filing to decision, 30 days | 7 CFR 273.2(g)(1), (3) | `snap.application.days` |
| `snap_expedited` | Filing to approval, 7 days | 273.2(i)(3)(i) | `snap.expedited.days` |
| `snap_recertification` | The period's end when filed by the 15th of its last month, otherwise 30 days | 273.14(c)(2), (d)(2), (e)(1) | `snap.certification.deadlines`, `snap.application.days`, `snap.certification.complete_within_days` |
| `snap_interview` | Filing to the interview held, 30 days | 273.2(e)(3) | `snap.application.days` |
| `snap_missed_interview_notice` | Given or not: the rule sets no number of days, so nothing is in time or late | 273.2(e)(3) | None |
| `snap_expiration_notice` | Before the last month of the period begins. Not for periods of one or two months, told with the approval | 273.14(b)(1)(i) | `snap.certification.expiration_notice`, `snap.certification.esap_expiration_notice` |
| `medicaid_application` | Filing to the **notice** of the decision, for each person: 45 days, or 90 on the basis of disability | 42 CFR 435.912(c)(1), (3) | `medicaid.application_days` |
| `medicaid_complete_application` | The day the application was **complete** to the notice, for each person: 30 days; 90 for EAD on the basis of disability and for LTSS. Not MSP, which the State's table doesn't name | 210-RICR-30-00-3 §§3.1.5(A)(2)(b), 3.1.8(B); 210-RICR-40-00-2 §2.6(A)(5), (9) | `medicaid.state_application_days` |
| `medicaid_renewal_form` | 60 days (MAGI) or 30 days before the renewal, when a form was needed | 210-RICR-30-00-3 §3.2; 210-RICR-40-00-2 §2.9 | `magi.renewal.notice_days`, `abd.`, `ltss.` and `msp.renewal_notice_days` |
| `snap_adverse_action`, `medicaid_adverse_action` | 10 or 15 days before a reduction or an end, for the last copy due | 7 CFR 273.13(a)(1); 42 CFR 431.211 | `snap.adverse_action.days`, `medicaid.adverse_action_days` |
| `snap_hearing`, `medicaid_hearing` | Request (or, for a withdrawn SNAP hearing asked back, that day) to decision: 60 days; 90 days, or 7 working days when expedited | 7 CFR 273.15(c)(1); 42 CFR 431.244(f)(1)(ii), (f)(3)(i) | `snap.hearing.days`, `snap.hearing.postponement_days`, `medicaid.hearing_decision_days` |

How it reads what is on record:
- **A delay the law excuses is counted apart** (#367), so nothing disappears: due is in time, excused,
  late and not done together. `excused` is what passed its last day, done or not, and is still within
  what the law allows for the delay ([delays.md](delays.md)). It stays in the period of its original last
  day. Late days count from the extended one, and the rate is of those due but the excused.
- **A SNAP household's own delay** is what the decision found, or, while there is none, the latest
  determination. An application that nobody looked at again since day 30 counts as not done, although
  the delay may be the household's.
- **The basis of disability** is anyone under 65 on the day they apply for EAD or LTSS: they can be
  in those groups for nothing else. Without a birth date the limit isn't known, and the measure is
  blank.
- **Rhode Island's own limits for Medicaid** run from a *complete* application (#366,
  [complete-applications.md](complete-applications.md)). One that still waits for something it was
  asked for is in `not_complete`, in the period it would be due in otherwise: never due, never in time.
  `asked_late` counts those, due or not complete, first asked for something when the time was already
  up. Both are null for every other measure.
- **Adverse action notices** should always be in time: the services refuse one given too late. This
  measure checks that from the records.
- **A decision that used federal tax information** never gets a notice (#88), so it stays not done
  under `medicaid_application`.
- **A SNAP recertification** is known as one from its first decision on. Until then it counts as an
  initial application.
- **When a limit isn't on record or nobody reviewed it**, the measure is blank for every period in
  which something could have been due.

## Who may read them

`report:run`, which only supervisors hold, statewide, to ask for a report and to read it. A read:
- acts for the purpose `reporting`, whatever purpose the request came with, so it never has access to
  federal tax information (42 CFR 431.302; 7 CFR 272.1(c)(1));
- is one audit event that names the report, with nobody in it: totals disclose no one. Asking is
  one more (`report_request`), and the worker's count another (`report_count`);
- never returns a person's id, or a row about a person.

**Small numbers are shown.** A supervisor may open every one of these records, so hiding a count
from them protects nobody. Don't publish these figures as they are: give out a
[copy for others](#copies-for-others).

Refused with `422`, when asked for and when read: a form for a period that isn't over (`period_not_over`), an `as_of` without an
offset (`as_of_needs_offset`) or in the future (`as_of_in_future`), and a caseload or compliance
period over 92 days (`period_too_long`) or that ends before it starts (`since_after_until`).

## Reports run to be submitted

`app/services/report_runs.py`, table `report_run`: insert-only, totals only, about nobody. What is on
record changes and so does the code that counts it, so a report is kept as it was: every total, every
blank with its reason, the period, `as_of`, the version of the definitions, the release, when the
policy figures were read, and who ran it. It is no source for any other figure.
- **Which:** `fns_366b`, `performance_indicators`, `eligibility_processing` and
  `eligibility_processing_update` (`app/reports/forms.py`). Caseload and compliance are our own
  measures, submitted to nobody.
- **Counted by the worker**, like any report: `POST /v1/reports/runs` checks what it can at once
  (`404` `run_not_found`, `422` `updates_another_report`) and answers `202` with the request; the
  request's `run` names the run once it is kept.
- **`updates`** names the earlier run that this one takes the place of: one of the same report and
  period (`updates_another_report` otherwise), or, for the three-month update, the month's own.
- **In DEMO MODE** a run is labeled for good, and its worksheet begins by saying it is not to be
  submitted. A real run never takes the place of a demo.
- **Nothing says that it was submitted.** That happens in CMS's and FNS's portals.

### The worksheet

CSV with the form's own line numbers, titles, values and notes. The portals are typed into, and no
file format to upload was found ([research 07](../research/07-reporting-requirements.md) §8). A line
that can't be measured is empty, with its reason. It stays in the form's English.

### Copies for others

`copy=agency` shows everything, because the agency requires the true number. `copy=others`, which is
what is given unless asked, hides:
- **counts of 1 to 10** (`reporting.small_count`; the
  [CMS cell size suppression policy](https://resdac.org/articles/cms-cell-size-suppression-policy)).
  Zero is shown;
- **whatever they could be worked out from** (`app/reports/small_counts.py`). Each form lists how its
  lines add up (`Sum`), with the people no line counts as a *rest*, protected as a line is. Lines are
  hidden, the smallest first, until no sum, and no combination of them, settles a small count;
- **a median of 10 or fewer**, and the counts in a note.

Every hidden line says `not shown`. Saying which are small would help to work them out.

Without a reviewed figure there is no copy for others outside DEMO MODE (`409
small_count_not_reviewed`). When a form's sum doesn't hold, there is none either: what could be worked
out isn't known.

**What it doesn't protect against:** two copies side by side. A copy is protected by itself. The
difference between a report and its update, or between two reports that count the same people, can be
a small count. The copy says so; whoever gives them out has to see to it.

## Adding a line or a report

- Start from `Records`; never query determinations in a report. A conclusion it reads goes in
  `REPORTED`, with a migration that copies it for the decisions already made.
- Give it its own definitions, with the citation and a `version`. A changed definition is a new
  version.
- Legal limits come from `api/params/`, through `app/reports/limits.py`. A form's own bands belong to its module.
- Add it to `test_no_report_counts_a_demo_decision`, and to `REPORTS` in
  `app/services/report_requests.py`, with a `GET` and a `POST` in `app/routes/reports.py`.
- For a federal form, add the sums its lines make to `app/reports/forms.py`, or a copy for others gives
  small counts away.
- A measure or explanation of `compliance` needs its words under `reports.compliance` in both locale
  files. Until it has them the page shows the API's English.
