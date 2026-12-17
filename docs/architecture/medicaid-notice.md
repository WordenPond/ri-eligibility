# The notice of a Medicaid decision (MSP, EAD, LTSS)

Issue #44. Code: `api/app/notices/medicaid.py` (writes the notice), `api/app/notices/writing.py`
(shared with SNAP), `api/app/services/notices.py`. The words: `api/notices/medicaid/v1.yaml`.
Tests: `api/tests/test_medicaid_notices.py`, the notice tests in `api/tests/test_msp_applications.py`,
and the samples `api/tests/fixtures/notices/medicaid-*.txt`.

A decision on a [Medicare Savings Program](msp-application.md), [EAD](ead-application.md) or
[LTSS](ltss-application.md) application that passed or failed has a notice in English or Spanish:
an approval or a denial. It works like the [SNAP notice](snap-notice.md): the same endpoint
(`GET /v1/determinations/{id}/notice?language=en|es`), the same response, the same disclaimers, and
the same record that it was given (`POST /v1/determinations/{id}/notice/given`). It is written from
the determination each time, and always comes out the same.

## When there is none

As for SNAP (`parameters_not_reviewed`, `parameters_missing`, `name_missing`), and:

| `type` | Meaning |
|---|---|
| `not_decided` | The outcome is `unknown` or `pending_verification` |
| `would_end_coverage` | The decision fails for a month that an earlier decision on the same application covers. Coverage isn't reduced or ended before the person is told ten days ahead (42 CFR 431.211), and that notice isn't written yet, so the decision changes nothing ([msp-application.md](msp-application.md#eligibility)) |

## What it says

| Section | Approval | Denial | Content | Source |
|---|---|---|---|---|
| `decision` | Yes | Yes | Who qualifies for which program, from which month through which, or for the one month before the application; or the month denied. The date of the application | 42 CFR 435.917(b)(1)(i), 431.210(a) |
| `coverage` | Yes | | What the program pays for, and how to learn more | 435.917(b)(1)(iv); 210-RICR-40-05-1 §1.7.2, §1.6.2; 50-00-1 |
| `share` | LTSS | | What the person pays toward their care each month, or that they pay nothing, and medical bills carried to the next month. Left for another notice while the [share is open](ltss-application.md) | 210-RICR-50-00-8 |
| `figures` | If any | If any | Countable income, the EAD income limit, and the end of a penalty period | |
| `reasons` | | Yes | Each reason code with the rules it rests on | 431.210(b), (c) |
| `reporting` | Yes | | Report changes within `medicaid.report_within_days` (10) days | 210-RICR-40-00-2 §2.7(A)(2); 435.917(b)(1)(ii) |
| `renewal` | Yes, not for a single month | | The review is due before `period_end` | 40-00-2 §2.9.2(A); 50-00-4 §4.11(A) |
| `next` | | Yes | That they can apply again | 435.906 |
| `hearing` | Yes | Yes | The right to a fair hearing, the last day to ask, how, and representation. An approval adds the right to appeal the program or coverage approved | 431.206(b), 431.221(d), 435.917(b)(1)(iv)(D); 210-RICR-10-05-2 §2.2.1 |
| `help` | Yes | Yes | Whom to call | |

**The last day to ask for a hearing** is thirty days, beginning five days after the notice is
mailed (`medicaid.hearing_days`; 210-RICR-10-05-2 §2.2.1(A)(9)). The notice says so, and gives the
day that is if it was mailed on its date: the day of the decision plus 35 days.

Everything else is read as for SNAP: the outcome, reasons and values from the determination, the
figures as they were held when it was decided, names on the day of the decision, the wording in
force that day, and whom to call as set today.

## The words

`api/notices/medicaid/v1.yaml`, English and Spanish side by side, `provenance: llm-draft`. Every
reason code that the `msp.*`, `abd.*` and `ltss.*` rules declare has a text, and a test fails if a
rule gets a new one without it. The samples (`python -m tests.notice_samples`) show eleven made-up
decisions in each language. QI and QDWI can't come from an application yet, so their words are in
no sample.

## Interpretations to confirm

| Question | What the notice says | Sources |
|---|---|---|
| From when is the hearing deadline counted on a notice that is written on demand? | The rule, and the day that comes to if the notice was mailed on its date | 210-RICR-10-05-2 §2.2.1(A)(9) counts from five days after mailing; when it was mailed is recorded only when the notice is recorded as given |
| Does the effective date in 10-05-2 hold? | 01/04/2022, a periodic refile, read from the page's summary | To confirm on the page |

## Review

Nobody has reviewed this wording: it is `provenance: llm-draft`, and every notice says so. There is
no Medicaid counterpart of [snap-review.md](snap-review.md) yet. Until there is, a reviewer should:

1. Read `api/notices/medicaid/v1.yaml` against its citations, and the samples
   `api/tests/fixtures/notices/medicaid-*.txt` in both languages.
2. Check the two figures, `medicaid.hearing_days` and `medicaid.report_within_days`, against their
   sources.
3. When satisfied, set `provenance: reviewed` and `approved_by` in the wording file and the
   figures, as for SNAP ([docs/review/README.md](../review/README.md)).


- **A decision that reduces or ends coverage** (`would_end_coverage`): the notice of adverse action,
  ten days ahead, with the right to keep coverage while a hearing is pending, and coverage that
  changes only once it is given (42 CFR 431.210(e), 431.211; 210-RICR-10-05-2 §2.2.2).
  Rhode Island's advance-notice period for Medicaid is "10 days beginning on the fifth day after the
  date on the notice of intended action" (210-RICR-10-05-2 §2.2.2(C), row (f)), read as at least
  15 days after the date of the notice, longer than the federal 10. A first wording of it, and of
  keeping coverage during a hearing, came with #246 and is in the history of this file's wording.
- **A notice of what is missing** while an application is pending.
- **Other bases of eligibility** (435.917(c)) once MAGI is decided (#42).
