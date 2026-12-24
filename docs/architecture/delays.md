# Delays the law excuses

Issue #367. Code: `api/app/services/delays.py`, `api/app/routes/delays.py`, `api/app/schemas/delay.py`,
the fact type `deadline_delay`, and `frontend/src/case/DelaysPanel.tsx`. Counted in
`api/app/reports/limits.py` and `compliance.py` ([reports.md](reports.md#how-the-time-limits-were-kept)).

The law sets days for deciding an application or a fair hearing, and excuses some delays. Medicaid
also asks for the reason in the record of the case (42 CFR 435.912(f), 431.244(f)(4)(ii)). A delay
**changes no decision** and nothing anyone is entitled to. It only tells an excused delay from a late
one in the reports.

## The reasons

A closed list for each kind of deadline (`EXCUSES`). One the law doesn't name can't be recorded, and
there is no free text, which could hold personal information.

| Deadline | Reason | Law | How it is known |
|---|---|---|---|
| Medicaid application | `applicant_action`: the applicant delays or fails to take a required action | 42 CFR 435.912(e)(1) | Recorded by a worker |
| | `physician_action`: an examining physician does | (e)(1) | Recorded by a worker |
| | `emergency`: an administrative or other emergency beyond the agency's control | (e)(2) | Recorded by a worker |
| | The 30 days to answer a notice of noncompliance with community engagement | (e)(3) | Worked out from the notice given |
| Medicaid hearing | `delay_requested`: the appellant asks for a delay | 431.244(f)(4)(i)(A) | Recorded by a worker |
| | `appellant_action`: the appellant fails to take a required action | (f)(4)(i)(A) | Recorded by a worker |
| | `emergency` | (f)(4)(i)(B) | Recorded by a worker |
| SNAP hearing | `postponement`: the household asks to postpone it, once and for 30 days at most | 7 CFR 273.15(c)(4); 210-RICR-10-05-2 §2.3.1(E)(1)(b) | Recorded by a worker |
| SNAP application or recertification | The household's own delay | 273.2(h); 273.14(e)(2) | Worked out by [the clock](snap-clock.md#the-month-of-application-after-the-households-delay) at each decision, never recorded by hand |

## How long a delay excuses

- **Recorded delays, day for day.** The limit is extended by the days the delay lasted, each day once.
  For a SNAP hearing the rule says so: postponed 10 days, decided within 70 (273.15(c)(4)). For
  Medicaid the rule gives an exception "when the agency cannot reach a decision because" of the delay,
  and names no number of days. It is read as no longer than the delay itself, so that a week's delay
  can't excuse months (decision of 2026-12-24).
- **One that goes on** has no last day yet, and excuses until it is ended or the decision is made.
- **One that begins after the time was up** excuses nothing: the agency was late already.
- **The notice of noncompliance** excuses from the day it was given to the last day to answer it: 30
  days from receiving it, five days after it was given (`magi.community_engagement.noncompliance_days`,
  `notice_receipt_days`).
- **A SNAP household's own delay** gives until day 60, or 30 days after the period it recertifies
  (`snap.application.days`, `snap.certification.complete_within_days`). What still had not come by then is
  its delay after that too (273.2(h)(4)(iii)), so there is no last day.
- **Rhode Island's own limits** for a Medicaid application are extended the same way, but only by days after
  the application was complete ([complete-applications.md](complete-applications.md#the-states-limits)).
- **Expedited hearings.** The 7 working days are extended by calendar days, like the 90.

## Recording one

| Route | Permission | What |
|---|---|---|
| `GET /v1/medicaid/applications/{id}/delays` | `determination:read` | The reasons allowed, and the delays on record. 404 for a SNAP application |
| `POST …/delays` | `evidence:record` | `reason`, `began_on`, `ended_on` (left out while it goes on), `person_id` (left out for everyone applying) |
| `POST …/delays/{delay_id}/end` | `evidence:record` | The day an open delay ended |
| `POST …/delays/{delay_id}/retraction` | `evidence:record` | It was recorded in error |
| The same under `/v1/hearings/{id}/delays` | `hearing:record` to write | By the staff who record and schedule hearings; the hearing officer only reads (decision of 2026-12-24) |

Refused with `422`: `reason_not_allowed`, `not_about_person`, `before_start` (before the filing or the
request), `ends_before_it_begins`, `future_date` (except a hearing put off to another day),
`new_day_needed` and `not_scheduled` (a SNAP postponement runs from a day the hearing was set for, when
any is on record, to the new one). With `409`: `already_postponed`, `already_ended`.

Recording a postponement does not reschedule the hearing: that is `POST /v1/hearings/{id}/schedule`.

A delay can be recorded after the decision, and the report for that period then counts it. The same
report with an earlier `as_of` doesn't.

**The fact** `deadline_delay` is about the person it concerns, or about the applicant with `everyone`.
It is append-only and audited like any evidence. It says nothing about anyone's circumstances, so it is
neither a change to decide again (`task_queues.NOT_A_CHANGE`) nor something a person sent
(`RenewalReader.recorded_between`).

## On screen

"Delays the law excuses" is on the page of an MSP, EAD or LTSS application, for those with
`evidence:record`, and on the hearing's page. `/hearings/{id}` now opens for the staff who record hearings
too, without the replay or the decision, which stay the officer's. The decision page links to each
hearing asked for on it. MAGI applications have no worker's pages yet (#48), so there a delay is recorded
through the API. The words are under `delays` in both locale files.
