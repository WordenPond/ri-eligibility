# 0013. The work queue: a stored index of what may be waiting, checked by the live rules

- Status: Proposed
- Date: 2026-12-26

## Context
`GET /v1/tasks` works out every queue over every application on each read, and stores nothing, so
it can't disagree with the records ([task-queues.md](../architecture/task-queues.md)). That page
says it is "fine for this project's volumes, not for a State's". The goal is now a full
replacement for RIBridges ([ADR 0004](0004-containers-infrastructure-agnostic.md)).

**Measured on 2026-12-26**, with synthetic data on one 8-core machine:

| Applications | One read of `/v1/tasks` | Statements | Memory |
|---|---|---|---|
| 450 | 14.5 s | 6,969 | 671 MB |
| 1,800 | 61.6 s | 27,819 | 2.6 GB |

It grows in step with the applications: about 34 ms and 15 statements for each. Every read also
records everyone listed, statewide, as disclosed to that worker.

**Would better queries be enough?** We tried, with 100,000 applications, 250,000 people and
2,000,000 facts, as the API's role under row-level security:

| Queue | One SQL query |
|---|---|
| Applications to decide (SNAP, without its days) | 0.17 s |
| Notices to give | 0.56 s |
| Changes to decide, looking in **one** evidence table | 5.7 to 5.8 s |
| A stored index: a page of 50, and the count | 0.007 s and 0.002 s |

- The changes queue has to look in every kind of evidence, and there are 22 evidence tables.
- An index on when a record was made doesn't help the API: row-level security keeps its role from
  using one, as with the audit log (#178). A `SECURITY DEFINER` function could use it. But a
  decision can be a year old, so it would still read most of what was recorded since.
- These times grow with the history kept, not with the work waiting.

## Decision
**Store which items may be waiting. Never store why, and never let the stored row decide.**

- **`work_item`**: one row for each thing that may be waiting in a queue. It holds:
  - the queue, and the ids of the application, determination, case and person;
  - the program and kind of page;
  - the dates to sort by and to show it from;
  - when it opened and when it closed.

  It holds no name, no reason, no amount, and nothing about federal tax information.
- **Nothing stored depends on today.** A renewal's row holds the day it is to be shown from, not
  "due". The passing of a day therefore changes no row.
- **The live rules have the last word.** A read takes one page of rows (50), then today's code
  works out those 50 as it does now: whom an application waits on, its days, the names. A row that
  is no longer waiting isn't shown, and is closed. So a worker never sees a wrong item. What could
  go wrong is an item **missing**, and the next four points are about that.
- **The database notices every change.** A trigger on each table the queues read adds a row to
  `work_mark`: whose record or which application changed. It is in the same transaction, so a
  change is never saved without its mark.
  - It is a trigger, not a hook in Python, because evidence is closed by direct SQL updates that
    the ORM's events don't see.
  - Marks are only ever added, so that two writers never wait for each other.
  - Every table is listed as marking or not marking, with the reason. A test fails for a new table
    that isn't listed, as `TABLE_PRIVILEGES` does.
- **Refreshing works out one application again** with the same code as a full read, as a system
  actor that sees every record and never federal tax information. It isn't done inside the request
  that made the change: an applicant's own request may not see all the records it needs, and a
  fault in the queue must never stop an application or a decision from being saved.
  - A **worker container** does it, within seconds.
  - A read by staff first refreshes what is still marked, up to 50, so the queue is right even
    without that container.
  - When more is waiting than that (a mass change), the response says how many, and the page
    tells the worker that the list is catching up.
- **It can be thrown away and made again.** `python -m app.work rebuild` does that, as after a
  deployment that changes a rule or a figure the queues use. `python -m app.work check` compares it
  with a full live read and fails on any difference.
- **Nothing else may read it.** Decisions, notices, when a change takes effect, legal time limits
  and reports keep reading the records.
- **Reading is by page:** 50 at a time in the order the queues have now, with a count for each,
  and filters by queue and program. Only those shown are recorded as disclosed.

### Who works on what
Which worker has a case can't be worked out from anything, so it is a fact, not part of the index.
- **`work_assignment`**: an application, whom it is assigned to (`staff_member`, ADR 0011), by whom
  and when. Rows are added and ended, never changed, and a rebuild never touches them.
- It is by **application**, not by queue item, so that a household keeps one worker from the
  application to its notice.
- **It decides whose list something is on, never who may see it.** Workers stay statewide
  (ADR 0010).
- A worker can take a case that nobody has. A supervisor can assign one to anyone.

## What this changes in earlier rules
"Never store a task or a waiting flag" becomes: **never store why something waits, and never decide
from the index.** `CLAUDE.md`, `task-queues.md`, and the lines in ADR 0011 and
`worker-activity.md` that say nothing is stored or assigned, change with the code, not with this ADR.

`CLAUDE.md` rule 3 stands: the index derives from the records and holds nothing about a household.

## Other ways considered

| Way | Why not |
|---|---|
| Keep it live with better SQL | Fast enough for two queues. The changes queue is too slow, and gets slower each year |
| A materialized view | Refreshed as a whole, so it is always behind. Row-level security doesn't apply to it. The queues' rules would be written twice, in SQL and Python |
| Tasks that code opens and closes | Every code path has to remember to close them. This is how a task list comes to disagree with the case |
| Refresh in the request that made the change | A request with an applicant's scope can't see enough, and a fault would stop the filing |
| A message broker | One more system to run and secure. PostgreSQL does it (ADR 0004) |

## Consequences
- A page costs about the same however many applications are on record.
- An item can appear a few seconds late, or later in a mass change. It is never shown wrongly.
- Each write also adds a mark. Old marks have to be cleared by the owner, as the API can't delete.
- A full rebuild of 100,000 applications would take about an hour at today's 34 ms each, less when
  several workers share it. This is worked out from the figure above, not measured.
- The first **background worker** comes with it. Mass renewals and mailing will use the same one.
- There is a new way to be wrong: a table listed as not marking when it does. The tests of
  `test_task_queues.py` run against both ways of reading, and `check` finds the rest.

## In what order
Eight open pull requests change this same code (#373 to #377, #379, #385 and #386). The
work starts after they merge:
1. The two tables, the triggers and their list, refresh, `rebuild` and `check`. The page still
   reads live.
2. `GET /v1/tasks` and the supervisor's counts read by page from the index, and the page gets
   paging and filters.
3. The worker container.
4. Assignment.
5. The load test, with 300,000 applications or more. **The target is under one second for a page.**

## For the project owner to decide
1. **May the index be stored,** as above?
2. **Assignment:** may workers take cases themselves, or do only supervisors assign them?
3. **By application,** or by household across all its programs? This ADR says by application,
   because each program's work can need a different worker.
