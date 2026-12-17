# The shared Medicaid notice framework

Issue #44 (the "Medicaid and MSP: shared ground" checklist). Code:
`api/app/notices/medicaid.py` (writes the notice), `api/app/services/notices.py` (dispatches to
it), `api/app/routes/determinations.py` (the endpoint, unchanged). The words:
`api/notices/medicaid/v1.yaml`. Tests: `api/tests/test_medicaid_notice.py`.

A worker can read the notice of an MSP, [EAD](ead-application.md) or
[LTSS](ltss-application.md) [determination](determinations.md) in English or Spanish, through the
same endpoint SNAP uses: `GET /v1/determinations/{determination_id}/notice?language=en` (or
`es`). It writes what 42 CFR 431.206, 431.210 and 431.211, and 210-RICR-10-05-2, ask every
Medicaid notice to say: what was decided, why (when denied), the right to a fair hearing, and the
advance notice of an adverse action. It does not yet say what SNAP's notice says for its own
program: amounts, what was counted, a calculation. That is separate, per-program wording, still to
be written for MSP, EAD and LTSS (#44's own checklist has it as later boxes).

**It is not an official notice**, exactly like SNAP's: made up, independent, gives or takes away
nothing. [DEMO MODE](demo-mode.md) and the `draft` wording state work the same way.

## Why one framework for three programs

MSP, EAD and LTSS applications are all decided by the same generic
[`Determination`](determinations.md) model SNAP uses — the same row shape, the same
`eligibility_segment` table, the same `conclusions()` helper
(`determinations.md` lines 5-8). And the fair-hearing and advance-notice rules a Medicaid notice
has to state are not specific to any one of them: they come from 42 CFR Part 431 (federal) and
210-RICR-10-05-2 (Rhode Island, EOHHS-wide — it covers DHS, RIDOH, BHDDH and DCYF as well as
Medicaid, the same role 218-RICR-20-00-1 plays for SNAP alone). So one wording file
(`api/notices/medicaid/`) and one writer (`MedicaidNotice`) serve every program decided this way,
the same way SNAP's own notice serves every SNAP decision.

## What it says

| Section | Approval | Denial | Content |
|---|---|---|---|
| `decision` | Yes | Yes | That the application was approved or denied, and the date applied (42 CFR 431.210(a)) |
| `reasons` | | Yes | Each reason code on the determination. If the wording file has a statement for it (none does yet), that statement. Otherwise the code itself, named plainly as not yet written up, with the citation the determination's own rule rests on (431.210(b), (c)) |
| `hearing` | Yes | Yes | The right to a fair hearing and to ask that it be expedited, how to ask, the right to self-represent or use a representative, free legal help (431.206(b)). For a denial: that Medicaid continues if a hearing is asked for before the change takes effect (431.206(b)(4), 431.210(e), 431.230), and the advance notice period itself |
| `help` | Yes | Yes | Whom to call |

There is no `pending` notice here (SNAP's "application not decided yet" notice, #159): this
framework only writes for a determination that has already passed or failed. A determination with
any other outcome (`unknown`, `pending_verification`) has no notice under it yet.

## The advance notice period: 10 days, or 15?

**42 CFR 431.211** asks for at least 10 days between the notice and the date of action.
**210-RICR-10-05-2 §2.2.2(C)**, row (f) (Medicaid), states Rhode Island's own advance notice
period as *"10 days beginning on the fifth day after the date on the notice of intended
action."* Read as it is written, that is two periods end to end: a 5-day allowance (for mail and
receipt) before the 10-day notice period itself begins to run. So the change does not take effect
until at least **15 calendar days** after the date on the notice — longer than the federal
minimum, which Rhode Island's rule may do. The notice states this plainly (`advance_notice.period`
in the wording file) and names the 15th day by date, so a reader never has to do the arithmetic.

**Not implemented:** the 8 exceptions to advance notice in 42 CFR 431.213 (death, a household's own
signed statement, institutionalization, and so on, under which a notice can go out no later than
the date of action itself), and the fraud exception of 431.214 (which only shortens the notice to
5 days, never eliminates it). Nothing in this system detects any of those triggers today, so every
notice this framework writes states the general 15-day rule. A docstring in
`api/app/notices/medicaid.py` says this; it is not silently wrong, only incomplete.

## A denial reason with no wording yet

