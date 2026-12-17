# Task queues

Part of #48. One page, `/tasks` ("Work waiting"), shows what is waiting on a worker in three
queues, the longest waiting first. Code: `app/services/task_queues.py`, `app/routes/tasks.py`,
`frontend/src/pages/TasksPage.tsx`.

Nothing is stored for the queues. There is no task table and no "waiting" flag. Each queue is
worked out from the applications, determinations, notices given and evidence on record, every time
it is read, so it can't disagree with them. Nothing is assigned to anyone yet.

## The API

`GET /v1/tasks` needs `determination:read`, as the decisions it lists do. Each task names the
application, the `kind` of page that shows it (`snap`, `msp`, `ead`, `ltss`), and the person it is
about, with their legal name today. That person's case view is [case-view.md](case-view.md).

### Applications to decide (`to_decide`)

These are applications that are not approved or denied yet, oldest first.
- **SNAP:** the queue uses the clock of [snap-clock.md](snap-clock.md): whether the application
  waits on the household or on the agency, the day to decide by, the day it could be denied from,
  and how many things the household was asked for in writing and still owes. When the days are not
  on record (for example, unreviewed figures outside DEMO MODE), they are null and the application
  is still listed.
- **MSP, EAD and LTSS:** an application is listed while some person applying has a latest decision
  that neither passed nor failed, as in their lists. These programs have no clock here, so the days
  are null.

### Notices to give (`notices`)

For each application, person, rule and month, the latest decision is taken. It is listed when it
has a notice ([snap-notice.md](snap-notice.md), [medicaid-notice.md](medicaid-notice.md)) and none
is recorded as given in `notice_delivery`. A decision has a notice when:
- it is an approval or a denial;
- or it is SNAP's notice of what is missing, for an application not decided yet.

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

## Audit

Every read records one disclosure per table:
- applications, determinations and names, by the columns shown;
- each changed record by `recorded_period` only, since the queue shows when it changed and nothing
  of what it says.

No value is in any event.

## Limits

Every queue is worked out over every application on each read: fine for this project's volumes,
not for a State's. Paging, filters by program or office, and assignment to workers wait for real
volumes and for hosting (#10). Renewals due (ADR 0008's `renewal_due_date`) join the queues once
#45 builds them. NAC matches to resolve stay on the NAC page, because they need `evidence:record`.
