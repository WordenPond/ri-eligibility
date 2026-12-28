# The work queue's index

[ADR 0013](../adr/0013-stored-work-queue.md), step 1. The task queues ([task-queues.md](task-queues.md))
are worked out over every application each time they are read, which takes minutes for a State. This
is the ground for reading them a page at a time: a stored index of what **may** be waiting, and marks
that say whose records changed. **Nothing reads or fills the index yet:** `GET /v1/tasks` still works
out everything live.

Code: `app/db/work_marks.py` (which tables mark), `app/models/work.py`, migration 0041. Tests:
`tests/test_work_marks.py`.

## Two tables

Neither is a record. Both can be thrown away and made again.

- **`work_item`**: one row for each thing that may be waiting. It holds the queue, ids (application,
  determination, case, hearing, who applied, whom it is about), the program and page, and dates. No
  name, reason or amount, and nothing about federal tax information.
  - Nothing in it depends on today: `show_from` and `show_until` say when to show it, not that it is due.
  - The same thing is open once at a time (`uq_work_item_open`), and can wait again after it was closed.
- **`work_mark`**: one person **or** one application whose records changed, and when. It never says what
  changed. `done_at` is set once that was dealt with.
  - An id alone couldn't say what is still to do: a lower one can be committed after a higher one.

## A change is never saved without its mark

A trigger on every table the queues read runs `rie_mark_work` in the same transaction.

- **Once for each subject in a transaction,** however many rows are written about them.
- **Nobody waits for anybody.** Marks are only added, and two transactions never share a key. The key has
  the transaction's number and its start time, as numbers start again when a backup is restored elsewhere.
- **With its owner's rights** (`SECURITY DEFINER`): an applicant's own request has to leave a mark too, and
  may not see whom a resource belongs to. It returns nothing, and nobody can call it. The API can read
  marks, never write or remove one.
- **The old row counts as well.** When a merge is undone, whom the record was merged into is only there.
- **Who sees them:** staff and the system. A row says that someone applied, or was decided.

| Written to the list as | What is marked |
|---|---|
| `person:<column>` | that person |
| `application:<column>` | that application |
| `determination:<column>` | the application it decided, or its person when it has none |
| `hearing:<column>` | the application whose decision is appealed |
| `resource:<column>` | everyone who owns it, or ever did |

What it costs, measured on 2026-12-28 on one 8-core machine: roughly 35 to 65 microseconds for each row written, with 2,000 rows in one
transaction. What it costs with 300,000 applications on record is not measured yet.

## A new table

It goes in `MARKS` or in `NOT_MARKED`, with the reason, or a test fails. If it marks, its migration runs
`mark_ddl(table, *subjects)`, and its downgrade `unmark_ddl(table)` if the table stays.

**When in doubt, mark.** One mark too many costs a little work. One too few hides something from the
worker who should do it. Three tests watch for that:
- the live triggers are the ones listed;
- every kind of evidence marks;
- the tables that the queues' own statements name all mark, but for figures and drafts.

## What it doesn't notice

- **Figures, rules and codes:** they change with a deployment, after which the index is made again.
- **The passing of a day:** a row holds the days themselves.
- **Rows the owner deletes** (a legal purge): make the index again afterwards.
- **Applications saved to finish later:** that list is short, and is read as it is.

## What comes next

In the order of the ADR: working out one application's items from its marks, with `rebuild` and `check`,
once #386 has changed the queues; then reading by page, the worker container, and assignment.