SNAP's notice has a statement in `reasons{}` for every one of its 17 reason codes (a test fails if
a rule gets a new one without it, `snap-notice.md`). This framework's wording file has **no**
per-reason statements yet for MSP (`MSP-NO-MEDICARE`, `MSP-INCOME-OVER`, `MSP-OTHER-MEDICAID`,
`MSP-NOT-THIS-MONTH`, `MSP-QI-CLOSED`, or Part D Extra Help's `LIS-NO-MEDICARE`,
`LIS-INCOME-OVER`), EAD (`EAD-NOT-AGED-BLIND-DISABLED`, `EAD-RECEIVES-SSI`, `EAD-INCOME-OVER`,
`EAD-NOT-THIS-MONTH`, shared `ABD-RES-OVER`, `MN-SPENDDOWN-NOT-MET`) or LTSS
(`LTSS-NO-LEVEL-OF-CARE`, `LTSS-NOT-THIS-MONTH`, `LTSS-IN-PENALTY`, `LTSS-INCOME-OVER`,
`LTSS-TRANSFER-PENALTY`). Writing that wording, with the figures each reason needs, is separate,
future work.

Until then, `MedicaidNotice._reason_passage` degrades deliberately rather than failing or hiding
the gap: it names the reason code itself, says plainly that nobody has written the plain-language
explanation yet, and cites the specific regulation the determination's own rule rests on (its
`RuleDef.citation`, found by `rule_id` and `rule_version`) — satisfying 431.210(c)'s "specific
regulations supporting the action" even before the plain-language text exists. A worker or
household is never left thinking a denial has no reason, only that the wording for it is still
owed.

LTSS's patient-share rule (`ltss.patient_share`) never fails or denies — it only computes an
amount beside an otherwise-passing decision — so it never reaches `_reason_passage` and needs no
treatment here; an amount-statement notice for it is part of LTSS's own future wording, not this
framework.

## Where its facts come from

| What | From |
|---|---|
| The decision and its date | `row.outcome`, `row.dates["application_date"]` |
| The reason codes | `row.reason_codes` |
| The addressee's name | The legal name on the day of the decision, as known when its evidence was read — the same `EvidenceReader`/`PersonService` path SNAP's notice uses |
| The words | The wording in force on the day of the decision |
| The date of the notice | The day of the decision in Rhode Island |
| Whom to call | The settings, as they are today |

A determination that used federal tax information has no notice at all, under this framework or
SNAP's (IRS Pub 1075): `NoticeService.notice` raises `uses_federal_tax_information` before it ever
looks at which program decided it.

## Dispatch

`NoticeService.notice` (`api/app/services/notices.py`) now looks at `row.rule_id`: SNAP's own rule
(`snap.eligibility`) gets `SnapNotice`; `msp.application`, `abd.ead_application` or
`ltss.application` get `MedicaidNotice`; anything else still has no notice
(`not_a_snap_decision`, kept as the error code since a test and the API contract already depend on
it — renaming it is left to whoever gives SNAP's own 409 codes a less SNAP-specific name).
`GET /v1/determinations/{id}/notice` needed no change at all: the route already called
`NoticeService(session).notice(row, language)` generically.

**Recording a notice as given** (`POST .../notice/given`, `snap-notice.md`'s `notice_delivery`
table and the 90-day fair-hearing clock it supports) stays SNAP-only for now:
`NoticeService.record_given` still refuses anything but a `snap.eligibility` determination with
`not_a_snap_decision`, even though reading the notice itself (`NoticeService.notice`) no longer
does. Nothing wires `NoticeDelivery` rows, `SnapChanges`-style effective-dating, or an
eligibility-segment grant into MSP, EAD or LTSS yet; building that is separate, future work, not
this PR's shared-framework box.

## Review

**Nobody has reviewed this wording**, exactly like SNAP's: `provenance: llm-draft`, and every
notice says so. Unlike SNAP, there is **no review-checklist document for it yet**
(`snap-review.md` has no Medicaid counterpart). `docs/review/README.md` is itself SNAP-only today
and does not mention this framework.

A full Medicaid review-checklist parallel to `snap-review.md` — one row per figure and golden case
across MSP, EAD and LTSS, hundreds of them once each program's own notice exists — is future work,
out of scope for the shared framework alone. Until it exists, a reviewer of this content should:

1. Read `api/notices/medicaid/v1.yaml` against the citations above.
2. Read `api/app/notices/medicaid.py`, particularly `_reason_passage`'s fallback, against
   431.210(b), (c).
3. Once satisfied, set `provenance: reviewed` and `approved_by` in the YAML file, the same two
   lines SNAP's wording uses (`docs/review/README.md`'s "Recording the results" table).

## Not covered yet

- **Per-program wording** for every MSP, EAD and LTSS reason code, with the figures each needs
  (amounts, limits, what was counted) — separate future checklist boxes under #44.
- **MAGI's notice**, blocked on #42 (MAGI applications aren't decided from evidence yet).
- **The appeals/hearing-request workflow** itself (issue #47) — this framework only states the
  right and the timelines; nothing here lets a household act on it yet.
- **Recording that a Medicaid notice was given**, and anything that depends on that (effective
  dating of a reduction or termination, the 90-day-style fair-hearing clock) — see Dispatch above.
- **A Medicaid review-checklist** at `snap-review.md`'s scale — see Review above.
