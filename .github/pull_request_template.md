## Summary

Closes #

## Changes

-

## Policy citations
<!-- For any eligibility rule/parameter change: list each citation (CFR / SSA § / RICR / guidance URL) and effective dates. Write "N/A" if none. -->

-

## Data & security checklist

- [ ] No real PII/PHI/FTI anywhere (code, fixtures, logs, screenshots, this description)
- [ ] No secrets committed
- [ ] New endpoints enforce authorization and write audit events for PII access
- [ ] No PII in log statements
- [ ] Migrations are reversible and non-destructive

## Testing

<!--
Paste what the checks printed; don't describe it. A reviewer can't see what you ran. See #189.
- Result lines, as printed: e.g. `2411 passed in 636.81s`, `Total coverage: 99.72%`,
  `Tests 556 passed (556)`, ruff/mypy summaries, `make golden` totals.
- What didn't run, and why: e.g. "full backend suite not run locally; CI runs it".
- For a fix: the new test's failure before the fix (or after reverting it), so it is shown to catch the bug.
-->

**Ran, with the result lines as printed:**

```
```

**Not run, and why:**

-

**For a fix, the new test failing without it:**

```
```

- [ ] Tests added or updated (golden cases for rule changes)
