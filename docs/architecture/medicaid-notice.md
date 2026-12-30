# The notice of a Medicaid decision (MSP, EAD, LTSS, MAGI)

Issue #44. Code: `api/app/notices/medicaid.py` (writes the notice), `api/app/notices/writing.py`
(shared with SNAP), `api/app/services/notices.py`, `api/app/services/medicaid_changes.py` (what a
later decision changes, and from when). The words: `api/notices/medicaid/v1.yaml`. Tests:
`api/tests/test_medicaid_notices.py`, the notice tests in `api/tests/test_msp_applications.py`,
`test_ead_applications.py`, `test_ltss_applications.py` and `test_magi_applications.py`, and the
samples
`api/tests/fixtures/notices/medicaid-*.txt`.

A decision on a [Medicare Savings Program](msp-application.md), [EAD](ead-application.md),
[LTSS](ltss-application.md) or [MAGI](magi-application.md) application that passed or failed has
a notice in English or Spanish:
an approval, a denial, or, when it reduces or ends coverage a person already has on the same
application, a `reduction` or a `termination` (below). It works like the
[SNAP notice](snap-notice.md): the same endpoint
(`GET /v1/determinations/{id}/notice?language=en|es`), the same response, the same disclaimers, and
the same record that it was given (`POST /v1/determinations/{id}/notice/given`). It is written from
the determination each time, and always comes out the same.

## When there is none

