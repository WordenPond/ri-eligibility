# The shared Medicaid notice framework

Issue #44 (the "Medicaid and MSP: shared ground" checklist, and its "Medicare Savings Programs
(QMB, SLMB, QI)" box). Code: `api/app/notices/medicaid.py` (writes the notice, and the generic
figure-extraction every program's own dispatch reads from), `api/app/notices/msp.py` (MSP's and
Part D Extra Help's own reason-code figures), `api/app/services/notices.py` (dispatches to it),
`api/app/routes/determinations.py` (the endpoint, unchanged). The words:
`api/notices/medicaid/v1.yaml`. Tests: `api/tests/test_medicaid_notice.py`.

A worker can read the notice of an MSP, [EAD](ead-application.md) or
[LTSS](ltss-application.md) [determination](determinations.md) in English or Spanish, through the
same endpoint SNAP uses: `GET /v1/determinations/{determination_id}/notice?language=en` (or
`es`). It writes what 42 CFR 431.206, 431.210 and 431.211, and 210-RICR-10-05-2, ask every
Medicaid notice to say: what was decided, why (when denied), the right to a fair hearing, and the
advance notice of an adverse action. Reason-by-reason, it also says what SNAP's notice says for
its own program — amounts, what was counted, which limit — for the reason codes that have their
own wording and dispatch written: today, every MSP and Part D Extra Help reason code, and the
shared `ABD-RES-OVER`. EAD's and LTSS's own reason codes (and `MN-SPENDDOWN-NOT-MET`) still
degrade to the generic fallback below; writing their wording and dispatch is separate, future
work under #44's remaining checklist boxes.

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
| `reasons` | | Yes | Each reason code on the determination. If the wording file has a statement for it, that statement, with figures from the determination's own program (`app.notices.msp` today). Otherwise the code itself, named plainly as not yet written up, with the citation the determination's own rule rests on (431.210(b), (c)) |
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

## Per-program figures: the generic walk, and each program's own dispatch

Like SNAP's notice, this framework can read a determination's explanation trace for the amounts
and policy figures a reason needs. Unlike SNAP's fixed, two-branch trace shape (eligibility, or
eligibility postponed for proof), MSP's trace has a variable number of children — one coverage
group's `Criterion` per group (QMB, SLMB, QI, and QDWI when it applies) nested under
`ctx.any_of`, and, when a spouse at home is deemed, a second, parallel "countable income" or
"countable resources" branch for the deemed total next to the applicant's own. A blind,
name-based search over the whole trace (SNAP's `worked_out`) would silently take whichever
branch's `countable_income` or `countable_resources` happened to be inserted first — not
necessarily the one that actually drove the reason the household was denied for.

`MedicaidNotice` handles this with two pieces, both in `api/app/notices/medicaid.py`:

- **`reason_paths(row, code)`**: every path from the top of the trace down to a step whose own
  `reason_code` is `code`, each path never crossing into a sibling branch. A trace can have more
  than one such path — MSP's `any_of` evaluates every coverage group, and more than one group can
  fail the same way (income over its own limit) — so this returns a list, not one path.
- **`path_scope(path)`** / **`reason_scope(row, code)`**: every amount and policy figure the
  steps of one path, or every matching path merged, read or derived, first occurrence wins
  (`path_scope` is what a program's own dispatch calls when it has already picked one path by
  `reason_paths`; `reason_scope` is the convenience form for a code with only one path, or where
  merging every path is safe).

This was verified concretely, not assumed: deciding a real MSP determination with a deemed spouse
and printing its trace (`api/golden/msp/coverage_month.yaml`'s "A spouse's income deemed can put
QI over the limit for two" and "A spouse's resources are deemed for QI and can put the couple
over" cases) showed two `countable_income` and two `countable_resources` values at once — the
applicant's own (QMB's and SLMB's test) and the deemed total (QI's) — confirmed by reading the
dollar amounts side by side. Scoping to the path that reaches the specific reason-coded step,
rather than a flat whole-tree search, is what keeps a notice from stating the wrong income or the
wrong limit; this is checked by `test_msp_income_over_with_a_deemed_spouse_states_the_deemed_figures_not_the_own_ones`
and `test_abd_res_over_with_a_deemed_spouse_states_the_couple_total_and_the_couple_limit` in
`api/tests/test_medicaid_notice.py`, which assert the deemed figures appear and the applicant's
own, different ones do not.

**Where a reason code's own figures live, concretely** (also verified against a printed trace,
not assumed): for a `compare()` step such as "Income below 168% FPL", both sides it compared
(the income and the limit) are its own direct inputs — reading `path[-1]`'s inputs is enough, and
is exactly what `app.notices.msp._income_over` does (reading the whole path's merged scope and
taking the first name ending in `_limit` was tried first and found to be a real bug: an ancestor
step up the path lists every group's limit at once, in an order that does not always put the
limit the reason step actually used first — a case the deemed-spouse income test above catches).
For a reason that rests on a plain, un-wrapped number rather than a named input (the resource
limit `abd.countable_resources` compares against), the figure comes from a parameter table one
step up the same path (`msp.resource_limits` or `lis.resource_limits`, attached to the ancestor
"Resource test under the SSI method" step), keyed by `standard` and whether the people on that
step's own `people`/`not_applying` inputs add up to a couple — both read from the same, single
path, never a sibling's.

