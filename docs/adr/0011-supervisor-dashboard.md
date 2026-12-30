# 0011. Supervisor dashboard: who may see a worker's activity, and from what

- Status: Accepted by the project owner (2026-12-27)
- Date: 2026-12-22

## Context
Supervisors need to see how work is going: how much each worker did, how long applications
waited, and what is still waiting. They also need to review what a worker did on which cases. That
review is research 05 §B5's "supervisor attestation of their staff's access patterns", and the way
break-the-glass access gets looked at.

This is new: one user seeing another user's activity. Until now the audit log answered only
"who accessed this person's record" (`GET /v1/audit/people/{id}/access-history`, `audit:read`). It
is about people, not workers.

What is on record already:
- **`audit_event` already records every action, with who did it.** Every evidence write, search,
  decryption, disclosure, decision and notice given has an event. Each event holds `actor_id` (the
  identity provider's stable id, never a name), the time, the action, the purpose, the tables and
  row ids, and the people the rows are about. It never holds a value ([audit-log.md](../architecture/audit-log.md)).
- **Some tables also say who created them.** `application`, `application_filing` and
  `notice_delivery` have `created_by`.
- **Nothing is assigned to anyone.** The task queues are worked out from what is on record, and
  no queue belongs to a worker ([task-queues.md](../architecture/task-queues.md)).
- **Workers are statewide** (ADR 0010; decision of 2026-12-21).
- **No team is on record.** No table says which workers report to which supervisor.

Issues #336–#339 build the dashboard; this ADR settles what they share.

## Decision
- **A new permission, `worker_activity:read`** (`Permission.WORKER_ACTIVITY_READ`). It is given to
  `supervisor` only.
  - It is not `audit:read`. That permission is about people's records, and an auditor holds it
    without any role in managing staff. Keeping the two apart lets each be granted or withdrawn on
    its own.
  - Workers don't hold it. They can't see each other's activity, nor their own totals here.
  - Auditors don't hold it for now. They review the log about people; giving them this too is a
    later decision if one is wanted.
- **Every supervisor sees every worker, statewide** (decided by the project owner, 2026-12-22).
  This follows ADR 0010: workers aren't limited to an office or a caseload, so their supervisors
  aren't either.
  - No team or reporting-line table is added.
  - If Rhode Island ever limits workers by unit, a scope will be added the way `RecordScope` was:
    a value in the session's context that Postgres checks. It won't be a filter in a route.
  - Supervisors see each other's activity too.
- **Postgres's row-level security stays as it is.** A supervisor's scope is already `all`, so the
  `rie_context` policy on `audit_event` (`rie_scope('all') OR actor_id = rie_actor()`) already lets
  them read every event. No new policy or scoping table is needed.
  - The permission is the gate between workers, as it is for every staff read.
  - A worker's scope is also `all`, and no route gives a worker another worker's events.
- **Activity comes from `audit_event`, and only from it.**
  - No activity log is added beside it.
  - No counter or total is stored.
  - Each figure is worked out on every read, as the task queues are, so it can't disagree with
    the log.
  - Dates of filing and of decision come from the applications and determinations themselves.
- **One small table is added: who the staff are** (`staff_member`).
  - The log names an actor only by the identity provider's id, which means nothing to a person.
    It also can't tell a worker's events from an applicant's.
  - So the API keeps one row per staff sign-in: the id, the username from the sign-in, the staff
    roles held at the latest sign-in, and when it was first and last seen.
  - The row is written when a user with a staff role reads their own profile (`GET /v1/me`),
    which the app does when a page is opened or reloaded. It is written only when the username
    or roles changed, or it was last seen more than a day ago, so an ordinary page load writes
    nothing.
  - It is about staff, never about anyone applying. Nothing in it is logged, and the username
    never goes into an audit event. Writing it is not an audit event either, since it holds
    nothing about anyone applying.
  - It is not evidence. The username, roles and last seen are updated in place; a row is never
    deleted, so the audit log's actor ids keep a name as long as the log is kept.
  - Access follows the database rules ([database-roles.md](../architecture/database-roles.md)):
    - a `TABLE_PRIVILEGES` entry: insert, and update of the username, roles and last-seen
      columns only, never DELETE;
    - RLS with a `rie_context` policy: read with scope `all`; insert and update only one's own
      row (`actor_id = rie_actor()`).
  - It is the only state the dashboard keeps. Anyone who has never signed in since it exists is
    not on it.
- **What the workload view shows (#337).** It covers a period of up to 92 days; the default is
  the last 30. Those limits, and the 200 events a page below, are design choices to keep each
  read small; they are not policy figures.
  - **Who counts as a worker:** a user actor on `staff_member`. The system's own jobs and
    batch commands (`acting_as`, `actor_type` `system` or `service`) are not anyone's work, and
    neither are applicants, representatives or assisters.
  - **Per worker:** counts of applications filed, decisions made, notices recorded as given,
    records changed, and distinct people whose records they opened.
  - **Per worker, waiting time:** the average and the longest number of days from filing to first
    decision, for the decisions they made.
  - **Statewide only, waiting work:** each queue's depth and its oldest item. Nothing is assigned
    to a worker, so there is no queue per worker. That waits for assignment
    ([task-queues.md](../architecture/task-queues.md#limits)).
  - **Never shown:** any person, any value, any ranking or score. Counts alone don't say whether
    someone works well; they show where help is needed.
  - **Audit:** one `read` event with `resource_type` `worker_activity`, whose resource ids are the
    `staff_member` rows shown. No person is disclosed, so there are no subjects.
- **What the drill-down shows (#338).** For one worker and a period: their events, newest first,
  each with the time, action, purpose, the break-the-glass reason if one was given, the table and
  row ids, and the ids of the people they are about.
  - It shows no names and no values. A supervisor opens a person's case through the case view,
    which records its own disclosure.
  - It is a disclosure about those people. One `read` event (`resource_type` `audit_event`) has
    the shown events' ids as resource ids and their people as subjects. Each person's
    access history then shows that a supervisor looked at that worker's work on their record.
  - The `staff_member` row is recorded the same way, as for the workload view.
  - It is paged (at most 200 events a page), and every page is recorded.
  - Events about federal tax information are listed like the others. The event holds no FTI, only
    the fact that FTI was used, which is what a supervisor must be able to review.

## Consequences
- The dashboard needs no new access rule in Postgres, and the permission can be withdrawn without
  touching the database.
- A supervisor reading a worker's activity leaves the same kind of trail as any other read:
  - the workload view leaves one against the staff rows;
  - the drill-down leaves one against the people as well, so "who accessed my record" stays
    complete.
- Sorting the log by actor and time uses the existing index `ix_audit_event_actor`. Distinct
  people touched is a count over a bounded period. Both are fine at this project's volumes; a
  State's volumes may need a reporting copy, which waits for hosting (#10).
- A worker who has never signed in since `staff_member` exists, or whose roles changed, shows as
  their latest sign-in had them. The events themselves are always complete.
- Per-worker queues, team scoping and auditor access each need a later decision. None is built
  here.
