# When a Medicaid application is complete

Issue #366. Code: `api/app/services/information_requests.py`, `api/app/routes/information_requests.py`,
`api/app/schemas/information_request.py`, the fact type `information_request`, and
`frontend/src/case/RequestsPanel.tsx`. Counted in `api/app/reports/limits.py` (`completed`) and
`compliance.py` (`medicaid_complete_application`; [reports.md](reports.md#how-the-time-limits-were-kept)).

Federal law gives 45 or 90 days from the **filing** (42 CFR 435.912(c)). Rhode Island sets its own
limits, and counts them from the day the application is **complete**. Completeness **changes no
decision**: it only says from when the State's time runs. The filing date, from which coverage is
counted, never moves (210-RICR-40-00-2 §2.6(A)(4)).

## The day

| Application | Complete | Law |
|---|---|---|
| MAGI | When filed: "all questions on the application must be completed", and "the application filing date is not established until the completed form is submitted". Proof still owed doesn't matter (decision of 2026-12-24): performing the verifications is a step of its own (§3.1.8(A)) | 210-RICR-30-00-3 §3.1.5(A)(4) |
| EAD, LTSS | When "all information requested, including any ancillary required forms and authorizations, are date-marked as received": the day the last thing asked for came, or the filing when nothing was asked for | 210-RICR-40-00-2 §2.6(A)(5) |
| MSP | Not measured: the State's table names no Medicare Savings Program, and none is guessed at. The federal limit still is | §2.6(A)(9) |

**Asking again moves the day**, however late (decision of 2026-12-24). The rule doesn't say what happens
when the agency asks late, so two things keep that from hiding a delay:
- `asked_late` counts the applications for which something was first asked for when the State's time
  was already up;
- the federal measure, from the filing, stands beside it and never moves.

A request made in time, even on the last day, is not in `asked_late`: the law names no day by which to ask.

What was asked for, or came, after the person was given the notice had no part in the decision. So an
application denied while something was still to come was never complete.

An answer the form lets a person leave open, such as community engagement, doesn't move a MAGI
application's day. When the agency has to ask with a notice of noncompliance, the days to answer it are
excused instead (42 CFR 435.912(e)(3)).

## The State's limits

`medicaid.state_application_days`, to the day the notice is given (§2.6(A)(9): "ends on the date a
notice is sent"; for MAGI, the notice never goes "beyond the thirty (30) day application period",
210-RICR-30-00-3 §3.1.8(B)):

| Who | Days |
|---|---|
| MAGI groups | 30 |
| EAD, 65 or over on the day they apply | 30 |
| EAD, with a disability (anyone under 65) | 90 |
| LTSS, at any age | 90 |

The table's other rows, the Sherlock Plan and the medically needy, have no application of their own here.

Delays the law excuses ([delays.md](delays.md)) extend these limits as they do the federal ones: 42 CFR
435.912(e) excuses the agency from "the standards", which are those the State sets under (b). Only the
days after the application was complete count, since waiting for what was asked for put the time off
already.

## Recording it

The day is worked out, never recorded. What a worker records is each thing asked for and the day it came:

| Route | Permission | What |
|---|---|---|
| `GET /v1/medicaid/applications/{id}/requests` | `determination:read` | What is on record. 404 for any application but EAD and LTSS |
| `POST …/requests` | `evidence:record` | `item`, `asked_on`, `received_on` (left out until it comes), `person_id` (left out for everyone applying) |
| `POST …/requests/{request_id}/received` | `evidence:record` | The day it came |
| `POST …/requests/{request_id}/retraction` | `evidence:record` | It was recorded in error |

`item` is a closed list of the materials §2.6(A)(3) names (`identity_or_status`, `income`, `resources`,
`coverage`, `health`) and the forms and authorizations of (A)(5) (`form`). There is no free text.

Refused with `422`: `not_about_person`, `before_start` (before the filing), `received_before_asked`,
`future_date`; with `409`: `already_received`.

**The fact** `information_request` is about the person it concerns, or about the applicant with
`everyone`; append-only and audited like any evidence. It proves nothing: what a document shows is
recorded as proof ([msp-application.md](msp-application.md#proof-of-income-and-resources)). So it is neither
a change to decide again (`task_queues.NOT_A_CHANGE`) nor something a person sent
(`RenewalReader.recorded_between`).

## What it can't tell

- **A request nobody recorded.** The application then counts as complete from the filing, or from the
  last thing recorded: the strictest reading, which can make a decision look late and never makes a late
  one look in time.
- **Something that came and nobody recorded.** The application stays in `not_complete`, and the page
  shows it as not received.

## On screen

"Information asked for" is on the page of an EAD or LTSS application, for those with
`evidence:record`. The words are under `requests` in both locale files.
