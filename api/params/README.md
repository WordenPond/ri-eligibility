# Policy parameters

Every figure an eligibility rule uses lives here as dated, cited YAML, one parameter per file.
The file's path is its id: `magi/income_disregard_pct_fpl.yaml` is `magi.income_disregard_pct_fpl`.
Rules never hard-code these numbers. See ADR 0006 and `app/params/__init__.py`.

```yaml
description: What the figure is and when it applies
unit: ratio            # ratio, usd, usd_per_month, usd_per_year, count, months, days, boolean, text
values:
  - effective: 2025-10-01          # applies from this date ...
    until: 2026-10-01              # ... optional end, exclusive; otherwise until the next value
    value: 1.30                    # or keyed, e.g. by household size: {1: 1305, 2: 1763}
    citation:
      source: 7 CFR 273.9(a)(1)
      url: https://www.ecfr.gov/current/title-7/section-273.9
    provenance: reviewed           # or llm-draft
    approved_by: DHS Policy Office # required when reviewed, forbidden for llm-draft
    change_ref: "#123"             # optional: issue, PR or policy memo
```

- **Never edit a past value to change history.** Add a new dated value. A correction to a value
  already loaded is recorded beside the old one (bitemporal), so past determinations can be
  replayed against what was in force when they were made.
- **Every value needs a citation** with an `https` link to the law, regulation or guidance. If no
  source can be found, open a `needs-policy-research` issue instead of guessing.
- **`llm-draft` values are refused at run time** until a person checks the source and changes
  them to `reviewed` with `approved_by`.

Commands (in the API container):

- `python -m app.params check`: validate every file (CI runs this through the test suite).
- `python -m app.params list`: each value, its period and citation.
- `python -m app.params load`: load into Postgres as the schema owner (done at deploy).
