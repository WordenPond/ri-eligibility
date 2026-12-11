# ri-eligibility

[![CI](https://github.com/WordenPond/ri-eligibility/actions/workflows/ci.yml/badge.svg)](https://github.com/WordenPond/ri-eligibility/actions/workflows/ci.yml)
[![CodeQL](https://github.com/WordenPond/ri-eligibility/actions/workflows/codeql.yml/badge.svg)](https://github.com/WordenPond/ri-eligibility/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/WordenPond/ri-eligibility/badge)](https://scorecard.dev/viewer/?uri=github.com/WordenPond/ri-eligibility)

An open-source, people-centric **eligibility & enrollment (E&E) system** implementing Rhode Island's rules for:

- **Medicaid — MAGI** (expansion adults, RIte Care children/families, pregnant individuals, CHIP-funded coverage)
- **Medicaid — Non-MAGI** (aged, blind & disabled; long-term services and supports; spend-down)
- **Medicare-related programs** (Medicare Savings Programs — QMB/SLMB/QI; Part D Extra Help screening; dual-eligible handling)
- **SNAP** (federal 7 CFR 273 rules plus Rhode Island's state options)

The system is built from publicly available law, regulation, and guidance — the Code of Federal Regulations, CMS and FNS guidance, and the Rhode Island Code of Regulations — with every rule traceable to its citation.

> **Not an official State of Rhode Island product.** This project is independent and is not affiliated with, endorsed by, or connected to the RI Executive Office of Health and Human Services (EOHHS), the RI Department of Human Services (DHS), HealthSource RI, or RIBridges. Nothing here is legal advice or an official eligibility determination. To apply for benefits, visit the State's official channels.

## Status

🚧 **Research & design phase.** See [`docs/research/`](docs/research/) for the requirements research and [`docs/adr/`](docs/adr/) for architecture decisions.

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
open http://localhost:5173             # frontend (status page)
curl localhost:8000/healthz            # {"status":"ok"}
open http://localhost:8000/docs        # OpenAPI (non-production only)
make check                             # backend + frontend lint, type check, tests (in containers)
make down
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). All changes to `main` go through pull requests with review. Security issues: see [SECURITY.md](SECURITY.md) — do not open public issues for vulnerabilities.

## License

[Apache License 2.0](LICENSE).
