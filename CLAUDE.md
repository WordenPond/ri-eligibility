# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project overview

**ri-eligibility** is a public, open-source eligibility & enrollment (E&E) system for Rhode Island's Medicaid (MAGI and non-MAGI/ABD/LTSS), Medicare-related programs (MSP, Part D LIS screening, duals), and SNAP. It is independent and **not** an official State product.

Scope is the full E&E lifecycle: intake/application → verification → determination → notices → enrollment → renewals/changes → appeals → case management.

**Stack:** PostgreSQL · Python FastAPI · SQLAlchemy 2.0 + Alembic · Pydantic v2 · React + TypeScript + Vite · Docker Compose · GitHub Actions. Hosting is undecided (see ADRs); keep code cloud-agnostic.

## Before implementing anything

- Follow **[IR.md](IR.md)** (implementation rules) explicitly.
- Read the relevant research in **[docs/research/](docs/research/)** and decisions in **[docs/adr/](docs/adr/)**.
- Read the GitHub issue: `gh issue view <n>`.

## Non-negotiable rules

1. **Public repo — synthetic data only.** Never write real PII/PHI/FTI into code, fixtures, logs, issues, or PRs. Synthetic SSNs use area `000`/`666`, or `9xx` with group `01–49` (avoids real ITINs). Generate fixtures with `python -m app.synthetic`; never hand-write people data. Never commit secrets.
2. **Cite every rule.** Each rule/parameter carries a legal citation (CFR, USC/SSA section, RICR part, CMS/FNS guidance URL) and an effective date range. No unsourced thresholds. If a source can't be found, open an issue labeled `needs-policy-research` instead of guessing.
3. **People-centric model.** Person, Relationship and Evidence are the source of truth. Program households/units (MAGI, tax, SNAP, LTSS spousal) are **derived** by rules — never hand-maintained tables that duplicate people.
4. **Time-aware data.** Facts are effective-dated; changes are recorded, not overwritten. Determinations are immutable and store the rule version + input snapshot + explanation trace.
5. **Never log PII.** Log identifiers (internal UUIDs), never names, SSNs, DOBs, incomes, addresses, or any other fact about a person, such as an immigration status or a type of income. `api/tests/test_logging.py` lists the fields that may be logged.
6. **Authorization on every endpoint**, least privilege, and audit every read of PII. Every route takes `Depends(authorize(Permission.X))` (a test enforces it); roles and permissions live in `app/core/auth.py`. See [docs/architecture/authentication.md](docs/architecture/authentication.md).
7. **Migrations** via Alembic only; never destroy data; reviewable and reversible.
8. **No TODO/FIXME comments** — open a GitHub issue and reference it (`# See #123`).

## Evidence (facts about people)

