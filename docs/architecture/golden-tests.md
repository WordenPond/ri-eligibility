# Golden cases and property tests

Issue #25. Code: `api/app/golden/`. Cases: `api/golden/`. Builds on [rules.md](rules.md).

Golden cases let policy reviewers say what the rules must decide, in YAML, without writing
code. CI fails if a rule disagrees with a case. Property tests check what must hold for every
input, not just the examples someone thought of.

## A case file

```yaml
rule: snap.gross_income_test            # default for every case in the file
cases:
  - name: Household of three just under the gross limit
    dates: {benefit_month: 2026-01-01, application_date: 2025-12-15}
    input:                               # the rule's input model, as YAML
      size: 3
      gross_monthly_income: 2700
    parameters: {}                       # optional: override figures to test logic alone
    expect:
      outcome: pass                      # pass | fail | unknown | pending_verification
      reason_codes: []                   # exactly these, in any order
      criteria:                          # optional: any labelled step of the explanation
        Gross income test: pass
      values:                            # optional: values the rule established
        family_size: 3                   # numbers compare by value (3 = 3.0)
        household_members: [kid, mom]    # lists compare in order; members are alphabetical
    source:
      kind: worked_example               # regulation | policy_manual | worked_example | reviewer
      reference: SNAP policy manual, example 4
      url: https://example.org/manual    # optional
    provenance: reviewed                 # or llm-draft
    approved_by: Policy reviewer         # required when reviewed, refused for llm-draft
```

- **Input is synthetic.** Never a real person's details.
- **Numbers are exact.** They are read as `Decimal`, never `float`, so `1000.01` is a cent over a
  `1000` limit.
- **Unknown fields are refused**, in the case and in the input, so a typo can't silently drop a
  condition.
- **Dates must be valid for their kind:** a benefit month must be the first day of a month.
- **Shared facts use YAML anchors** under a top-level key starting `x-` (for example
  `x-families:`). The loader ignores those keys, so one family can be defined once and used in
  many cases with `*name`, or extended with `<<: *name`.

## Running

- **`make golden`** (`python -m app.golden run [paths]`) prints `PASS` or `FAIL` per case. For a
  failure it lists exactly what differed: the outcome, the reason codes, or which labelled step.
  It flags cases that are still `llm-draft` and cases that relied on `llm-draft` parameters.
- **pytest** runs every case under `api/golden/` (`test_the_repository_cases_all_pass`), so CI
  enforces them.
- **No database is used:** rules run against the repository's parameter files, drafts allowed,
  since the cases test rule logic.
- A case that cannot run is a failure that says why: unknown rule, invalid input, unknown
  parameter, or a lookup the rule could not make. It never crashes the run.
- **`python -m app.golden schema`** prints the JSON Schema of a case for editor completion.

Program rule modules live in `app/rules/programs/`. `load_rules()` imports them so their rules
register before cases run.

## Property tests (Hypothesis)

`tests/test_rule_properties.py` checks the framework itself:

- `compare` agrees with arithmetic, and never decides when an amount is missing;
- `all_of` and `any_of` ignore order and follow their combination rules;
- case files round-trip exactly.

It also holds the **monotonicity** helper, `never_better(evaluate, lower, higher)`, which
program rules reuse. For example, "more income never makes a household more eligible", or "a
larger household never makes the same income less eligible". Research 05 §A4 notes exceptions,
such as across deduction thresholds; state them in the test when a rule has one.

The Hypothesis profile in `tests/conftest.py` is deterministic and keeps no example database,
so CI is never flaky and nothing is written into the repo.

## Seeding

The HHS IDEA Lab `medicaid_eligibility` test cases (BSD-3) are a planned seed for MAGI cases
(research 05). Imported cases keep their origin in `source` and stay `llm-draft` until a
reviewer checks them against current Rhode Island policy.
