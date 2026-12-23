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
4. Open a pull request using the template. CI must pass. Under **Testing**, paste the result lines your checks printed, say what didn't run, and for a fix show the new test failing without it: a reviewer can only trust what they can see.
5. **At least one approving review** is required to merge into `main`. Direct pushes to `main` are blocked.
6. Squash-merge, then delete the branch. Only the merge agent merges. When and in what order it does, and how a pull request is brought up to date with `main` without undoing another agent's work, is in [docs/merging.md](docs/merging.md).

## Reviewers / maintainers

Maintainers are repository collaborators with write access. To add a maintainer, the repository owner runs:

```bash
gh api -X PUT repos/WordenPond/ri-eligibility/collaborators/<github-username> -f permission=push
```

## Signed commits

Please sign your commits (SSH or GPG) so GitHub shows them as **Verified**:

```bash
git config commit.gpgsign true
git config gpg.format ssh
git config user.signingkey ~/.ssh/id_ed25519.pub   # also add this key to GitHub as a *signing* key
```

## Supply chain

- GitHub Actions are pinned to full commit SHAs, and Dependabot keeps them current.
- Python dependencies are locked (`api/requirements*.lock`), and the npm dependencies by `frontend/package-lock.json`.
- CI runs CodeQL, OpenSSF Scorecard, `pip-audit` and `npm audit`. Don't add a dependency without checking its license; it must be compatible with Apache-2.0 (see ADR 0003).

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat(snap): ...`, `fix(magi): ...`, `docs(research): ...`, `chore: ...`.
