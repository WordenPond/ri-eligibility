# Task queues

Part of #48. One page, `/tasks` ("Work waiting"), shows what is waiting on a worker in eight
queues, the longest waiting first. Code: `app/services/task_queues.py`, `app/routes/tasks.py`,
`frontend/src/pages/TasksPage.tsx`.

Nothing is stored for the queues. There is no task table and no "waiting" flag. Each queue is
worked out from the applications, determinations, notices given and evidence on record, every time
it is read, so it can't disagree with them. A stored index that will let a page read only its own
rows is being built beside it ([work-queue.md](work-queue.md), ADR 0013). Nothing is assigned to anyone yet.

## The API

`GET /v1/tasks` needs `determination:read`, as the decisions it lists do. Each task names the
application, the `kind` of page that shows it (`snap`, `msp`, `ead`, `ltss`, `magi`), and the person it is
about, with their legal name today. That person's case view is [case-view.md](case-view.md).

### Applications to decide (`to_decide`)

These are applications that are not approved or denied yet, oldest first.
- **SNAP:** the queue uses the clock of [snap-clock.md](snap-clock.md): whether the application
  waits on the household or on the agency, the day to decide by, the day it could be denied from,
  and how many things the household was asked for in writing and still owes. When the days are not
  on record (for example, unreviewed figures outside DEMO MODE), they are null and the application
  is still listed.
- **MSP, EAD, LTSS and MAGI:** an application is listed while some person applying has a latest decision
  that neither passed nor failed, as in their lists. These programs have no clock here, so the days
  are null.

### Notices to give (`notices`)

For each application, person, rule and month, the latest decision is taken. It is listed when it
has a notice ([snap-notice.md](snap-notice.md), [medicaid-notice.md](medicaid-notice.md)) and none
is recorded as given in `notice_delivery`. A decision has a notice when:
- it is an approval or a denial;
- or it is SNAP's notice of what is missing, for an application not decided yet;
- or it is a Medicaid decision still waiting that asks for something: a renewal form (42 CFR
  435.916(a)(3)) or the notice of noncompliance with community engagement (435.558(a)(1)). The
  person's days to answer start with that notice. Once one was given, deciding again while they
  have time leaves nothing new to give.

A decision that used federal tax information never has a notice, so it is never listed. A reduction
or an end of benefits takes effect only once its notice is recorded as given
([snap-changes.md](snap-changes.md)), so this queue is also the list of such changes that haven't
taken effect yet.

### Changes to decide (`changes`)

An application whose latest decision approved it is listed when something about its people (those
listed on it, and those who joined later) was recorded, corrected or ended after that decision read
the evidence (`evidence_as_of`). This includes:
- any kind of evidence kept about a person;
- their relationships;
- the value of a resource they own.

It doesn't include a query of the National Accuracy Clearinghouse, which says nothing about their
circumstances. `changes` counts records, not versions. Federal tax information is never read.

This is the reminder that [snap-changes.md](snap-changes.md) said was missing. The decision itself
is still the worker's, made on the application's pages.

### Renewals due (`renewals`)

