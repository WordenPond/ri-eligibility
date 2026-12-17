# The notice of a Medicaid decision (MSP, EAD, LTSS)

Issue #44. Code: `api/app/notices/medicaid.py` (writes the notice), `api/app/notices/writing.py`
(shared with SNAP), `api/app/services/notices.py`, `api/app/services/medicaid_changes.py` (what a
later decision changes, and from when). The words: `api/notices/medicaid/v1.yaml`. Tests:
`api/tests/test_medicaid_notices.py`, the notice tests in `api/tests/test_msp_applications.py`,
`test_ead_applications.py` and `test_ltss_applications.py`, and the samples
`api/tests/fixtures/notices/medicaid-*.txt`.

A decision on a [Medicare Savings Program](msp-application.md), [EAD](ead-application.md) or
[LTSS](ltss-application.md) application that passed or failed has a notice in English or Spanish:
an approval, a denial, or, when it reduces or ends coverage a person already has on the same
application, a `reduction` or a `termination` (below). It works like the
[SNAP notice](snap-notice.md): the same endpoint
(`GET /v1/determinations/{id}/notice?language=en|es`), the same response, the same disclaimers, and
the same record that it was given (`POST /v1/determinations/{id}/notice/given`). It is written from
the determination each time, and always comes out the same.

## When there is none

As for SNAP (`parameters_not_reviewed`, `parameters_missing`, `name_missing`), `not_decided`
(the outcome is `unknown` or `pending_verification`), and `decided_again` (a later decision on the
application was made after this one; give its notice instead).

## A decision that reduces or ends coverage

Issue #44. Code: `api/app/services/medicaid_changes.py` (`MedicaidChanges`), wired into
`api/app/services/notices.py`. **Nothing gets worse until the household was told in time**, as for
SNAP ([snap-changes.md](snap-changes.md)), but the mechanism is simpler: an MSP, EAD or LTSS
decision never reduces a household's allotment the way SNAP's does; it only ever changes which
*group* covers a person for a month, or whether any group does at all.

**What "worse" means**, read from an already-decided determination's own outcome and conclusions,
never re-derived:

- **MSP** has four groups, ranked least to most generous: QDWI, QI, SLMB, QMB
  (`ssi_eligibility.RANKS`). A later decision is worse if it finds a lower-ranked group than what
  stands, or no group at all (a failure).
- **EAD and LTSS** have one group each, so "worse" can only mean a failure where a pass stood
  before: losing Medicaid eligibility entirely, a medically needy spend-down no longer met, losing
  the level of care LTSS needs, or entering a transfer penalty. Which reason code it is does not
  matter here; only that the group the decision gives (`ead`, `ltss`, or none) is less than what
  stood.

This reads the group and the outcome the rules already decided (`MspApplicationService.group`,
`conclusions(row)`); it derives no eligibility rule of its own. If a later decision gives the same
group, or a better one, `ssi_eligibility.grant` already takes effect by itself: nothing here
applies.

**From when it takes effect**: `medicaid.adverse_action_days` (15) after the day of the decision,
the first of the month after that, as for SNAP's own notice period. Giving the notice later than
that leaves too little of the required lead time and is refused with `422`
(`NoticeService.record_given`); deciding again makes a notice with a later date. Once given in
time, `MedicaidChanges.take_effect` ends what an earlier decision on the application gave from that
day (`DeterminationService.end`) and, for a reduction, grants the lesser group into the gap this
opens (`ssi_eligibility.SsiEligibility.grant`, the same way a first approval is granted).

**The notice of one decision never changes.** `MedicaidChanges.baseline` reads what stood for the
person, program and month as of the moment the new decision was made (bitemporally, by
`created_at`), never today's live segments: a later decision's own notice may since have taken
effect and changed what is on record, but that must not change what an earlier decision's own
notice already said.

