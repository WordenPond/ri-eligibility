# The load test

How the system behaves with a State's caseload in it. Rhode Island's own counts aren't used: the
goal was 300,000 applications, and a page within a second
([ADR 0013](https://github.com/WordenPond/ri-eligibility/pull/389)).

Code: `api/loadtest/`, `docker-compose.load.yml`. Synthetic data only.

## Running it

```sh
make load-test                 # about 32,000 applications, some ten minutes
make load-test CASES=280000    # about 300,000: 25 GB of disk and three hours, most of it loading
make load-test-copies          # then: 1, 2 and 4 copies of the API on that database
make load-test-clean           # remove its containers and its database
```

Results go to `.load/results-<applications>.json`, and a line a page to the screen:
`ok`, `SLOW` (a second or more) or `FAIL`.

1. **Examples.** 31 households are filed and decided through the real API, so every row is one the
   system wrote itself. They cover SNAP, MAGI, MSP, LTSS and one application for several programs.
2. **Copies.** Each copy of an example is another household: new ids, names, synthetic Social
   Security numbers, addresses, one of 400 workers, moved back by 0 to 11 months. Only the first
   `AUDITED` households (15,000) get audit events, and the log's chain is made again for them.
3. **Measuring.** Crowds of 8 and then 32 workers do a day's mix of work for a while. Then each
   page is asked for up to 12 times, one at a time, with how much of the time was the
   database's. A page gets a minute.

**It runs only on a database named `rie_load`, and never in production.** It loads the policy
figures as if a person had reviewed them, because decisions made in DEMO MODE grant nothing and
don't count in reports. No figure is marked as reviewed anywhere else.

## What it found, 2026-12-28

One virtual machine: 8 cores and 16 GB, of which the API had 3 cores, 5 GB and 4 processes, and
PostgreSQL 4 cores and 6 GB. Middle time in seconds, one request at a time. "Before" is the
code of #393.

| Page | 29,500, before | 29,400, fixed | 301,900, before | 302,000, fixed |
|---|---|---|---|---|
| SNAP applications, newest | 0.37 | 0.05 | 0.58 | 0.13 |
| SNAP applications not decided, oldest first | 0.52 | 0.19 | 2.31 | 1.96 |
| SNAP applications, page 1,000 | 0.05 | 0.05 | 0.68 | 0.15 |
| MAGI applications | 0.21 | 0.06 | 2.14 | 0.36 |
| MSP applications | 0.16 | 0.03 | 1.89 | 0.14 |
| A person's case | 0.08 | 0.03 | 0.53 | 0.05 |
| A person's history | 0.13 | 0.10 | 0.18 | 0.13 |
| A SNAP application | 0.08 | 0.07 | 0.06 | 0.07 |
| Its decisions | 0.02 | 0.02 | 0.02 | 0.02 |
| Its deadlines | 0.04 | 0.03 | 0.04 | 0.04 |
| Its records | 0.10 | 0.10 | 0.15 | 0.14 |
| A MAGI application | 0.03 | 0.03 | 0.04 | 0.04 |
| A decision | 0.02 | 0.02 | 0.02 | 0.02 |
| A decision's notice | 0.04 | 0.04 | 0.04 | 0.04 |
| Hearings | 0.01 | 0.01 | 0.01 | 0.01 |
| File a SNAP application | 0.19 | 0.19 | 0.27 | 0.32 |
| Decide a SNAP application | 0.23 | 0.19 | 0.55 | 0.27 |
| Who opened a person's records | 0.02 | 0.02 | 0.03 | 0.02 |
| A worker's actions | 0.03 | 0.03 | 0.03 | 0.03 |
| Report: caseload | 4.78 | 4.50 | over 60 | over 60 |
| Report: compliance | fails | 14.51 | over 60 | over 60 |
| Report: FNS-366B | 8.66 | 2.59 | over 60 | over 60 |
| Report: performance indicators | 4.08 | 3.94 | over 60 | over 60 |
| Supervisor's dashboard | over 60 | over 60 | over 60 | over 60 |
| Task queues | over 60 | over 60 | over 60 | over 60 |

"Fails": the connection was dropped after 46 seconds, with the API at its limit of 5 GB. "Over 60": no answer in a minute.

| Workers at once | Applications | Requests a second | Middle | 95 of 100 within |
|---|---|---|---|---|
| 8 | 29,500, before | 26 | 0.15 s | 1.0 s |
| 8 | 29,400, fixed | 45 | 0.11 s | 0.6 s |
| 8 | 301,900, before | 11 | 0.38 s | 1.9 s |
| 8 | 302,000, fixed | 34 | 0.15 s | 0.7 s |
| 32 | 29,500, before | 26 | 0.79 s | 3.2 s |
| 32 | 29,400, fixed | 42 | 0.46 s | 2.5 s |
| 32 | 301,900, before | 16 | 1.41 s | 4.4 s |
| 32 | 302,000, fixed | 28 | 0.71 s | 3.5 s |

No request failed, but for one decision refused with a 409 (29,400, 32 workers at once). The tool
didn't keep the reason then. It does now, and in a later run with 32 workers (2,700 applications,
2026-12-29) both refusals among 5,924 requests were `already_being_decided`: two workers had
picked the same case at the same moment, and only one may decide it.

### Several copies of the API, 2026-12-29: the gain isn't known yet

`make load-test-copies` gives 1, 2 and 4 copies (one process and one processor each, behind nginx)
the same work on the same database ([scaling.md](scaling.md)). It was run with 5,360 applications on
a virtual machine that was some twenty times slower that day than for the figures above: the code
of #398 answered 1.5 to 1.7 requests a second there with 8 workers, and every number of copies about 2. **So the run
doesn't show what more copies gain, nor where the database or the audit log becomes the limit.** Run it again on a
machine that isn't the limit itself. What it does show, with 32 workers:

| Copies | Most connections (limit) | Time all connections waited for the audit log's lock, in about 30 s | Failed requests | Audit log's chain |
|---|---|---|---|---|
| 1 | 9 (10) | 0 s | 0 | whole |
| 2 | 19 (20) | 2.6 s | 0 | whole |
| 4 | 38 (40) | 20.7 s | 0 | whole |

Copies take turns at the audit log, so the wait grows with their number. Within one copy, events
share a transaction instead.

### Fixed

- **A list of SNAP applications** read every policy figure again for each of its 25 rows.
- **A page of one program's applications** read all applications to sort them. It has an index now
  (`ix_application_program_date`).
- **The MAGI, MSP, EAD and LTSS lists** worked out the latest decision of every application ever
  filed, to say which of the 25 on the page are decided. They ask about those 25.
- **A person's case** read every application and every decision. Its parts are now asked for
  separately, so each uses its index. Decisions that name someone in an array go through
  `rie_determinations_naming` ([database-roles.md](database-roles.md)).
- **Deciding a SNAP application** read every household's interviews, and every person to find
  records merged into one.
- **Reports** loaded whole explanations (a SNAP one is about 150 KB) to read a few conclusions, and
  FNS-366B asked for them one decision at a time. The database now picks the conclusions out,
  5,000 decisions at a time.

`tests/test_large_caseload.py` fails when one of the questions these pages ask can only be answered
by reading a whole table, and `tests/test_snap_applications_list.py` when a longer page reads the
figures more often.

### Not fixed

- **The task queues and the supervisor's dashboard** don't answer in a minute, and at 1,000
  applications they already took half of one. They work out every open application on each read.
  This is what the stored work queue of ADR 0013 is for. So is the list of undecided SNAP
  applications, oldest first, at 2 seconds.
- **Reports** don't finish in a minute at 300,000. Run alone with no limit, on a database with
  everything it needs already in memory:

  | Report | Time | In the database | Memory |
  |---|---|---|---|
  | Caseload | 73 s | 26 s | 1.4 GB |
  | Performance indicators | 148 s | 119 s | 1.5 GB |
  | FNS-366B | 130 s | 119 s | 0.9 GB |
  | Compliance | stopped after 185 s | | |

  They take three values out of each decision's stored input. That input is kept apart from the
  row, so it is one more disk read for each of 510,000 decisions: the query takes 0.4 s without
  them, 14 s with them in memory, and more than 170 s from disk. Reports also hold every decision
  in memory. They need those values as columns, and to run outside the processes that serve
  pages, with the result kept. With the fixes the API still ended the run of 29,400
  applications at its limit of 5 GB.
- **Filing under a crowd.** Alone it takes 0.3 s, with 32 workers at once 4 to 5 s. Why wasn't
  looked into.

### What it doesn't say

- **It is not a State's server.** A small shared virtual machine was used, whose speed varies: at
  one point it ran at a third of its speed for half an hour, and what was measured then was thrown
  away. Compare the columns with each other, not with a promise.
- **The mix is a guess.** How common each kind of household is, and what a worker does in a day,
  are assumptions. 31 examples repeat, so real data varies more.
- **The audit log was small:** 15,000 of the households have events. A real log grows with every page read.
- **Loading is not filing.** Copies are written straight to the tables. Only the examples, and what
  is filed while measuring, went through the API.
- Files for CMS and the plans (T-MSIS, 834, MMA, buy-in) weren't measured, nor was the website.
