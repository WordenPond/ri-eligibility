# Implementation Rules

Checklist for implementing any GitHub issue. Follow it explicitly.

## First-time setup

```bash
git config core.hooksPath .githooks   # secret / PII / TODO / syntax checks
```

## 1. Before you start

- [ ] Read the issue: `gh issue view <n> --json title,body,labels`
- [ ] Check for related open PRs: `gh pr list --state open --search "<keyword>"`
- [ ] Check issues already in progress: `gh issue list --label in-progress`
- [ ] Label the issue: `gh issue edit <n> --add-label in-progress`
- [ ] Pull and branch: `git pull origin main && git checkout -b <initials>_<description>_<n>`
- [ ] Read the relevant `docs/research/` and `docs/adr/` files.

## 2. Policy correctness (eligibility rules)

- [ ] Every rule, threshold and parameter has a **citation** and an **effective date range**.
- [ ] Parameters live in the parameter store with dates, **never** as literals in code.
- [ ] Cover edge cases from the regulation text: boundaries (exactly at 138% FPL), household composition variants, retroactive periods.
- [ ] Add golden test cases using synthetic personas. Record the expected outcome and its source.
- [ ] When the law is ambiguous, stop and ask the user. Do not guess, and do not open an issue unless the user asks (CLAUDE.md rule 9).

## 3. Implementation

- [ ] Follow N-tier boundaries: DB model → service → API route → frontend.
- [ ] Person, Relationship and Evidence stay the source of truth. Program units are derived.
- [ ] Effective-dated facts: insert new versions rather than overwriting.
- [ ] Determinations are immutable and store the rule version, the input snapshot and the explanation trace.
- [ ] Use structured logging, with **no PII** in logs.
- [ ] Enforce authorization on every endpoint, and write an audit event for every PII read or write.
- [ ] Validate input with Pydantic. Use ORM-only parameterized queries.
- [ ] Make Alembic migrations reversible, with no data loss, and give each one a single head.
- [ ] Accessibility: frontend meets WCAG 2.1 AA, and user-facing text is ready for translation.

## 4. Testing (Docker)

**Quality bar (enforced in CI):**
- 100% of tests pass, with no skips and no `xfail` for shipped behaviour.
- ≥95% coverage on every metric. Backend: line + branch, `api/pyproject.toml [tool.coverage]`. Frontend: statements/branches/functions/lines, `vite.config.ts`.
- **Real asserts only.** Every test asserts observable behaviour: return values, HTTP status/body/headers, persisted rows, rendered text and roles. A bare call that "doesn't throw" is not a test.
- When adding a rule, sanity-check the test with a quick mutation: break the rule, confirm a test fails, then revert.


- [ ] `docker compose up --build` and run the full test suite in containers.
- [ ] Backend: `pytest`. Frontend: `npm test`, lint and type check.
- [ ] Confirm migrations upgrade and downgrade cleanly.

## 5. Pull request

- [ ] Update docs (CLAUDE.md, README, docs/*, ADR if an architectural decision was made).
- [ ] Record what a person decided in [docs/decisions.md](docs/decisions.md).
- [ ] `gh pr create`, filling in the template, including the **Policy citations** section.
- [ ] CI is green and at least one approving review is in. Resolve all medium+ review findings.
- [ ] Squash-merge, delete the branch, and close the issue with a summary comment.
- [ ] **Do not deploy** anywhere without explicit instruction.

## Common pitfalls

1. Treating the SNAP household and the MAGI household as the same thing. They are not.
2. Hard-coding FPL, SUA or allotment figures. These change every year (Jan/Feb for FPL, Oct 1 for SNAP COLA).
3. Overwriting a fact instead of versioning it, which breaks retroactive determinations and appeals.
4. Logging request bodies, which contain PII.
5. Using realistic-looking SSNs in fixtures. Use the generator (`api/app/synthetic`). Note that 9xx numbers with group 50–99 are real ITINs.
