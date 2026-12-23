# SNAP recertification

Issue #45. Code: `api/app/services/snap_determinations.py` (which month a recertification
decides), `api/app/rules/programs/snap/certification.py` (`renews_until`),
`api/app/notices/snap.py` (`starts_on`, the approval), `api/app/notices/snap_expiration.py` and
`api/app/services/notices.py` (the notice of expiration), and `api/app/services/task_queues.py`
(the renewals queue). Medicaid's renewal is in [renewal.md](renewal.md).

Sources: 7 CFR 273.14, read from eCFR as of 2026-12-01; 218-RICR-20-00-1 §1.7 (version effective
10/25/2026). Research: [03-snap.md §4.4](../research/03-snap.md).

## A recertification is a filing made before the period ends

A household that applies again **before its certification period ends** is recertified
(273.14(b)(2); RICR 1.7(A)). The filing is linked to the case it continues
([case.md](case.md)); `SnapDeterminationService.recertifies` finds the period, under the
applicant's merged records. Filed after the period, it is a new initial application, with no
grace period (RICR 1.7(A)(2)); nothing links it.

A recertification is decided:

- **for the month after the period**, on the circumstances expected then (RICR 1.7(B)). That is
  the default month of `POST /v1/snap/applications/{id}/determine`; a month before it is refused
  (`before_new_period`, 409): it belongs to the period being renewed.
