# ri-eligibility

An open-source, people-centric **eligibility & enrollment (E&E) system** implementing Rhode Island's rules for:

- **Medicaid — MAGI** (expansion adults, RIte Care children/families, pregnant individuals, CHIP-funded coverage)
- **Medicaid — Non-MAGI** (aged, blind & disabled; long-term services and supports; spend-down)
- **Medicare-related programs** (Medicare Savings Programs — QMB/SLMB/QI; Part D Extra Help screening; dual-eligible handling)
- **SNAP** (federal 7 CFR 273 rules plus Rhode Island's state options)

The system is built from publicly available law, regulation, and guidance — the Code of Federal Regulations, CMS and FNS guidance, and the Rhode Island Code of Regulations — with every rule traceable to its citation.

> **Not an official State of Rhode Island product.** This project is independent and is not affiliated with, endorsed by, or connected to the RI Executive Office of Health and Human Services (EOHHS), the RI Department of Human Services (DHS), HealthSource RI, or RIBridges. Nothing here is legal advice or an official eligibility determination. To apply for benefits, visit the State's official channels.

## Status

🚧 **Early development, not for real cases.** SNAP comes first: staff can file an application, decide it, see how the decision came about, record missing answers and proof, and read the notice to the household, in English and Spanish. A few answers can't be recorded yet (#148).

**An AI drafted all the SNAP content, and no person has reviewed it yet.** So the system decides only in [DEMO MODE](docs/architecture/demo-mode.md), which labels every decision made with an unreviewed figure. Reviewers start with [these instructions](docs/review/README.md).

See [`docs/research/`](docs/research/) for the requirements research and [`docs/adr/`](docs/adr/) for architecture decisions.

## Design principles

1. **People-centric data model** — one graph of people, relationships, and evidence; program households (MAGI household, SNAP household, LTSS spousal pair) are *derived*, not stored as the source of truth.
2. **Rules as code, cited to law** — every rule and parameter carries its legal citation and effective dates; determinations are reproducible and explainable for notices and appeals.
3. **Time-aware** — effective-dated (and audited) facts to support retroactive coverage, renewals, and appeals.
4. **Secure by design** — architected for real PII/PHI/FTI (HIPAA, CMS ARC-AMPE, IRS Pub 1075, FNS privacy rules), even though this public repo only ever contains **synthetic data**.
5. **Modular & extensible** — new programs plug in without rewriting the core model.

## Stack

| Layer | Technology |
|---|---|
| Database | PostgreSQL |
| API | Python, FastAPI |
| Data layer | SQLAlchemy 2.0 + Alembic migrations; Pydantic v2 schemas |
| Frontend | React + TypeScript + Vite |
| Local / CI | Docker Compose, GitHub Actions |

## Quick start (local development)

Requires Docker with Compose v2.

```bash
git config core.hooksPath .githooks   # once: secret / SSN / TODO checks
make up                                # Postgres 18 + API + frontend (migrations run on start)
open http://localhost:5173             # the app
curl localhost:8000/healthz            # {"status":"ok","demo_mode":true}
open http://localhost:8000/docs        # OpenAPI (non-production only)
make check                             # backend + frontend lint, type check, tests (in containers)
make down
```

## Local deployment for human testing

Builds the **production** images and runs them as a production-like stack: nginx serving the built frontend and proxying `/api` to FastAPI, plus Postgres. It runs separately from the dev stack, so both can run at once. **Synthetic data only.**

```bash
make deploy-local                      # build images, migrate, start, run 26 smoke checks
open http://localhost:8080             # the app as a tester sees it
make e2e                               # drive it in real browsers, with a video of every test
make demo                              # example SNAP decisions, with a link to each
open http://localhost:8080/api/docs    # interactive API docs
make deploy-local DEPLOY_BIND=0.0.0.0  # also reachable from other machines on your LAN
make deploy-logs                       # follow API and web logs
make k8s-local                         # the Kubernetes manifests on a throwaway local cluster (docs/architecture/scaling.md)
make smoke                             # re-run the smoke checks
make undeploy-local                    # stop (keeps data); make reset-local also deletes it
```

- Images are tagged with the git commit (`rie-api:<sha>`, `rie-web:<sha>`), so testers can report exactly which build they used.
- Random local secrets are generated on the first run into `.env.deploy`, which is git-ignored.
- Before pushing, run `make check`, `make audit` and `make secrets-scan`. The secret scan also works in a git worktree, and fails if it couldn't read any commit. CI runs the same gates on every pull request.
- After merging `main` into a branch, `make preflight` catches in seconds the two things that otherwise only fail after a full CI run: a second migration head and a stale SNAP page-token digest (plus lint and types). `make land PR=123` waits for a PR's checks and merges it when they're all green.
- The dev stack's API is published on `API_PORT` (default 8000); set `API_PORT=8001 make up` if 8000 is taken by another project.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). All changes to `main` go through pull requests with review. Security issues: see [SECURITY.md](SECURITY.md) — do not open public issues for vulnerabilities.

## License

[Apache License 2.0](LICENSE). PolicyEngine-US (AGPL-3.0) is used only as an optional test oracle in its own container, never imported or distributed: see [docs/licensing.md](docs/licensing.md).