All facts are **bitemporal and append-only**. Read [docs/architecture/bitemporal-evidence.md](docs/architecture/bitemporal-evidence.md) before touching evidence.
- New evidence tables subclass `EvidenceBase`, and their migration runs `bitemporal_ddl(table)`.
- Write only through `EvidenceRepository`: `record` / `correct` / `change` / `end` / `retract`.
- Never UPDATE or DELETE evidence rows; the database rejects it.
- Government identifiers (SSN, ITIN, MBI, A-number) are stored only encrypted plus a blind index, via `PersonService`. Decrypt only through `reveal_identifier`. See [docs/architecture/person-identity.md](docs/architecture/person-identity.md).
- Relationships, residence, living and meal groups, and tax facts go through `HouseholdGraph` ([docs/architecture/household-graph.md](docs/architecture/household-graph.md)). Program households are always derived from them, never stored.
- New kinds of fact: prefer a registered fact type stored in `person_fact` ([docs/architecture/fact-types.md](docs/architecture/fact-types.md)). Every field needs `classified(DataClass…)`. Never edit a registered version; add the next one.
- Employment, income, expenses and resources go through `FinancialEvidence` ([docs/architecture/financial-evidence.md](docs/architecture/financial-evidence.md)). Store gross, as-reported amounts only; what counts for each program is a rule, never a column.
- Immigration, disability, Medicare, other coverage and institutional stays go through `StatusEvidence` ([docs/architecture/status-evidence.md](docs/architecture/status-evidence.md)). Never store a derived eligibility flag such as "qualified non-citizen"; store the facts the rule needs.
- **Audit** ([docs/architecture/audit-log.md](docs/architecture/audit-log.md)): evidence writes, identifier searches and every `reveal_*` are recorded automatically, and they fail closed without an `AuditContext`. Batch jobs and CLIs wrap work in `acting_as(...)`. Every route that returns personal data must call `AuditLog.record_disclosure`. Never put a value in an audit event.
- **Database roles** ([docs/architecture/database-roles.md](docs/architecture/database-roles.md)): the API connects as a least-privilege role (`DATABASE_URL`); migrations and deploy steps use the owner (`MIGRATION_DATABASE_URL`). A new table needs a `TABLE_PRIVILEGES` entry in `app/db/privileges.py` and a `grant_ddl(...)` call in its migration; never grant DELETE, TRUNCATE or DDL to the API. Tests run as the API role.
- **Row-level security and FTI** (same doc): every API table is deny-by-default under RLS and needs a bound audit context; a new table enables RLS with the `rie_context` policy in its migration. IRS-sourced data (FTI) lives only in the `fti` schema and is visible only with `fti_access`; never add the IRS source to a public table.
- **Policy parameters** ([docs/architecture/parameters.md](docs/architecture/parameters.md)): every threshold, percentage or amount a rule uses is a dated, cited YAML file in `api/params/`, read through `parameter_set(...).get(id, on)`. Never a literal in code. Add a new dated value instead of editing history. Values you draft are `provenance: llm-draft` until a person reviews them.
- **Rules** ([docs/architecture/rules.md](docs/architecture/rules.md)): each rule is an `@rule` function with id, version, program, citation, effective dates, relevant date and declared reason codes. Read inputs with `ctx.input(...)` (source, verification status, fact id) and figures with `ctx.parameter(...)`. Return a `Criterion` built with `compare`, `is_true`, `all_of` or `any_of`. A law change is a new version, never an edit to a version in force.
- **Determinations** ([docs/architecture/determinations.md](docs/architecture/determinations.md)): record through `DeterminationService.determine` (one Pydantic model in, insert-only row with input, parameter and code snapshots plus the trace); grant eligibility with `grant`, never by writing segments directly. `replay` must reproduce a determination exactly. One that uses federal tax information keeps its snapshot and trace in `fti.fti_determination`, readable only with FTI access, and never gets a notice (#88).
- **Golden cases** ([docs/architecture/golden-tests.md](docs/architecture/golden-tests.md)): every program rule ships with YAML cases in `api/golden/<program>/` (synthetic households, expected outcome and reason codes, the source of the expectation) and Hypothesis property tests for monotonicity where policy implies it. Cases you draft are `provenance: llm-draft`. `make golden` runs them; CI runs them through pytest.
- **Medicaid for elders and adults with disabilities** ([docs/architecture/abd.md](docs/architecture/abd.md)): the SSI method, not MAGI. Where sources differ or can be read two ways, use the reading that favors the applicant and cite both. Rules in `app/rules/programs/abd/`, cases in `api/golden/abd/`, figures in `api/params/abd/`. Rhode Island may be less restrictive than SSI, never more (42 CFR 435.601(b)).
- **Medicare Savings Programs** ([docs/architecture/msp.md](docs/architecture/msp.md)): QMB, SLMB, QI and QDWI, counted by the SSI method. `msp.coverage_group` finds the groups for a month; `msp.coverage_month` decides which one covers it given the application date.
- **SNAP applications** ([docs/architecture/snap-application.md](docs/architecture/snap-application.md)): the API contract shared with the intake form. Facts go to evidence in one transaction; `application` holds only ids, dates and status. Columns the form does not ask about hold placeholders, never answers. Version 2 (`/v2/snap/applications`) adds optional answers; one left out stays open and is never a "no". Version 1 doesn't change. Which questions the form asks is the table in `frontend/src/intake/questions.ts`, with ages from the policy figures.
- **SNAP determinations** ([docs/architecture/snap-determination.md](docs/architecture/snap-determination.md)): `POST /v1/snap/applications/{id}/determine` runs `snap.eligibility` on the evidence, for the month of application or, once approved, a later `month`. A missing answer is `None` and is reported as needed, never a default. What is left out because it isn't verified is a recorded choice (`leave_out_unverified`), never automatic unless it makes no difference and no other source contradicts it. The one exception is expedited service: once the applicant's identity is verified, the household is approved for a month or two on what it reported, and what is still owed stays listed. A new kind of open fact goes into the closed list in `app/rules/programs/snap/facts.py`. People are called by person id in inputs and traces, never by name.
- **SNAP answers after filing** ([docs/architecture/snap-answers.md](docs/architecture/snap-answers.md)): workers record missing answers, proof and contradictions with typed requests (`evidence:record`, never assisters). A new open fact needs its requests in `REQUESTS` (`app/services/snap_open_facts.py`) and a case in `tests/test_snap_answers_facts.py`. Every case of partly proved records is in `api/tests/snap_proof_cases.yaml` and, with the same rows, in that document. What a household has proved is never lost by adding an answer, and what is ruled out or contradicted keeps its source and date. `GET /v1/snap/applications/{id}/history` gives every version of it for hearings (`determination:read`).
- **SNAP notices** ([docs/architecture/snap-notice.md](docs/architecture/snap-notice.md)): `GET /v1/determinations/{id}/notice?language=en|es` writes the notice of an approval, a denial or a change from the stored determination, the same each time. A decision that reduces or ends benefits takes effect only when its notice is recorded as given, in time ([docs/architecture/snap-changes.md](docs/architecture/snap-changes.md)). Every word is in `api/notices/snap/`, English and Spanish side by side with citations; never write words or figures of a notice in code. A new SNAP reason code or open fact needs a text there. After a change run `python -m tests.notice_samples` and read the samples it rewrites. Once notices are in use, a changed wording is a new version. A notice given to a household is recorded, append-only, in `notice_delivery` via `POST /v1/determinations/{id}/notice/given` (`notice:record`); what was given stays reproducible from the determination and the stored wording version.
- **DEMO MODE and human review** ([docs/architecture/demo-mode.md](docs/architecture/demo-mode.md), [docs/review/README.md](docs/review/README.md)): no person has reviewed the SNAP content yet. `DEMO_MODE` lets the local stacks decide with `llm-draft` figures. Such a decision is labeled for good, makes nobody eligible, and can't happen in production. Whatever shows a decision, its figures or its notice has to show the label (`demo`). Never mark a figure, case or wording as `reviewed` unless a person has signed it off. A new SNAP figure or golden case needs a row in [docs/architecture/snap-review.md](docs/architecture/snap-review.md), or a test fails.
- **Policy manual** ([docs/architecture/policy-manual.md](docs/architecture/policy-manual.md)): generated from parameters, rules and golden cases (`make manual`), served at `/manual/` in the deployment. Never hand-edit it; give rules a clear docstring (first line title, then paragraphs) because it is shown there.
- Local and dev keys are deliberately fake and marked `gitleaks:allow`. Real keys never go in the repo.

## Domain glossary (quick)

- **MAGI** — Modified Adjusted Gross Income methodology (42 CFR 435.603) for most Medicaid/CHIP groups.
- **Non-MAGI / ABD** — aged, blind, disabled groups using SSI-related methodology (income + resource tests).
- **LTSS** — long-term services and supports (nursing facility, HCBS); includes spousal impoverishment and transfer-of-assets rules.
- **MSP** — Medicare Savings Programs: QMB, SLMB, QI (state pays Medicare premiums/cost sharing).
- **LIS / Extra Help** — Part D Low-Income Subsidy.
- **SNAP household** — people who purchase and prepare food together (7 CFR 273.1); differs from MAGI household.
- **FDSH** — Federal Data Services Hub (electronic verification).
- **FTI** — Federal Tax Information (IRS Pub 1075 safeguards).

## Local development

- `make up` / `make down`: Docker Compose stack (Postgres 18 + API + Vite frontend + Keycloak at http://localhost:8081, test password `synthetic-dev-only-password`). The API container runs as the host UID. The API host port is `API_PORT` (default 8000; set `API_PORT=8001 make up` if 8000 is taken).
- **Fast loop:** run targeted tests in Docker while iterating (`$(COMPOSE) run --rm --no-deps api pytest tests/test_x.py`), not the full suite; CI runs the full gate. After merging `main`, `make preflight` catches a second migration head or a stale page-token digest in seconds; `make land PR=<n>` merges a PR once its checks are green.
- `make deploy-local`: production images (nginx + FastAPI + Postgres + Keycloak at `/auth`) at http://localhost:8080 for **human testing**, with 22 smoke checks (`scripts/smoke.sh`), including real sign-ins. Synthetic users: `worker1`, `supervisor1`, `auditor1`, `policy1`, `assister1`, `rep1`, `applicant1`; the password is `DEPLOY_TEST_USER_PASSWORD` in `.env.deploy`. `make browser-check` signs in through real Chromium and Firefox (`make browser-check-dev` for the dev stack). `make demo` makes nine example SNAP decisions and prints a link to each (`make demo-dev` on the dev stack). `make undeploy-local` / `make reset-local` tear it down. Never deploy anywhere else without explicit instruction (hosting is undecided, #10).
- `make report`: executive, state, federal and technical progress reports in `reports/<date>/`, from live GitHub, test, coverage and scan data plus `docs/reports/context.toml`. Run it per milestone or on demand, and keep `context.toml` honest. Every report must stay labeled as independent, not a State or federal filing.
- `make audit` (pip-audit + npm audit) and `make secrets-scan` (gitleaks) run locally in Docker.
- **CI runs on pull requests only**: tests and coverage gates, secret scan, CodeQL, and the dependency audit when dependencies change. There are no scheduled or push-to-main workflows; Scorecard is manual. Do not add scheduled jobs.
- `make check`: ruff, mypy (strict), Alembic round trip, and pytest against `rie_test`. **Always run this in Docker before opening a PR.** The suite runs in parallel (`pytest -n auto --dist worksteal`): the controller migrates `rie_test`, then each xdist worker clones it into its own `rie_test_<worker>` database (the suite truncates between tests, so workers can't share one). Nothing else may be connected to `rie_test` while it is cloned; the run then fails instead of cutting other sessions off. A single-file local run without `-n` uses `rie_test` directly.
- **Pull requests show what the checks printed** ([template](.github/pull_request_template.md), #189): paste the result lines of every check you ran (pytest's `N passed`, the coverage total, the Vitest count, ruff and mypy), say what didn't run and why, and for a fix show the new test failing without it. Never tick a box or write "tests pass" in place of the output. When reviewing, rerun the new tests yourself.
- `make fe-check`: frontend lint, Prettier, tsc, Vitest (with axe WCAG 2.1 A/AA checks) and build, all in a `node:22-alpine` container. Node isn't installed on the host, so always run npm through Docker.
- Frontend: React 19, TS strict, Vite, Tailwind 4, TanStack Query, react-i18next. **Every user-facing string goes in `src/i18n/locales/{en,es}.json`**, and a test enforces key parity between them. The decision pages show the steps, facts, figures and reason codes of the SNAP rules in our own words, so a new one needs its words under `explain` in both files ([docs/architecture/snap-result-view.md](docs/architecture/snap-result-view.md)); a test enforces this from the harvested token list (`make snap-words` after a rule change).
- Backend layout: `api/app/{core,db,models,schemas,routes,services}`. Migrations go in `api/alembic/versions/`.
- Dependencies: edit `api/pyproject.toml`, then regenerate `requirements.lock` and `requirements-dev.lock` with pip-compile in a `python:3.13-slim` container.

## Commands

Slash commands live in `.claude/commands/`: `/implement <issue>`, `/next`, `/rev [pr]`, `/dups`.