**Choosing a path when more than one group failed the same way** (`app.notices.msp._chosen_path`,
`PRIORITY`): a group that deems a spouse's income or resources (QI, then QDWI) is preferred over
one that does not (QMB, then SLMB), because a deeming group's total is never less than a
non-deeming group's — so its figures are never understated — falling back to whichever path
`reason_paths` found first when no deeming group is among them (every path in that case reports
the same, undeemed figures, so which one is picked makes no difference, verified by
`test_msp_income_over_states_the_income_and_the_limit_it_failed`, whose fixture has no spouse at
all).

`app/notices/msp.py` turns a chosen path's scope into the placeholder details `MSP-NO-MEDICARE`,
`MSP-INCOME-OVER`, `MSP-OTHER-MEDICAID`, `MSP-NOT-THIS-MONTH`, `MSP-QI-CLOSED`, `LIS-NO-MEDICARE`,
`LIS-INCOME-OVER` and the shared `ABD-RES-OVER` need, then registers itself in
`app.notices.medicaid.DISPATCH` by `rule_id` (imported once, as a side effect, from
`app.services.notices`). EAD and LTSS can add their own `app/notices/<program>.py` the same way,
with their own reason codes and figures, without changing `MedicaidNotice` or this module — the
whole point of keeping the dispatch apart from the shared class.

**`MSP-OTHER-MEDICAID` cannot be produced by a real application today.** `MspApplicationFacts`
(`POST /v1/msp/applications`'s own input model) has no field for "otherwise eligible for full
Medicaid" — only `msp.coverage_group`'s own rule interface (`MspFacts.otherwise_eligible_for_medicaid`)
has one, so it is always `None` through the application endpoint, and `None` makes the QI and
QDWI branches `unknown` rather than `fail`. This is a gap in the application layer, not this
notice box, and is out of this PR's scope (no rule or application-layer change). The wording and
dispatch for `MSP-OTHER-MEDICAID` are written and tested anyway, directly against
`msp.coverage_group`'s own trace (`test_msp_other_medicaid_names_the_rule_without_a_figure`), so
the day the application layer is given the field, the notice needs no further work.

**Part D Extra Help (`lis.full_subsidy`) has no application endpoint at all.** Nothing calls
`DeterminationService.determine` for it anywhere in the app, so no real, persisted `Determination`
row can ever carry `rule_id == "lis.full_subsidy"`, and `NoticeService` never dispatches to it
(`MEDICAID_RULE_IDS` only has `msp.application`, `abd.ead_application` and `ltss.application`).
`LIS-NO-MEDICARE` and `LIS-INCOME-OVER`'s wording and dispatch (`app.notices.msp.lis`, registered
in `DISPATCH` regardless) are written and tested by building a `Determination` directly from
`lis_full_subsidy`'s own trace, in memory, never persisted or routed through `NoticeService` —
the same technique the shared framework's own approval-branch test already used before this PR.
Building the application endpoint itself is separate, future work.

**`MSP-QI-CLOSED` has no golden-case or dated-parameter test coverage**, by deliberate choice, not
an oversight. The only real-world trigger is `api/params/msp/qi_enrollment_open.yaml`'s boolean,
which has only a dated `true` value (Rhode Island has never closed QI enrollment) — there is no
real or past `false` state to build a synthetic case from, and inventing a dated `false` value
purely to exercise the code path would risk being read as a claim about actual state policy. The
wording and citation are written anyway (Social Security Act 1933(g), MACRA section 211,
210-RICR-40-05-1 section 1.7.2(A)(3) — all solid; this is a coverage gap, not a legal one) and
tested directly against the wording file (`test_msp_qi_closed_has_wording_even_with_no_golden_case`),
so a household is never left with the generic fallback if the day comes that Rhode Island does
close enrollment. A future PR that adds a real dated `false` value (because enrollment actually
closes) should add the golden case and notice test at the same time.

## A denial reason with no wording yet

