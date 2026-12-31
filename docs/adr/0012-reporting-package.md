# 0012. Reports and metrics: counted from the records, kept as totals

- Status: Accepted by the project owner (2026-12-27). Changed by the project owner (2026-12-31,
  #399): reports are counted by a worker when asked for, and kept, no longer live on each read.
- Date: 2026-12-23

## Context
Issues #332 (caseload), #333 (deadlines) and #334 (submissions) build the reporting package. This ADR
settles what they share. [Research 07](../research/07-reporting-requirements.md) says which reports
exist, who asks for them and what they count. From it:
- **There are two kinds of output.** FNS-366B, the CMS Performance Indicators and Eligibility
  Processing Data are totals. T-MSIS, the MMA file, buy-in, eDRS and quality control cases are files
  about people.
- **Reports count different things under one name.** "Late" and "denied" differ by report
  (research 07 §5).
- **CMS asks for an updated report beside the first one**, so a report has to say what it knew when.
- **What can't be measured is left blank** in the Performance Indicators, never entered as zero.

What the system already does, and what limits the choice:
- **Applications, determinations, segments, notices given and hearings are kept, never overwritten**,
  each with the time it was recorded. So most of a past report can be counted again. Not all of it:
  - merging two records of one person changes `person.merged_into_person_id` in place, so a count of
    people can change for a past date;
  - `created_at` is when a transaction began, so a row can appear after a report ran and still be
    dated before it;
  - the code that counts changes.
- **Row-level security is deny-by-default**, and asks for an audit context
  ([database-roles.md](../architecture/database-roles.md)). An ordinary Postgres view applies the
  policies of the view's *owner*, not of whoever reads it, unless it is made with
  `security_invoker` ([CREATE VIEW](https://www.postgresql.org/docs/18/sql-createview.html)). Our
  owner isn't bound by the policies, so an ordinary view would go around them. A materialized view
  is a stored copy, made with its owner's rights.
- **Demo decisions are marked** for good (`determination.draft_parameters`;
  [demo-mode.md](../architecture/demo-mode.md)).
- **A decision that used federal tax information** keeps its trace in the `fti` schema. Reporting
  isn't one of `FTI_PURPOSES`. Its outcome and reason codes are public.

## Decision
- **Where it lives: `app/reports/`, in the API's code.** Not a separate service: that would need its
  own copy of the data, or its own way around row-level security. Routes stay in `app/routes/`. The
  counting runs in its own process, the `reports` worker, from the same image (changed 2026-12-31).
- **Reports read the records themselves, with queries in SQLAlchemy.** No reporting table about
  people, no warehouse, no database views. They run as the API's own role in an audit context, so
  row-level security holds.
- **Counted by a worker when asked for, and kept** (changed 2026-12-31, #399; until then: counted
  live, each time). Asking records a request; the `reports` worker counts it outside the API's
  processes and keeps the totals, insert-only, with when they were counted. A page shows the latest
  count and can ask for another. Nothing counts on a schedule. No materialized view and no stored
  counters about people: what is kept is a report's totals, about nobody, as a run is. The values a
  report reads of each decision are kept beside it (`determination_report`), so a count never reads
  a decision's whole snapshot and trace.
- **One place says which decisions count.** Every query starts from the same function, which:
  - leaves out every demo;
  - takes only what was recorded by the report's "as of" time;
  - counts people through merges, so one person with two records is one person.

  A test runs every report over demo decisions and expects none to be counted.
- **An application with only demo decisions counts as not decided**, which it is. The report says how
  many demo decisions were left out. In DEMO MODE every report carries the label and can't be marked
  as submitted. While the content is unreviewed, a correct report is mostly blank or zero.
- **Each report has its own definitions.** Shared code gives plain facts: filed on, decided on,
  outcome, reason codes, given on. What is late, denied or a unit is defined per report, with its
  citation and a version. A new edition of a form is a new version, never an edit. Legal time limits
  come from the policy parameters (`api/params/`), never from the code. A form's own bands belong to
  the form's definition. Days are days in Rhode Island.
- **What can't be measured is blank, with the reason.** That covers a fact that isn't recorded
  (research 07 §6), and a figure that needs a trace the report may not read because it holds federal
  tax information. A figure is never reported short without saying so.
- **A report that is run for submission is kept: `report_run`.** One insert-only row has:
  - the report, its version, the period and the "as of" time;
  - the code release, and the time the parameters were read at;
  - every total, and every blank with its reason;
  - who ran it (an actor id), and which earlier run it updates.

  It is a record of what was reported, like a notice given. It isn't a source for any other figure.
  It holds no person's id and nothing about one person except what a small total may imply. Looking at
  a metric on screen stores nothing.
- **Totals and files about people are separate.**
  - *Totals* never return a row about a person or a person's id, on screen or in a file. A read is
    one audit event about the report, with no subjects.
  - *Files about people* are not built here. Each has its own issue (#50 T-MSIS, #52 MMA and
    buy-in), contract and permission. Everyone in the file is recorded as a subject of the
    disclosure, as for NAC ([nac.md](../architecture/nac.md)). They hold only the fields the
    receiving agency's format asks for.
- **Small numbers are hidden from everyone but the agency the report is for.** A total from 1 to 10
  can point to someone.
  - The submission has the true number, because the agency requires it.
  - Any copy meant for others hides it, and whatever would let it be worked out, such as a total
    beside it. Zero is shown. Every hidden line reads "not shown" (changed in #334 from "fewer than
    11" for the small ones: telling which are small helps to work them out).
  - The figure is CMS's
    ([cell size suppression policy](https://resdac.org/articles/cms-cell-size-suppression-policy),
    version of 2024-01-26). It binds researchers under a CMS data use agreement, not a State's own
    reports. We take it for every program, for now (decided by the project owner, 2026-12-23), because
    no SNAP figure or State rule was found. It will be a cited parameter, so a State rule can
    replace it.
- **A new permission, `report:run`, for supervisors only** (decided by the project owner,
  2026-12-23). It isn't `worker_activity:read`, which is about staff. Reports get their own purpose of use, `reporting`,
  without access to federal tax information. The purposes allowed by law are those of running the
  program (42 CFR 431.302; 7 CFR 272.1(c)(1)).
- **Nothing is sent.** Performance Indicators and Eligibility Processing Data are typed into a CMS
  portal, and FNS-366B into an FNS one. The output is a worksheet with the form's own line numbers.
  Every one says that this project is independent and not a State or federal filing.

## Alternatives not taken
- **Database views** (named in #331). Safe only if every one is made with `security_invoker`, which
  one forgotten line would undo. Queries in code have no such trap, and mypy and the tests see them.
- **Materialized views.** Fast, but a second copy of people's data outside row-level security.
- **Counting a past report again instead of keeping it.** It would need a history of merges and old
  code, and could still differ from what was sent.
- **One set of metrics for all reports.** The definitions disagree, so some report would be wrong.
- **Counting live on each read** (this ADR as accepted on 2026-12-27). The load test (#398) found
  reports taking more than a minute at 300,000 applications, holding every decision of a period in
  the memory of a process that also serves workers' pages. That is #399.
- **Counting faster and still live**, in SQL. It makes a count faster, not short: a State's year of
  decisions is still read on a page's request. It can still be done inside the worker if it is needed.

## Consequences
- #332 and #333 start with the shared function and the plain facts, then add definitions. #334 adds
  `report_run` and the worksheets, and should leave out CMS-64, which reports spending.
- `report_run` needs a `TABLE_PRIVILEGES` entry (insert and read only) and a row-level security
  policy. It is about nobody, so its policy asks only for a context, and the permission is the gate.
- A count reads many rows. It does so in the worker, never while a page waits; a supervisor sees
  how old the count shown is.
- A corrected record changes later counts, never a report already run. The difference between the two
  is what an updated report shows.
- #332 assumes a `notice.created_at`. There is no such table: a notice is written from its
  determination, and `notice_delivery` records when it was given. Decision to notice given is
  measured from those two.
