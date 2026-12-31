# Golden test cases

Expected outcomes written by policy reviewers, one YAML file per topic. CI runs every case
against the rules and the parameter files. A case that disagrees with the rules fails the build.
The format is described in [docs/architecture/golden-tests.md](../../docs/architecture/golden-tests.md).

Cases arrive with the program rules (Phase 3 onward); this folder is where they go:

```
golden/
  magi/        Medicaid MAGI
  abd/         aged, blind and disabled Medicaid, LTSS
  family/      medically needy children, pregnant people and parents
  msp/         Medicare Savings Programs
  snap/        SNAP
```

Run them in the API container with `python -m app.golden run` (or `make golden`).
Name one file or folder to run only those cases. `python -m app.golden schema` prints the JSON
Schema of a case, which editors can use for completion and checking.

Rules for cases:

- **Synthetic data only.** Never a real person's details; incomes and household facts are
  invented to test a rule.
- **Every case cites where its expectation comes from** (`source`): a regulation, a policy
  manual, an official worked example, or a reviewer's own reading of the rules.
- Cases drafted by an AI are `provenance: llm-draft` until a policy reviewer checks them and
  changes them to `reviewed` with `approved_by`.
