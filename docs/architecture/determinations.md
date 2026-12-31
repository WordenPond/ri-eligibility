# Determinations and eligibility segments

Issue #23. Code: `api/app/services/determinations.py`, `api/app/models/determinations.py`,
`api/app/routes/determinations.py`. Builds on [rules.md](rules.md) and
[parameters.md](parameters.md). The first use is [deciding a SNAP application](snap-determination.md)
(#113); applications for a Medicare Savings Program, for Medicaid for elders and adults with
disabilities and for long-term services and supports are decided the same way ([msp-application.md](msp-application.md),
[ead-application.md](ead-application.md), [ltss-application.md](ltss-application.md), #231).

## Recording a determination

```python
service = DeterminationService(session)
row = service.determine(eligibility_rule, applicant_model, person_id=person.id,
                        dates=EvaluationDates(benefit_month=..., application_date=...),
                        evidence_as_of=when_the_inputs_were_read,
                        application_id=application.id,        # when it decides one
                        other_person_ids=everyone_else)       # whose facts the input has
```

A top-level rule takes exactly one Pydantic model: the input snapshot. The determination row is
**insert-only** (`rie_immutable_guard`; the API role has no UPDATE or DELETE), and stores:

| Column | Why |
|---|---|
| `rule_id`, `rule_version`, `program`, `dates` | What was decided, for which dates |
| `person_id`, `other_person_ids` | Who applied, and everyone else whose facts are in the input |
| `application_id` | The application it decides, if any |
| `input_snapshot`, `input_type`, `input_hash` | Exactly what the rule saw |
| `evidence_as_of` | The recorded time the inputs were read at (bitemporal evidence) |
| `params_as_of`, `param_snapshot_hash` | Exactly which parameter values were held |
| `draft_parameters` | The figures it used that nobody had reviewed. With any, it is a demo (`row.demo`), which only [DEMO MODE](demo-mode.md) allows |
| `release_ref`, `ruleset_fingerprint` | The code: the build's git commit (`RELEASE_REF`) and a hash of every rule's declaration **and source** |
| `outcome`, `reason_codes`, `trace`, `trace_hash` | The result and its full explanation |
| `created_by` | The actor id from the audit context, never a name |

Every determination is audited (`create`, data classes `pii` and `phi`), with everyone it has
facts about as a subject. Since a row can't be changed, both are stored with it.

`conclusions(row)` returns what the rule concluded, by name: the values at the top of its trace
that it derived from no single input, such as an allotment.

### What reports read

`determination_report` (#399) holds, for each determination, the few values reports take out of
its snapshot and trace, written in the same transaction (`report_of`). The snapshot and the trace
are kept apart from their row, so reading them is one more read from disk each; with 300,000
applications that was most of a report's time ([load-test.md](load-test.md)).

| Column | From |
|---|---|
| `recertifies` | The snapshot: the last day of the SNAP certification period it recertifies |
| `late` | The snapshot: `late_on_day_30` and `late_after_period`, each only `fact` and `given_on` |
| `concluded` | The trace: what the rule concluded, only the names in `REPORTED` |

It is insert-only like the determination, and visible as it is: the same policy, on a copy of
`person_id`. For a decision that used [federal tax information](#federal-tax-information) it holds
nothing from the snapshot or trace. A report that needs another conclusion adds its name to
`REPORTED`, and a migration copies it for the decisions already made: `Records.concluded` refuses
a name that isn't there rather than answer None. Migration 0043 copied all three for every
determination made before it, with the same result as `report_of`
(`tests/test_determination_report.py`).

## Reading one

`GET /v1/determinations/{id}` needs `determination:read` (eligibility workers and supervisors). It
returns the outcome, reason codes, conclusions, the facts still open and the whole trace, and
records the disclosure. [snap-determination.md](snap-determination.md) describes the response.
The decision on a SNAP application has a [notice](snap-notice.md) through the same endpoint,
`GET /v1/determinations/{id}/notice`; the decision on an MSP, EAD or LTSS application has its
[Medicaid notice](medicaid-notice.md) through it.

## Federal tax information

Issue #88. A determination whose trace uses an IRS-sourced input (`fdsh_irs`) holds federal tax
information (FTI), which may not be copied into a public table (IRS Pub 1075, integrated
eligibility systems). Its snapshot and trace are kept apart:

- **The public row** has `fti = true` and everything else: who, when, the rule, the dates, the
  outcome and reason codes. Its `input_snapshot`, `input_hash`, `trace` and `trace_hash` are empty
  (a check constraint, `ck_determination_fti_apart`).
- **`fti.fti_determination`** holds those four, keyed by the determination. It is insert-only and
  under the `rie_fti` policy, like `fti.fti_income`
  ([database-roles.md](database-roles.md#federal-tax-information-fti)).
- **In code** `row.input_snapshot`, `row.trace` and their hashes read the right place. Without FTI
  access, row-level security hides the FTI part, and reading them raises `FtiNotVisibleError`.
- **Recording one** needs a context with FTI access. Its audit events carry the `fti` data class,
  and so do the events of every disclosure.
- **Reading and replaying** it answer 403 without FTI access: a role without `fti:read`, such as
  an auditor, or a purpose that FTI may not be used for. Nothing is recorded as shown then.
- **No notice** is written from it (409, `uses_federal_tax_information`): a printed notice may not
  repeat FTI. A program that decides with IRS data needs a notice that states only what may be
  printed.
- **The outcome and reason codes stay public**, so lists, segments and the application's status
  work without FTI access. They say whether someone is eligible and why, not the tax data. This is
  a design choice; confirm it against Pub 1075 and the State's safeguard agreement.

SNAP never reads IRS data, so no SNAP determination is one of these (#88).

## Replay

`service.replay(id)` rebuilds the input from its snapshot. It reads the parameters as held at
`params_as_of`, so later corrections do not leak in. It then evaluates with today's code and
compares traces. A demo is replayed with the drafts it used, whatever the setting. The result says:

- **`identical`:** whether the new trace matches the stored one.
- **Both outcomes:** the original and the replayed one.
- **`code_changed`:** whether the release or the rule fingerprint differs, so a changed rule body
  under the same version is noticed.
- **`differences`:** the JSON paths that differ, never their values. `"parameters"` is listed
  first if the held parameter values no longer match their recorded snapshot.

`POST /v1/determinations/{id}/replay` needs `determination:replay`. Eligibility workers and
supervisors, auditors (quality control) and hearing officers (`GET /v1/hearings/{id}/officer-view`,
[appeals.md](appeals.md), #47) hold it. It returns only outcomes and paths, and records the
disclosure of the outcome.

## Eligibility segments

`service.grant(determination, start, end=None, eligibility_group=None, person_id=None)` records a
period of eligibility from a determination that passed, for the person who applied or anyone in
`other_person_ids`. It refuses a demo.

`service.end(determination, start, person_id=...)` records that a later decision on the same
application ends a person's eligibility from `start` on. It leaves other applications' segments
alone and refuses a demo. The caller makes sure that the household was told first
([snap-changes.md](snap-changes.md)). A segment cut short by either one names the decision that did it
in `ended_by_determination_id`.

- **Bitemporal:** a later grant closes, in recorded time, every current segment it overlaps.
  The parts of those segments outside the new period are recorded again unchanged, linked to
  their original determination.
- **History is kept:** `segments(person, program, as_of=t)` shows exactly what was on record at
  time `t`.
- **MSP, EAD and LTSS** grant from their applications' decisions, and only ever more until
  Medicaid has notices of adverse action ([msp-application.md](msp-application.md#eligibility)).
- **No overlaps:** an exclusion constraint keeps the current segments of a person and program
  from overlapping, and the bitemporal guard allows only closing `recorded_period`.