SNAP's notice has a statement in `reasons{}` for every one of its 17 reason codes (a test fails if
a rule gets a new one without it, `snap-notice.md`). This framework's wording file still has **no**
per-reason statements for EAD (`EAD-NOT-AGED-BLIND-DISABLED`, `EAD-RECEIVES-SSI`,
`EAD-INCOME-OVER`, `EAD-NOT-THIS-MONTH`, `MN-SPENDDOWN-NOT-MET`) or LTSS (`LTSS-NO-LEVEL-OF-CARE`,
`LTSS-NOT-THIS-MONTH`, `LTSS-IN-PENALTY`, `LTSS-INCOME-OVER`, `LTSS-TRANSFER-PENALTY`). Writing
that wording and dispatch, with the figures each reason needs, is separate, future work — #44's
own remaining checklist boxes. MSP's and Part D Extra Help's own reason codes, and the shared
`ABD-RES-OVER`, are written (above).

Until EAD and LTSS have their own wording, `MedicaidNotice._reason_passage` degrades deliberately
rather than failing or hiding the gap: it names the reason code itself, says plainly that nobody
has written the plain-language explanation yet, and cites the specific regulation the
determination's own rule rests on (its `RuleDef.citation`, found by `rule_id` and `rule_version`)
— satisfying 431.210(c)'s "specific regulations supporting the action" even before the
plain-language text exists. A worker or household is never left thinking a denial has no reason,
only that the wording for it is still owed.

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

MSP's and Part D Extra Help's new `reasons:` entries in `api/notices/medicaid/v1.yaml` (and the
shared `ABD-RES-OVER`) are **not** on any automated checklist, and adding them trips no test:
`scripts/report/test_review.py`'s `test_every_draft_is_on_the_checklist` reads only
`api/params/snap` and `api/golden/snap` (its `_figures()`/`_cases()` helpers), never
`api/notices/medicaid/v1.yaml` or any MSP/LIS path — confirmed by reading the test, not assumed.
So this content is covered by the same informal, 3-step manual review as before, nothing more:

1. Read `api/notices/medicaid/v1.yaml` against the citations above, MSP's and Extra Help's new
   `reasons:` entries included.
2. Read `api/app/notices/medicaid.py` and `api/app/notices/msp.py`, particularly
   `_reason_passage`'s fallback against 431.210(b), (c), and `app.notices.msp`'s figure dispatch
   against the golden cases it was built from (`api/golden/msp/`, `api/golden/lis/`).
3. Once satisfied, set `provenance: reviewed` and `approved_by` in the YAML file, the same two
   lines SNAP's wording uses (`docs/review/README.md`'s "Recording the results" table).

A full Medicaid review-checklist parallel to `snap-review.md` — one row per figure and golden case
across MSP, EAD and LTSS, hundreds of them once each program's own notice exists — is still future
work, out of scope for this box alone.

## Not covered yet

- **EAD's and LTSS's own per-reason wording** (`EAD-NOT-AGED-BLIND-DISABLED`, `EAD-RECEIVES-SSI`,
  `EAD-INCOME-OVER`, `EAD-NOT-THIS-MONTH`, `MN-SPENDDOWN-NOT-MET`, `LTSS-NO-LEVEL-OF-CARE`,
  `LTSS-NOT-THIS-MONTH`, `LTSS-IN-PENALTY`, `LTSS-INCOME-OVER`, `LTSS-TRANSFER-PENALTY`), with the
  figures each needs — separate future checklist boxes under #44. MSP's, Part D Extra Help's and
  the shared `ABD-RES-OVER`'s are written (above).
- **`MSP-OTHER-MEDICAID` cannot be reached from a real MSP application** (`MspApplicationFacts`
  has no field for it) — a gap in the application layer, not this notice box; wording and a test
  exist against the rule directly (above).
- **Part D Extra Help has no application endpoint** (`lis.full_subsidy` is never called from a
  route or service) — wording and tests exist against the rule directly (above); building the
  endpoint is separate, future work.
- **`MSP-QI-CLOSED` has no golden-case or dated-parameter test coverage**, by deliberate choice
  (above) — the wording exists and is tested against the wording file itself.
- **MAGI's notice**, blocked on #42 (MAGI applications aren't decided from evidence yet).
- **The appeals/hearing-request workflow** itself (issue #47) — this framework only states the
  right and the timelines; nothing here lets a household act on it yet.
- **Recording that a Medicaid notice was given**, and anything that depends on that (effective
  dating of a reduction or termination, the 90-day-style fair-hearing clock) — see Dispatch above.
- **A Medicaid review-checklist** at `snap-review.md`'s scale — see Review above.
