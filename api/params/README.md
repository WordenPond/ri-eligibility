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
  them to `reviewed` with `approved_by` ([how](../../docs/review/README.md)). Only
  [DEMO MODE](../../docs/architecture/demo-mode.md) uses them, with a label.

Commands (in the API container):

- `python -m app.params check`: validate every file (CI runs this through the test suite).
- `python -m app.params list`: each value, its period and citation.
- `python -m app.params load`: load into Postgres as the schema owner (done at deploy).

## Federal reference figures (`federal/`, #24)

National figures used across programs, from 2024 onward; the poverty guidelines and IRS filing
amounts go back to 2014 for MAGI history (#98). Every value below was read on its primary
source; the citation names the exact document.

| Folder | Figures | Source | Changes |
|---|---|---|---|
| `fpl/` | Poverty guideline for one person and per additional person, annual, by region; the table by household size for a year without a constant step (2016) | HHS notices in the Federal Register | Each January (date in the notice) |
| `ssi/` | Federal benefit rate, 300% special income level, SGA, resource limit | SSA cost-of-living notices; CMS SSI standards bulletins; 20 CFR 416.1205 | January 1 |
| `medicare/` | Part B premium and deductible, Part A premiums and inpatient deductible | CMS annual fact sheets | January 1 |
| `msp/` | QMB, SLMB and QI resource limit | CMS SSI standards bulletins | January 1 |
| `lis/` | Extra Help resource limit, with and without burial | CMS low-income subsidy memos | January 1 |
| `spousal_impoverishment/` | CSRA, maximum and minimum maintenance allowance, housing allowance, home equity | CMS SSI and spousal impoverishment bulletins | January 1; minimum allowance and housing July 1 |
| `irs/` | Single filer standard deduction, dependent minimum and earned-income addition, aged or blind addition, personal exemption ($0 from 2018) (who must file, for MAGI 435.603(d)(2)) | IRS Publication 501; Rev. Procs 2013-35 to 2025-32 | January 1 (tax year) |

Notes for reviewers:

- **Program use dates differ.** The HHS date is when a guideline takes effect unless a program
  says otherwise. Each program's rules decide which year applies (for example, SNAP adopts new
  figures each October 1, and many Medicaid groups apply them later in the year).
- **2024 Extra Help limits:** CMS's first 2024 memo said $15,510 / $30,950. The CY 2025 memo
  shows the corrected 2024 figures, $15,720 / $31,360, which SSA's POMS also uses. Those are
  stored.
- **2016 poverty guidelines:** the table adds 4,140 per person, then 4,150 and 4,160 for the
  seventh and eighth (81 FR 4036), which a constant amount per person can't hold. The first-person
  figure is stored; the per-person amount has no value from 01/25/2016 to 01/26/2017, so a rule
  that needs it fails loudly instead of using an approximation.
- **Not yet published (as of 2026-12-12):** the 2027 poverty guidelines (normally mid-January)
  and the July 2027 minimum maintenance and housing allowances. The 2026 values stay in force
  until they are added.
- `tests/test_federal_params.py` checks the figures against the published poverty tables and
  against the relationships the sources state. For example, the special income level is 300% of
  the SSI rate, the CSRA maximum is five times the minimum, and the housing allowance is 30% of
  the minimum allowance.
