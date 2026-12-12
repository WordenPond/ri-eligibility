# Progress reports

`make report` builds four progress reports into `reports/<date>/` (git-ignored). Run it when a phase milestone closes, or whenever you need a current report.

| Report | Audience | Covers |
|---|---|---|
| `executive.md` | Leadership, legislators, the public | Plain-language progress by phase, recent work, decisions needed, risks, 30/60/90-day targets |
| `state.md` | State program and policy staff | Coverage by program with legal citations, open policy-research questions, schedule |
| `federal.md` | Federal reviewers | Control self-assessment (NIST 800-53, IRS Pub 1075, HIPAA, 7 CFR 272.1(c), WCAG, ARC-AMPE), 42 CFR 433.112(b) conditions, test evidence |
| `technical.md` | Maintainers and reviewers | Tests, coverage, mutation checks, scans, open work, ADRs, merged PRs |

**Every report is labeled as an independent project.** None is an official product, filing or statement of RI EOHHS or DHS, CMS or FNS. They're self-assessments.

## What's measured and what's curated

- **Measured live:**
  - GitHub milestones, issues and PRs, via `gh`;
  - backend and frontend tests and coverage;
  - `make audit` and `make secrets-scan` results;
  - smoke checks, if `make deploy-local` is running;
  - ADR statuses.
- **Curated** in [`context.toml`](context.toml): plain-language phase descriptions, program coverage, control status, decisions, risks, targets and mutation results. Keep it honest: *implemented* means merged, tested code. Update it whenever a milestone closes or a control changes.

`data.json` beside the reports holds every number used, so you can audit any report against it.

## Publishing

The Markdown is the source. Maintainers publish each level as a shareable document, which can be exported to PDF or Word. There is no scheduled automation: reports run locally, by design (CI runs on pull requests only).
