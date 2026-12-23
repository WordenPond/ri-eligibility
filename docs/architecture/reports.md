# Reports and metrics

#332, after [ADR 0012](../adr/0012-reporting-package.md) and
[research 07](../research/07-reporting-requirements.md). Totals for supervisors, counted live from
the records. Nothing is stored or sent, and no report is a State or federal filing.

| Endpoint | What it gives |
|---|---|
| `GET /v1/reports/caseload?since&until&as_of` | Volume, processing time, approvals and denials, notices and renewals, by program. Our own plain measures |
| `GET /v1/reports/fns-366b?fiscal_year&quarter&as_of` | Lines 3 to 6b of FNS-366B, for a quarter of a federal fiscal year (which begins October 1) |
| `GET /v1/reports/performance-indicators?year&month&as_of` | CMS Performance Indicators 5 and 7 to 12, for a calendar month |

Code: `app/reports/` (`records.py` is shared; one module for each report), `app/schemas/reports.py`,
`app/routes/reports.py`.

Not here: appeals, deadlines and FNS-366B line 7 (#333); worksheets to submit from and a record of
what was submitted (#334).

## Which decisions count

`Records` in `app/reports/records.py` is the one place that says so. Every report starts from it.
- **Never a demo.** What DEMO MODE decided was never real ([demo-mode.md](demo-mode.md)). An
  application with only demo decisions counts as not decided. Each report says how many it left out
  (`demo_decisions_left_out`), and carries `demo: true` while the system is in DEMO MODE.
- **Only what was recorded by `as_of`** (now, unless asked). The same period and `as_of` give the
  same figures again, with one exception: a merge of two records changes the person in place, so a
  past count can change with it.
- **People through merges.** Two records of one person are one person.
- **Only the rules that decide an application:** `snap.eligibility`, `magi.application`,
  `abd.ead_application`, `ltss.application` and `msp.application`.
- **Days are days in Rhode Island.**

An application counts once as decided:
- For SNAP, that is its first approval or denial. For Medicaid, it is the first one for each person
  applying.
- A decision on a month before the application (retroactive coverage) is part of it. It stands for
  the application only while there is no other.

A **renewal** is due in the month a period of eligibility ends with its term. A period that a later
decision cut short is not due. One that went on because a notice came too late (42 CFR 431.211) was
due at its own term. For SNAP it is the household's certification period, due once.

**Denials** are split in `app/reports/reasons.py`:
- *procedural*: what was needed never came, such as proof, an interview or a renewal form;
- *established*: the person or household doesn't qualify on what is known.

One established reason is enough. Every declared reason code is in one list, and a test fails for a
new one that isn't.

## What can't be measured is blank

A line is null, never zero, and `blank` names an entry of `explanations` that says why. CMS asks for
this in so many words. A line that departs from the form's definition has a `note` the same way.
- **A figure nobody has reviewed is not used** outside DEMO MODE, so the lines that need it are
  blank. The time limits are on record only from their effective dates: an approval filed before
  then leaves the late bands of that line blank.
- **A decision that used federal tax information** is counted, but a report may not read its trace.
  The lines that need the trace (9n to 9p) are then blank.

## FNS-366B, lines 3 to 6b

Definitions: the form (10/22) and its instructions (08/25/2022).

| Line | How it is counted here |
|---|---|
| 3 | First decisions on applications that recertify nothing. Late after 30 days (7 CFR 273.2(g)(1)), also for expedited ones: the instructions determine each line independently |
| 4 | First decisions on recertifications. Late after the period's last day for a household that applied by the 15th of that month (273.14(c)(2), (d)(2)); otherwise after 30 days (273.14(e)(1)) |
| (b) | **Only denials for ineligibility**, as the instructions say. Procedural denials are left out, with a note |
| 5 | 3 plus 4; blank when either is |
| 6a | Approvals entitled to expedited service, late after 7 days (273.2(i)(3)(i)). Whether the benefits were received isn't recorded, and the line says so |
| 6b | 0: in Rhode Island an application after the period ended is a new initial one (218-RICR-20-00-1 section 1.7(A)(2)), so it is in 6a |

## CMS Performance Indicators

Definitions: the Data Dictionary (effective June 2026) and CMS's questions and answers (2025-09-30).

| Indicator | How it is counted here |
|---|---|
| 5 | Applications when received; programs asked for together are one. Those an applicant filed online themself are 5c. How the others arrived isn't recorded (5d to 5g blank), and the marketplace's are elsewhere (5n blank) |
| 7 | Individuals whose period ends in the month, whatever was decided, MSP included |
| 8 | Individuals covered on the last day, each once, non-MAGI first. MSP is a limited benefit, so it is left out. Coverage that goes on while its renewal isn't decided counts (42 CFR 435.930(b)) |
| 9, 10 | Every final determination of the month: at application, at renewal, or other. Ineligible only when no other kind of Medicaid was found or is on record |
| 9n to 9p, 10m to 10o | From January 2027, when community engagement begins. When someone was denied for not showing it, 10m and 10n are blank: nothing records whether they were found not to meet it or didn't answer |
| 11 | Applications and renewals waiting at the end of the month: type `A`, a mix of applications and individuals |
| 12 | Days from receipt to the determination at application. A non-MAGI one after a MAGI one on the same filing is timed from that one. Day 30 is in 12k ("within 30 days"). Hours aren't recorded, so the same day is 12f |

CHIP lines are blank: no decision records whether title XXI funds the coverage. The Medicaid lines
that include such people say so.

## Who may read them

`report:run`, which only supervisors hold, statewide. A read:
- acts for the purpose `reporting`, whatever purpose the request came with, so it never has access to
  federal tax information (42 CFR 431.302; 7 CFR 272.1(c)(1));
- is one audit event that names the report, with nobody in it: totals disclose no one;
- never returns a person's id, or a row about a person.

**Small numbers are shown.** A supervisor may open every one of these records, so hiding a count
from them protects nobody. A copy that leaves the agency has to hide counts of 1 to 10 (ADR 0012);
that is part of #334, which makes such copies. Until then, don't publish these figures as they are.

Refused with `422`: a form for a period that isn't over (`period_not_over`), an `as_of` without an
offset (`as_of_needs_offset`) or in the future (`as_of_in_future`), and a caseload period over 92
days (`period_too_long`) or that ends before it starts (`since_after_until`).

## Adding a line or a report

- Start from `Records`; never query determinations in a report.
- Give it its own definitions, with the citation and a `version`. A changed definition is a new
  version.
- Legal limits come from `api/params/`. A form's own bands belong to its module.
- Add it to `test_no_report_counts_a_demo_decision`.