- **in full**: that month is not an initial month (RICR 1.7(A)(1)(b)(2)), so nothing is prorated,
  there is no `initial_month_allotment`, and the approval says the benefits go on without a break
  (`decision.recertified`); unless the household did what it was asked only after the period
  ended ([below](#required-action-after-the-period)).
- **with the new period starting then**: `snap.certification` takes `renews_until`, the last day
  of the period renewed, and starts the day after it. Eligibility is granted from that day
  (`starts_on`), so the period renewed stays as it was.
- **without expedited service** (273.14(f); 273.2(i)(4)(iv)).
- **without the day-30 rule of a first application** (`late_on_day_30`): that rule is about the
  month of application, which a recertification never pays.

The input is `SnapEligibilityFacts.recertifies`. Decisions made before #45 don't have it, decide
as before and replay the same.

## Required action after the period

A household that applied in time but had not done what it was asked by the end of the period
loses its right to benefits without a break (273.14(e)(2); RICR 1.7(A)(1), (D)(3)). Done before
the period ends, the first month is paid in full (RICR 1.7(D)(3)(b)); done in the 30 days after,
benefits are paid from the day it was done (RICR 1.7(D)(3)(c)). A delay that was the agency's
leaves the first month whole (273.14(e)(1)).

Whose delay it was is decided as for day 30 of a first application
([snap-clock.md](snap-clock.md)), with the period's last day in place of day 30
(`late_after_period` in `app/services/snap_delay.py`): what the household was asked for in
writing, with its days to answer over by then, or an interview it missed after being told that
rescheduling was its to do, and not done by then. Anything unclear is the agency's delay. When
deciding the new period's first month, `snap.allotment` is given that list; the day of the
required action is the latest day any of it came, and the month is paid from that day
(`initial_month_allotment`, which 273.14(e)(2) calls the initial month of the new period). The
period itself still starts the day after the old one ended.

The approval says so (`decision.recertified_late`, `benefits.partial_from`,
`benefits.after_period`, or `benefits.after_period_none` when it was done only in the next month;
samples `approval-recertification-late`, `approval-recertification-late-next-month`).

## The notice of expiration

`GET /v1/snap/applications/{id}/expiration-notice?language=en|es` (`determination:read`) writes
the notice that the household's certification period ends, from the decision that stands today,
dated today. The page is `/snap/applications/:applicationId/expiration-notice`, linked from the
renewals queue. It says everything 273.14(b)(1)(ii) asks:

| | What | Passage |
|---|---|---|
| (A) | when the period ends | `expiration.ends` |
| (B) | the day to apply by for benefits without a break: the 15th of the last month (`snap.certification.deadlines`, RICR 1.7(A)(3)(c), 273.14(c)(2)) | `expiration.apply_by` |
| (C) | what follows from applying late: later benefits, or after the period a new application prorated from its day | `expiration.late` |
| (D) | the right to a form, accepted with a name, an address and a signature | `expiration.form` |
| (E), (F) | other ways to apply, and the office's address (`NOTICE_OFFICE_ADDRESS`) | `expiration.where` |
| (G) | a fair hearing | `expiration.hearing` |
| (H) | SSI households may apply at Social Security | `expiration.ssi` |
| (I), (J) | a missed interview, and that the household reschedules it and gives the proof | `expiration.interview` |

`POST …/expiration-notice/given` (`notice:record`) records it as given, in `notice_delivery` with
kind `expiration`, against the decision that sets the period. It may be given only from the first
day of the next-to-last month of the period until its last month begins (273.14(b)(1)(i);
`snap.certification.expiration_notice`); otherwise 422. It is never that decision's own notice:
`NoticeService.deliveries`, the notices-to-give queue and the changes that wait for a notice leave
it out. `GET …/expiration-notice/given` lists them.

### ESAP's combined notice and renewal form

A household certified for the Elderly Simplified Application Project (`certification_type`
`esap`) gets the combined notice of expiration and renewal form instead (218-RICR-20-00-1
sections 1.7(C)(4), 1.24.9(A); sample `expiration-esap`), with the same kind, endpoints and
recording. Its title asks for the form back (`title.expiration_esap`), and:

| What | Passage |
|---|---|
| when the period ends, and that the benefits stop unless the form comes back and is approved (1.24.9(A)) | `expiration.esap_ends` |
| the form is enclosed, and the day to send it back by for benefits without a break | `expiration.esap_form` |
| what follows from applying late, as for everyone | `expiration.late` |
| other ways to apply, the office's address, SSI households | `expiration.where`, `expiration.ssi` |
| no interview unless one of 1.24.4(A)'s reasons applies: asked for, unclear or contradictory answers, a denial in view (never without first trying to schedule one), or RI Works | `expiration.esap_interview` |
| proof only of what electronic records can't check, or what is unclear (1.24.5(A)) | `expiration.esap_proof` |
| keep reporting changes within `snap.reporting.days` (1.24.7) | `expiration.esap_changes` |
| a fair hearing | `expiration.hearing` |

RICR mails it sixty days before the period ends (1.24.6(B), 1.24.9(A),
`snap.certification.esap_expiration_notice`), and 273.14(b)(1)(i) allows the next-to-last month.
Its window is where both allow it, from the later of the two first days (`window(..., esap=True)`),
so a notice never counts as given in time when either rule would call it early. That matters for
[restored benefits](#filed-after-the-period-delayed-by-the-agency): only a notice given in its
window makes a late filing the household's own. The renewals queue still shows the case from the
first day of the next-to-last month, at most a day before the window opens.

A household certified for one or two months (an approval before proof) gets no separate notice
(409 `given_with_approval`): it is told with its approval (273.14(b)(1)(i)), whose
`apply_again` section says when the period ends.

## The migrant reminder letter

A household certified as migrant or seasonal farmworkers (`certification_type` `migrant`, 24
months, change reporting) gets a mid-certification reminder letter on or about the 15th day of the
12th month of its period, reminding it to report changes within ten days (218-RICR-20-00-1
sections 1.7(C)(3), 1.13.1(A)(1)(e); `snap.certification.migrant_reminder`).
`GET /v1/snap/applications/{id}/migrant-reminder?language=en|es` writes it from the decision that
stands today (kind `migrant_reminder`; sample `migrant-reminder`): the period's end
(`migrant_reminder.midway`), then the decision notice's own list of changes to report. 409
`not_migrant` for any other household, `not_certified` when no period stands.
`POST …/migrant-reminder/given` (`notice:record`) records it as given, any day of that 12th
month (422 otherwise); like the notice of expiration it is never the decision's own notice. The
page is `/snap/applications/:applicationId/migrant-reminder`. `GET /v1/tasks` lists the household
under `reminders` during that month until a letter is recorded as given in it.

RICR says "households with members who are" farmworkers in 1.7(C)(3) and "households comprised
entirely of" them in 1.13.1(A)(1)(e). The letter goes to every household certified as
farmworkers, the wider reading: a reminder costs the household nothing.

## Employment and training services

An approval that recertifies a household tells its members who are subject to the work
requirements of employment and training services, with a list of them (7 CFR 273.14(b)(5)(i)),
when the household has such a member, an adult (`snap.certification.periods` `adult_from`), no
elderly or disabled member (`elderly_or_disabled_household`) and no earned income, as it last
reported (273.14(b)(5)(ii)). The section is headed "Help finding work". It names who it is for
and lists Rhode Island's activities: case management, supervised job search, vocational skills
training, work experience, job retention, and remedial and basic education (RICR 1.11.3(A)),
in which taking part is voluntary (RICR 1.11(A)(1)). An approval that changes an earlier one is
no recertification and has no such section.

Who is subject is read from the decision's trace, from each member's time limit step:
`subject_to_work` in `app/notices/snap.py`. The decision does not keep the result of
`snap.work_registration`, which runs only inside the time limit, and adding it to the trace
would change every determination already made (replay compares traces). A member is subject
unless their age exempts them (under 16 or 60 and older, `snap.work.registration`, or 16 or 17
and not the applicant, who is the head of household), they are unfit, or an exemption under 7
U.S.C. 2015(d)(2) passed. The trace does not show whether someone applies for SSI and SNAP
together, so such a person counts as subject.

## The renewals queue

`GET /v1/tasks` lists SNAP cases once the window of their notice of expiration has opened, the
overdue ones included, with the last day it was given (`expiration_notice_given_on`).
`renewal_due_date` is the period's last day. A case leaves the list when a recertification is
approved, which moves its renewal date.

## Interpretations to confirm

| Question | What is built | Sources |
|---|---|---|
| A filing long before the period ends: a recertification? | Yes, any filing before the end, decided for the month after it | 273.14(b)(2): "prior to the end of their current certification period" |
| When is the notice of expiration given? | From the first day of the next-to-last month until the last month begins | 273.14(b)(1)(i); RICR 1.7(C)(1) says only "prior to the start of the last month" |
| Where to apply | One address, from the deployment | 273.14(b)(1)(ii)(F) |
| Which farmworker households get the reminder letter? | Every household certified as farmworkers | RICR 1.7(C)(3) "with members who are"; 1.13.1(A)(1)(e) "comprised entirely of" |
| Who gets the employment and training section? | Everyone subject as the trace shows it, so a joint SSI applicant counts as subject | 273.14(b)(5); 273.7(b)(1)(v). Telling one household too many costs nobody; telling one too few breaks 273.14(b)(5)(i) |
| When is ESAP's combined notice given? | No earlier than sixty days before the end, and within the federal window | RICR 1.7(C)(4) "within sixty (60) days prior", 1.24.9(A); 273.14(b)(1)(i). Whether the demonstration waives the federal window is not on record |

## A missed interview at recertification

It follows the same path as at application ([snap-clock.md](snap-clock.md#a-missed-interview),
#317): the notice of missed interview, then a denial once day 60 after the filing is over
(273.14(b)(3)(iii), (e)(2)). The month after the period is never at stake there, so the notice
doesn't speak of it.

## Filed after the period, delayed by the agency

A filing after the period ended is a new application, prorated from its day (RICR 1.7(A)(2)).
When the agency's fault delayed it, the household is owed benefits back to the day its new period
should have begun (7 CFR 273.14(e)(3); RICR 1.7(D)(3)(d)).
`SnapDeterminationService.restored_from` finds that case: the household was in a period of
another of its applications `snap.certification.late_filing_days` (30) before it filed, that
period ended before the filing, it was certified for more than two months (otherwise its approval
was the notice), and no notice of expiration was recorded as given in its window. The month of
application is then paid from that day (`restored_from`, `snap.allotment`), which is all of it,
and the approval says why (`benefits.restored`, sample `approval-filed-late-untold`). A notice
given in its window makes the late filing the household's own, prorated as usual.

Only a missing notice of expiration is read as the agency's fault here.

The day the new period should have begun can be in the month before the month of application:
within the 30 days, only for a filing on March 1 or 2 after a period ending January 31. March is
then paid in full by the decision, and February is owed as restored benefits, as 273.14(e)(3)
says. The approval tells the household so (`benefits.restored_earlier`, sample
`approval-filed-late-untold-earlier`), and February waits on the task list under "Months to
restore" ([task-queues.md](task-queues.md)) until a worker restores it there, with
`POST /v1/snap/applications/{id}/restoration`, which finds it the agency's error
([snap-restoration.md](snap-restoration.md)). The certification period starts with the month of
application, as for any new application (RICR 1.7(A)(2)).

## Decided (2026-12-21)

The user decided these readings of a required action taken after the period (#45), each the one
that favors the household:

| Question | Decision | Sources |
|---|---|---|
| The first month after a late required action: an initial month? | No (RICR 1.7(A)(1)(b)(2)): the minimum benefit applies and an amount under $10 is still paid | 273.14(e)(2) says only "retroactive to the date"; (e)(3), for a filing after the period, prorates "in accordance with § 273.10(a)" |
| Done in the month after the first one (possible only when the first is February) | Nothing for the first month; the next is paid in full, without prorating its first day or two | 273.14(e)(2) |
| Done more than 30 days after the period ended | Still decided as a recertification, paid from that day | 273.14(e)(2) gives the household 30 days "to have its application be treated as an application for recertification"; it doesn't say what happens after |
