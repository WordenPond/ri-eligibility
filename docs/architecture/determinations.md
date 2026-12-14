# Determinations and eligibility segments

Issue #23. Code: `api/app/services/determinations.py`, `api/app/models/determinations.py`,
`api/app/routes/determinations.py`. Builds on [rules.md](rules.md) and
[parameters.md](parameters.md). The first use is [deciding a SNAP application](snap-determination.md)
(#113).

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

## Reading one

`GET /v1/determinations/{id}` needs `determination:read` (eligibility workers and supervisors). It
returns the outcome, reason codes, conclusions, the facts still open and the whole trace, and
records the disclosure. [snap-determination.md](snap-determination.md) describes the response.
The decision on a SNAP application also has a
[notice](snap-notice.md), `GET /v1/determinations/{id}/notice`.

Determinations whose inputs include federal tax information are refused for now. The table is
public, and FTI may not be copied into it; #88 moves those into the `fti` schema.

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
supervisors (appeals) and auditors (quality control) hold it. It returns only outcomes and paths,
and records the disclosure of the outcome.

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
- **No overlaps:** an exclusion constraint keeps the current segments of a person and program
  from overlapping, and the bitemporal guard allows only closing `recorded_period`.