As for SNAP (`parameters_not_reviewed`, `parameters_missing`, `name_missing`), `not_decided`
(the outcome is `unknown` or `pending_verification`, unless it is a MAGI decision that asks for
community engagement, below, or a renewal that asks for a renewal form, [renewal.md](renewal.md)),
and `decided_again` (a later decision on the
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
- **MAGI** has five coverage groups, and every one gives full Medicaid (`RANKS` ranks none above
  another). A later decision in another MAGI group takes nothing away and is not an action
  (42 CFR 431.201); only a failure where a pass stood is worse: a termination. The group is the
  decision's `coverage_group` conclusion.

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

**Copies for authorized representatives** (#42): a representative who may receive notices gets a
copy of each one, addressed to them, given and recorded on its own; the change waits until the
household and every such copy were given it in time
([authorized-representatives.md](authorized-representatives.md#copies-of-notices)).

**The notice of one decision never changes.** `MedicaidChanges.baseline` reads what stood for the
person, program and month as of the moment the new decision was made (bitemporally, by
`created_at`), never today's live segments: a later decision's own notice may since have taken
effect and changed what is on record, but that must not change what an earlier decision's own
notice already said.

**The last day to ask for a hearing and keep coverage until there is a decision**: 42 CFR
431.206(b)(4), 431.210(e), 431.211 and 431.230; 210-RICR-10-05-2 sections 2.1.4(29), 2.2.2(A)(1).
The notice states this right (`hearing.continue`), and it is now enforced the same way a notice
recorded too late already is: `MedicaidChanges.take_effect` does nothing while
`HearingService.pending_continuation` finds a timely hearing request, with continuation elected
and not yet decided against the household ([appeals.md](appeals.md), #47).

**Rhode Island's advance-notice period** (210-RICR-10-05-2 section 2.2.2(C), table row (f)) reads
"10 days beginning on the fifth day after the date on the notice of intended action." The
regulation never states a single total day-count, and reasonable people could read the two spans as
either 14 or 15 days depending on whether the shared boundary day is counted once or twice. This is
read as two periods stacked back to back, both counted inclusively: 15 calendar days from the date
of the notice to the earliest day a reduction or termination may take effect
(`medicaid.adverse_action_days`, whose own notes restate this). **This is the user's documented
decision to use the longer reading, not a figure the regulation states outright**, and a reviewer
should confirm it or find a source stating the total directly.

**The exceptions to advance notice (42 CFR 431.213) and the fraud-shortened notice (431.214)**:
only the first is detected, a confirmed death (431.213(a), [death.md](death.md)). A termination
that fails for `MEDICAID-DECEASED` takes effect from the month decided, whenever its notice is
given, and never refuses a notice as given too late. Its notice says neither when the change
could start nor that coverage goes on during a hearing: 431.230(a) continues coverage only after
an advance notice. Sample: `medicaid-msp-deceased`. Every other reduction or termination notice
states the general 15-day rule, even in a case the regulations would let be shortened.

## What it says

| Section | Approval | Denial | Reduction | Termination | Content | Source |
|---|---|---|---|---|---|---|
| `decision` | Yes | Yes | Yes | Yes | Who qualifies for which program and from when, or the month denied; for a reduction or termination, what it was and what it becomes (or that it ends), and the day named outright | 42 CFR 435.917(b)(1)(i), 431.210(a), 431.210(e), 431.211 |
| `coverage` | Yes | | Yes | | What the program pays for, and how to learn more; for a child placed in MAGI's children's group, how many months of continuous eligibility from the month decided (`continuous_eligibility_months`), not on a reduction | 435.917(b)(1)(iv); 210-RICR-40-05-1 §1.7.2, §1.6.2; 50-00-1; MAGI: 30-00-3 §3.1.8(B), §3.2.1; 30-00-5 §5.13(C); SSA 1902(e)(12) |
| `share` | LTSS | | LTSS | | What the person pays toward their care each month, or that they pay nothing | 210-RICR-50-00-8 |
| `figures` | If any | If any | If any | If any | Countable income, the EAD income limit, and the end of a penalty period. MAGI: the household's monthly income, its size and that income as a share of the poverty level, read from the trace; the tax family's income and size instead when it decided (`tax_family_fallback`); on a denial only when income decided it (`MAGI-INCOME-OVER`) | MAGI: 435.603(b), (d), (i) |
| `reasons` | | Yes | | Yes | Each reason code with the rules it rests on | 431.210(b), (c) |
| `reporting` | Yes | | Yes | | Report changes within `medicaid.report_within_days` (10) days; MAGI within `magi.report_within_days` (10) | 210-RICR-40-00-2 §2.7(A)(2); 435.917(b)(1)(ii); MAGI: 30-00-3 §3.2.3(A)(2) |
| `renewal` | Yes, not for a single month | | Yes, not for a single month | | The review is due before `period_end` | 40-00-2 §2.9.2(A); 50-00-4 §4.11(A); MAGI: 30-00-3 §3.2.2(A); 435.916(a)(1); SSA 1902(e)(14)(L) |
| `other_bases` | MAGI | MAGI | MAGI | MAGI | The other bases of eligibility (elders and adults with disabilities, long-term care, Medicare Savings Programs, medically needy), what they give, and how to ask for a decision on them | 435.917(c) |
| `next` | | Yes | | Yes | That they can apply again; MAGI also points to HealthSource RI for other coverage | 435.906; MAGI: 30-00-3 §3.1.8(A); 435.1200(e)(1) |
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
reason code that the `msp.*`, `abd.*`, `ltss.*` and `magi.*` rules declare has a text, and a test
fails if a rule gets a new one without it. The samples (`python -m tests.notice_samples`) show
twenty-three made-up decisions in each language: a reduction and a termination for MSP, a
termination for MAGI, and an approval in each MAGI coverage group. QI and QDWI can't come from an
application yet, so their words are in no sample; nor are those of `magi.retroactive_month`, which
no application uses yet.

### MAGI

A MAGI notice names the coverage group it found (`program.magi_<group>`; just "Medicaid" on a
denial, which found none). Two things in it are readings to confirm:

- **Other bases of eligibility (42 CFR 435.917(c))** is required "whenever an approval, denial, or
  termination of eligibility is based on an applicant's or beneficiary's having household income at
  or below the applicable modified adjusted gross income standard". One reading limits it to
  decisions that turned on the income standard; the other covers every MAGI decision, since the
  coverage groups are all defined by it. Every MAGI notice has it: the reading that favors the
  applicant, who learns of EAD, long-term care, the Medicare Savings Programs and medically needy
  coverage either way.
- **Other coverage after a denial or termination**: 42 CFR 435.1200(e)(1) has the agency assess
  someone found ineligible for other insurance affordability programs and transfer their account.
  Nothing here does that, so the notice only points to HealthSource RI (210-RICR-30-00-3
  §3.1.8(A)) and never says an account was sent.

### Community engagement

From 2027 a MAGI notice says what was found about community engagement (42 CFR 435.556(d)):
excluded, shown for which months, not assessed until renewal, or not shown and held harmless
through June 30, 2027 ([community-engagement.md](community-engagement.md)). A decision that asks
for it (`community_engagement_asked`) has a notice of noncompliance with everything 435.558(c) asks
for: the months, the day to answer by (the notice's date, 5 days for receipt and 30 to answer, or
the day already set by the first notice for the same months), how to show it or an exception or an
exclusion, how to send it, what follows for Medicaid and premium tax credits (Social Security Act
1902(xx)(7)(B)), how to apply again, and the hardships Rhode Island offers, from
`magi.community_engagement.hardship_events`. For an application that waits it is a notice of kind
`pending`, given on the day it is dated as SNAP's is; for someone covered, part of their renewal's
approval, with "Your Medicaid continues". A denial or termination for it (`MAGI-CE-NOT-MET`,
`MAGI-CE-NOT-ANSWERED`, or `MAGI-CE-NOT-SHOWN` for a month before July 2027) says which it was and
lists the months looked at. Recording the notice as given starts the days to answer.

### Renewal

A decision on the month a period ends that what is on record doesn't decide has a notice of kind
`renewal`: the renewal form (42 CFR 435.916(a)(3)(i)), with what was used the last time, what is
needed, and 30 days from its date (`medicaid.renewal_response_days`). Decided after them with what
it asked for still missing, the renewal fails for `MEDICAID-RENEWAL-NOT-ANSWERED`; its termination
notice gives the day, 90 days after the coverage ends (`medicaid.reconsideration_days`), by which
the form can still be sent without a new application. A MAGI renewal can also ask to show community
engagement: the form then says everything the notice of noncompliance says, because giving it starts
the days to answer both. See [renewal.md](renewal.md).

## Interpretations to confirm

| Question | What the notice says | Sources |
|---|---|---|
| From when is the hearing deadline counted on a notice that is written on demand? | The rule, and the day that comes to if the notice was mailed on its date | 210-RICR-10-05-2 §2.2.1(A)(9) counts from five days after mailing; when it was mailed is recorded only when the notice is recorded as given |
| Does the effective date in 10-05-2 hold? | 01/04/2022, a periodic refile, read from the page's summary | To confirm on the page |
| Does 435.917(c) reach every MAGI notice? | Yes: every MAGI notice says what other bases there are and how to ask | 435.917(c), the reading that favors the applicant (above) |
| Which version of 210-RICR-30-00-3 set MAGI's 10 days to report? | 10 days from 08/28/2025, the only version read | 30-00-3 §3.2.3(A)(2); earlier versions not on record |
| Is the advance-notice period 14 or 15 days? | 15, the longer reading, by the user's documented decision | 210-RICR-10-05-2 §2.2.2(C) row (f) never states the total outright; see `medicaid.adverse_action_days` |

## Review

Nobody has reviewed this wording: it is `provenance: llm-draft`, and every notice says so. There is
no Medicaid counterpart of [snap-review.md](snap-review.md) yet. Until there is, a reviewer should:

1. Read `api/notices/medicaid/v1.yaml` against its citations, and the samples
   `api/tests/fixtures/notices/medicaid-*.txt` in both languages.
2. Check the four figures, `medicaid.hearing_days`, `medicaid.report_within_days`,
   `magi.report_within_days` and `medicaid.adverse_action_days`, against their sources, including
   the 14-vs-15-day reading the last one documents.
3. When satisfied, set `provenance: reviewed` and `approved_by` in the wording file and the
   figures, as for SNAP ([docs/review/README.md](../review/README.md)).

## Not covered yet

- **A notice of what is missing** while an application is pending, as SNAP has (#159's Medicaid
  counterpart), except the notice of noncompliance with community engagement (above).
- **MAGI's own notice of benefits** (435.917(b)(1)(iv)(A), (B)): how the alternative benefit plan
  of the adult group differs from the standard plan, and any premiums or cost sharing. The notice
  says to call to learn what is covered and what may have to be paid.
- **The hearing decision notice to the household** (42 CFR 431.244(f)): only the internal record
  of the decision exists ([appeals.md](appeals.md), #47).
- **The other exceptions to advance notice and the fraud-shortened notice** (42 CFR
  431.213(b)-(h), 431.214): nothing detects their triggers. See above.