**The last day to ask for a hearing and keep coverage until there is a decision**: 42 CFR
431.206(b)(4), 431.210(e), 431.211 and 431.230; 210-RICR-10-05-2 sections 2.1.4(29), 2.2.2(A)(1).
The notice states this right (`hearing.continue`), but **does not enforce it**: there is nowhere
yet to record that a household asked for a hearing (#47). Once that exists, it can stop
`take_effect` the same way a notice recorded too late already does. Until then, "coverage kept
during a hearing" is a true statement in the notice, not an enforced mechanism.

**Rhode Island's advance-notice period** (210-RICR-10-05-2 section 2.2.2(C), table row (f)) reads
"10 days beginning on the fifth day after the date on the notice of intended action." The
regulation never states a single total day-count, and reasonable people could read the two spans as
either 14 or 15 days depending on whether the shared boundary day is counted once or twice. This is
read as two periods stacked back to back, both counted inclusively: 15 calendar days from the date
of the notice to the earliest day a reduction or termination may take effect
(`medicaid.adverse_action_days`, whose own notes restate this). **This is the user's documented
decision to use the longer reading, not a figure the regulation states outright**, and a reviewer
should confirm it or find a source stating the total directly.

**The 8 exceptions to advance notice (42 CFR 431.213) and the fraud-shortened notice (431.214)**
are not detected by anything in this system: every reduction or termination notice states the
general 15-day rule, even in a case the regulations would let be shortened. A future change that
can detect one of their triggers (for example, a signed statement that someone has moved out of
state) could shorten the notice period for that case specifically.

## What it says

| Section | Approval | Denial | Reduction | Termination | Content | Source |
|---|---|---|---|---|---|---|
| `decision` | Yes | Yes | Yes | Yes | Who qualifies for which program and from when, or the month denied; for a reduction or termination, what it was and what it becomes (or that it ends), and the day named outright | 42 CFR 435.917(b)(1)(i), 431.210(a), 431.210(e), 431.211 |
| `coverage` | Yes | | Yes | | What the program pays for, and how to learn more | 435.917(b)(1)(iv); 210-RICR-40-05-1 §1.7.2, §1.6.2; 50-00-1 |
| `share` | LTSS | | LTSS | | What the person pays toward their care each month, or that they pay nothing | 210-RICR-50-00-8 |
| `figures` | If any | If any | If any | If any | Countable income, the EAD income limit, and the end of a penalty period | |
| `reasons` | | Yes | | Yes | Each reason code with the rules it rests on | 431.210(b), (c) |
| `reporting` | Yes | | Yes | | Report changes within `medicaid.report_within_days` (10) days | 210-RICR-40-00-2 §2.7(A)(2); 435.917(b)(1)(ii) |
| `renewal` | Yes, not for a single month | | Yes, not for a single month | | The review is due before `period_end` | 40-00-2 §2.9.2(A); 50-00-4 §4.11(A) |
| `next` | | Yes | | Yes | That they can apply again | 435.906 |
| `hearing` | Yes | Yes | Yes | Yes | The right to a fair hearing, the last day to ask, how, representation, and, for a reduction or termination, the advance-notice period and the right to keep coverage during a hearing | 431.206(b), 431.221(d), 435.917(b)(1)(iv)(D), 431.206(b)(4), 431.210(e), 431.211, 431.230; 210-RICR-10-05-2 §§2.1.4(29), 2.2.1, 2.2.2 |
| `help` | Yes | Yes | Yes | Yes | Whom to call | |

**The last day to ask for a hearing** is thirty days, beginning five days after the notice is
mailed (`medicaid.hearing_days`; 210-RICR-10-05-2 §2.2.1(A)(9)). The notice says so, and gives the
day that is if it was mailed on its date: the day of the decision plus 35 days.

Everything else is read as for SNAP: the outcome, reasons and values from the determination, the
figures as they were held when it was decided, names on the day of the decision, the wording in
force that day, and whom to call as set today.

## The words

`api/notices/medicaid/v1.yaml`, English and Spanish side by side, `provenance: llm-draft`. Every
reason code that the `msp.*`, `abd.*` and `ltss.*` rules declare has a text, and a test fails if a
rule gets a new one without it. The samples (`python -m tests.notice_samples`) show thirteen
made-up decisions in each language, including a reduction and a termination for MSP. QI and QDWI
can't come from an application yet, so their words are in no sample.

## Interpretations to confirm

| Question | What the notice says | Sources |
|---|---|---|
| From when is the hearing deadline counted on a notice that is written on demand? | The rule, and the day that comes to if the notice was mailed on its date | 210-RICR-10-05-2 §2.2.1(A)(9) counts from five days after mailing; when it was mailed is recorded only when the notice is recorded as given |
| Does the effective date in 10-05-2 hold? | 01/04/2022, a periodic refile, read from the page's summary | To confirm on the page |
| Is the advance-notice period 14 or 15 days? | 15, the longer reading, by the user's documented decision | 210-RICR-10-05-2 §2.2.2(C) row (f) never states the total outright; see `medicaid.adverse_action_days` |

## Review

Nobody has reviewed this wording: it is `provenance: llm-draft`, and every notice says so. There is
no Medicaid counterpart of [snap-review.md](snap-review.md) yet. Until there is, a reviewer should:

1. Read `api/notices/medicaid/v1.yaml` against its citations, and the samples
   `api/tests/fixtures/notices/medicaid-*.txt` in both languages.
2. Check the three figures, `medicaid.hearing_days`, `medicaid.report_within_days` and
   `medicaid.adverse_action_days`, against their sources, including the 14-vs-15-day reading the
   last one documents.
3. When satisfied, set `provenance: reviewed` and `approved_by` in the wording file and the
   figures, as for SNAP ([docs/review/README.md](../review/README.md)).

## Not covered yet

- **A notice of what is missing** while an application is pending, as SNAP has (#159's Medicaid
  counterpart).
- **Other bases of eligibility** (435.917(c)) once MAGI is decided (#42).
- **Continued coverage during a hearing, enforced**: the notice states the right, but nothing
  records that a household asked for one yet (#47). See above.
- **The 8 exceptions to advance notice and the fraud-shortened notice** (42 CFR 431.213, 431.214):
  nothing detects their triggers. See above.
