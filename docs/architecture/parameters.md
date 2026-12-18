# Policy parameters

Issue #21, ADR 0006. Code: `api/app/params/`, `api/app/services/parameters.py`,
`api/app/models/parameters.py`. Files: `api/params/` (format in its README).

Every figure an eligibility rule uses lives in `api/params/` as dated, cited YAML, one file per
parameter. A rule looks values up by id and date, never from a literal in code:

```python
params = parameter_set(session)                         # what the database holds now
v = params.get("magi.income_disregard_pct_fpl", on=benefit_month_start)
v.value, v.citation.source, v.start, v.end              # the value and why it applies
```

Rules read values through typed accessors, which raise `ParameterError` when the file holds a
different kind of value, so a rule never needs to cast or assert:

```python
limits.number("under")         # a keyed number; number() for a plain one
treatment.text("wages")        # text, plain or keyed
cash_support.flag()            # yes or no
```

A figure that only some periods have, such as the 2016 poverty guidelines by size
(`federal.fpl.by_size_annual`), is read in a rule with `ctx.parameter_if_any(id)`. It returns
`None` on a date without a value (`ParameterSet.holds`) and is still an error for an unknown id.
Every other figure uses `ctx.parameter`, so a gap is never taken for "doesn't apply".

## Validation (CI)

`load_tree` validates every file and reports every problem at once. The test suite runs it on
the repository's files, so CI fails when:

- a value has no citation, or its citation link is not `https`;
- two values take effect on the same date, or one value's `until` runs past the next value's
  start;
- a value is the wrong kind for its unit (text for a ratio, a number for a boolean);
- a file's id does not match its path, or the file has unknown keys;
- a `reviewed` value has no `approved_by`, or an `llm-draft` value claims one.

YAML numbers are read as `Decimal`, never `float`, so `1.30` stays exactly `1.30`.

## Review state

Each value is `reviewed` (with `approved_by`) or `llm-draft`. A language model may draft values, but
`ParameterSet.get` refuses a draft at run time. A person must check the source and mark it reviewed
(ADR 0006). **Today every value is a draft.** [The instructions](../review/README.md) say how the
SNAP figures get reviewed.

Until then only [DEMO MODE](demo-mode.md) uses drafts, with a label, and never in production.
`parameter_set(session, allow_drafts=True)` allows them, and `ParameterSet.drafts_used` names those
that were read. Golden cases and the policy manual read the files and may always use drafts.

## Storage: bitemporal

`python -m app.params load` runs as the schema owner at deploy, after the fact-type sync. It
makes the database's current values equal the files:

| Change in the files | Effect in `parameter_value` |
|---|---|
| New value | Row recorded |
| Same value | Nothing |
| Changed value or citation | Old row's `recorded_period` closed; new row recorded |
| Value removed | Old row's `recorded_period` closed |

Nothing is overwritten. The bitemporal guard trigger allows only closing `recorded_period`, and
an exclusion constraint keeps one value per parameter per day at any recorded moment.

- **Load history:** each load writes a `parameter_load` row with the git commit
  (`RELEASE_REF`, set by deploy) and a **snapshot hash** of every current value.
- **Replay:** `parameter_set(session, as_of=t)` returns exactly the values held at time `t`.
  Determinations (#23) will store the snapshot hash and the load time so they can be replayed.
- **Access:** the API's role may only read these tables (`READ_ONLY`), and only with a bound
  context (row-level security, like every API table). The database also enforces `https`
  citations and that only reviewed values carry an approver.
