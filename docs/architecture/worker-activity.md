# Worker activity: the supervisor's dashboard

#337, after [ADR 0011](../adr/0011-supervisor-dashboard.md). A supervisor sees what each worker did
over a period, and what is waiting, statewide.

Code:
- `app/models/staff.py`
- `app/services/worker_activity.py`
- `app/routes/worker_activity.py`
- migration `0033`
- the page: `frontend/src/pages/SupervisorPage.tsx` (#339)

The drill-down into one worker's actions is #338.

## Who the staff are

`staff_member` keeps one row per staff sign-in:
- the identity provider's id (`actor_id`, the audit log's actor);
- the username;
- the staff roles held;
- when the row was first and last seen.

`GET /v1/me` writes it, which the app reads when a page is opened or reloaded.
- **Staff** means `eligibility_worker` or `supervisor` (`STAFF_ROLES`). Assisters, applicants,
  representatives, auditors and policy administrators are never on it.
- **It is written only when something changed:** the username, the roles, or a last-seen time more
  than a day old. An ordinary page load writes nothing.
- **It is not evidence:**
  - the username, roles and last-seen time change in place;
  - a row is never deleted, so an actor id keeps its name as long as the log is kept;
  - nothing in it is logged, and writing it is no audit event, since it holds nothing about
    anyone applying.
- **Database access:**
  - the API may insert a row, and update only the username, roles and last-seen time;
  - row-level security lets staff read every row, and write only their own (`actor_id = rie_actor()`).

## `GET /v1/supervisor/worker-activity`

It needs `worker_activity:read`, which only supervisors hold.
- `since` and `until` are days in Rhode Island, both included. By default the period is the last
  30 days; it is at most 92 days.
- Errors: `422 since_after_until` and `422 period_too_long`.
- These limits are design choices to keep a read small, not policy figures.

| Per worker | From |
|---|---|
| `applications_filed` | `create` events on `application` |
| `decisions_made` | `create` events on `determination` (one per person decided) |
| `notices_given` | `create` events on `notice_delivery` |
| `records_changed` | `create`, `update` and `delete` events on evidence tables |
| `people_opened` | Distinct people in their `read` and `reveal` events |
| `first_decisions`, `days_to_decide_average`, `days_to_decide_longest` | For each application whose first approval or denial they made in the period: the days from its application date to that decision, in Rhode Island |

Rules for the counts:
- **Only the worker's own successful actions count:** events whose actor is that sign-in as a
  user, with the outcome `success`.
- **Batch jobs and outside services are no one's work** (`acting_as`, `system` or `service`).
- **Everyone on `staff_member` is listed**, including those who did nothing in the period.

`waiting` lists each queue of the task page ([task-queues.md](task-queues.md)), statewide: its
count, and the day its first item sorts by. That day is when it was filed, decided, changed, due,
decided owing a month (restorations), when its reminder letter is due (reminders), or saved. Nothing is assigned to a worker, so there is no queue per worker.

Nothing is stored for this: every figure is worked out from the audit log and the records on each
read.

## Audit

Every read records one `read` event:
- `resource_type` is `worker_activity`;
- the resource ids are the `staff_member` rows shown;
- there are no subjects and no data classes.

No person is disclosed: the response has counts and staff, and nobody's records.

## `GET /v1/supervisor/worker-activity/{staff_id}/events`

The drill-down (#338): what one worker did in a period, newest first. Same permission, and the
same `since` and `until`. `404` when there is no such member of staff.
- **Each event:**
  - when, the action and the purpose of use;
  - the break-the-glass reason, if they gave one;
  - the outcome. Denials are shown too, since they are what a supervisor reviews.
  - the table and row ids, the ids of the people the rows are about, and the data classes.
- **Never a name or a value**, since the log holds none. A supervisor opens a person through the
  case view, which records its own disclosure.
- **Only their own actions as a user.** A batch job's are never anyone's.
- **Paging:** at most 200 events a page (`PAGE`, a design choice). `next_before` is passed back as
  `before` for the next page, and is null on the last one.

Every page is a disclosure about the people in it, recorded as two `read` events:
- one on `worker_activity`, naming the staff row;
- one on `audit_event`, naming the events shown, with their people as subjects. Each person's
  access history then shows that a supervisor looked at that worker's work on their record. A page
  with no events records only the first.

## Limits

- **Volume:** counting runs over every audit event in the period. That is fine for this project's
  volumes, not for a State's. A reporting copy waits for hosting (#10).
- **The "to decide" queue:** it holds every application not approved or denied, including one only
  pending. The first approval or denial is what counts as deciding.

## The page

`/supervisor` (#339) shows the counts and the queues; `/supervisor/workers/{staff_id}` shows one
worker's actions. Both are behind `worker_activity:read`, like every other page behind its
permission (`Guard`), and the link in the menu shows only to those who hold it. The API checks the
permission again on every request.

- **The period** is in the address (`?since=&until=`), so a link or a reload shows the same days.
  Without one the API's default applies, and the form starts from the days the API used. A period
  the API refuses (422) is said in words; the page doesn't check it itself.
- **The drill-down** links from each worker's name, with the same period. `before` in the address
  is the page: "Older actions" passes `next_before`, "Newest actions" drops it.
- **People are shown by id only:** the last group of their id, linked to their record. Opening one
  is its own disclosure, recorded by the case view. Kinds of record are shown by the audit log's
  name for them (`resource_type`); actions, purposes, results and data classes have words in both
  languages.
- **Nothing is kept:** like every page of people's data it reads through `usePrivateQuery`, once,
  and forgets it when the page closes or the user signs out.
