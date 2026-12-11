# Contributing

Thanks for helping build an open, auditable eligibility system.

## Ground rules

- **Synthetic data only.** Read [SECURITY.md](SECURITY.md) before contributing. No real PII/PHI/FTI, ever.
- **Cite the law.** Every eligibility rule, threshold, or parameter must reference its source (e.g. `42 CFR 435.603(f)(2)`, `7 CFR 273.9(d)(6)`, `210-RICR-30-00-1`) and its effective date range.
- **Decisions are recorded.** Significant architecture choices get an ADR in [`docs/adr/`](docs/adr/).
- **Tests with rules.** Rule changes need test cases that use synthetic personas and expected outcomes. Cite the source of each expected outcome where possible.

## Workflow

1. Open or pick a GitHub issue.
2. Create a branch: `<initials>_<short-description>_<issue#>`.
3. Make your change with tests. Enable the repo's git hooks once: `git config core.hooksPath .githooks`.
4. Open a pull request using the template. CI must pass.
5. **At least one approving review** is required to merge into `main`. Direct pushes to `main` are blocked.
6. Squash-merge, then delete the branch.

## Reviewers / maintainers

Maintainers are repository collaborators with write access. To add a maintainer, the repository owner runs:

```bash
gh api -X PUT repos/WordenPond/ri-eligibility/collaborators/<github-username> -f permission=push
```

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat(snap): ...`, `fix(magi): ...`, `docs(research): ...`, `chore: ...`.