Open cases ([case.md](case.md), ADR 0008) whose `renewal_due_date` falls within their own
program's renewal-notice lead time, the soonest due first, read from `CaseService.due_for_renewal`,
without those that have nothing to renew any more ([case.md](case.md#what-is-still-to-be-renewed)):
- **MSP** and **MAGI**: `msp.renewal_notice_days` and `magi.renewal.notice_days`.
- **EAD and LTSS** share one case (`Program.NON_MAGI_MEDICAID`): the cutoff is queried once with
  EAD's figure (`abd.renewal_notice_days`, the same 30 days as LTSS's own `ltss.renewal_notice_days`
  — both cite the IHCC cycle, 210-RICR-40-00-2 sections 2.8.2.3, 2.9); which citation actually
  applies to a given case is resolved per case from its live segment's `eligibility_group`.
- **SNAP** is listed once the window of its notice of expiration opens, from the first day of the
  next-to-last month of the period (`snap.certification.expiration_notice`, 7 CFR 273.14(b)(1)(i)),
  with `renewal_due_date` the period's last day and `expiration_notice_given_on` the last day that
  notice was given. Its row links to the notice, not the decide page: the household applies again
  itself ([snap-recertification.md](snap-recertification.md)).
- **`application_id`** is the one to redecide, ex parte, from `CaseService.latest_application`:
  the case's most recently linked filing, not necessarily its first
  (`opened_from_application_id`) — a case can be renewed more than once. Deciding it is not
  case-specific: the worker's existing decide page already reads whatever evidence is on record
  now for whatever month it is asked about ([msp-application.md](msp-application.md) and the
  other application docs), so the renewal needs no rule or endpoint of its own — only a link, with
  the renewal's month pre-selected by `?month=` when the application's own month picker offers it
  (from a year before its filing date, or for MAGI from that date, to a year past the later of
  that date and today).

A lead-time figure not on record, or not reviewed outside [DEMO MODE](demo-mode.md), says nothing
of that program's renewals rather than failing the whole read.

### Months to restore (`restorations`)

A SNAP application filed after the household's certification period ended, delayed by the
agency's fault, can owe the month before its month of application: the month the new period
should have begun (`restored_from`, 7 CFR 273.14(e)(3); [snap-recertification.md](snap-recertification.md#filed-after-the-period-delayed-by-the-agency)).
Its approval tells the household so. The month is listed, with the earliest approval that owes
it, until a restoration check is recorded for that application and month, whatever the check
found ([snap-restoration.md](snap-restoration.md)). A worker with `determination:create` runs the
check from the row ("Restore February 2027"), and the page says what was restored, or why
nothing was.

### Reminder letters to send (`reminders`)

Open SNAP cases certified as migrant or seasonal farmworkers, during the month their
mid-certification reminder letter is sent (the 12th of the period; RICR 1.13.1(A)(1)(e)), until a
letter is recorded as given in that month, the soonest due first, with the day it is sent on or
about. The row links to the letter ([snap-recertification.md](snap-recertification.md#the-migrant-reminder-letter)).

### Hearings (`hearings`)

Fair hearings ([appeals.md](appeals.md), #47) that are not over yet, with what each waits for
(`step`):
- `redecide`: the hearing officer reversed or modified the decision, and the month they named has
  not been approved or denied again since, for the person who asked (for SNAP, the household). The
  row links to the application, with that month. These come first. No last day is shown for them:
  the time limits for carrying out a hearing decision are not on record here.
- `notice`: it is over, and all that is left is to give the household, or a representative who gets
  a copy, the notice of how it ended. These come next.
- `schedule`: no day is set for the hearing itself. An adjustment conference is not it.
- `decide`: a day is set, and the hearing officer has not decided.

The other two are sorted by the day to decide them by, with the delays the law excuses. A row says too when the
notice of the day set, or of the decision, is still to give (`notice_due`), and by when if it has a last day
(`notice_by`). A hearing
officer reads this list too; the link to a hearing shows only for those who may open it.

### Unfinished applications (`unfinished`)

Applications saved to finish later and not filed or thrown away yet (#42,
[application-drafts.md](application-drafts.md)): the form, the application date typed (the
household's days run from it), and when it was last saved, the oldest application date first, then
those without one. No name is shown here, and nothing is decrypted: the list of unfinished
applications (`/apply/unfinished`, `person:write`) shows the names to those who may finish one,
and the page links there.

## Audit

Every read records one disclosure per table:
- applications, determinations and names, by the columns shown;
- each changed record by `recorded_period` only, since the queue shows when it changed and nothing
  of what it says.
- hearings by the columns shown, never the reason given;
- each unfinished application by `form`, `application_date` and `saved_at`.

No value is in any event.

## Limits

Every queue is worked out over every application or case on each read: fine for this project's
volumes, not for a State's. Paging, filters by program or office, and assignment to workers wait
for real volumes and for hosting (#10). NAC matches to resolve stay on the NAC page, because they
need `evidence:record`. Ex parte redetermination (deciding from evidence already on record, no
new filing) links straight to the existing decide page; when that fails, its
notice is the renewal form ([renewal.md](renewal.md)).
