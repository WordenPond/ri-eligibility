# Security Policy

## Reporting a vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Report privately via GitHub's [private vulnerability reporting](../../security/advisories/new) for this repository. Include steps to reproduce, affected components, and impact. We aim to acknowledge reports within 5 business days.

## Data handling rules for this public repository

This system is designed to eventually process highly sensitive data — personally identifiable information (PII), protected health information (PHI), and federal tax information (FTI). This repository is **public**, so:

- **Never commit real applicant, beneficiary, or case data** — not in code, fixtures, logs, screenshots, issues, or PR descriptions.
- Use only **synthetic data** (generated fixtures under `api/tests/fixtures/synthetic/`). Synthetic SSNs must use ranges SSA never issues: area `000` or `666`, or area `900–999` with group `01–49` (so they can never match a real IRS ITIN).
- **Never commit secrets** (API keys, credentials, certificates, connection strings). Use `.env` files (git-ignored) or a secrets manager. CI runs secret scanning on every PR.
- Do not commit interface specifications or credentials that are restricted by a federal or state data-sharing agreement (e.g. non-public Federal Data Services Hub, SSA, or IRS materials).

If you believe sensitive data has been committed, report it privately as above — do not draw attention to it publicly. Maintainers will purge it from history and rotate any affected secrets.

## Compliance targets (design goals)

The architecture targets controls from HIPAA Security Rule, CMS ARC-AMPE (successor to MARS-E), IRS Publication 1075, 7 CFR 272.1(c) (SNAP confidentiality), and NIST SP 800-53 Rev. 5 (moderate baseline). See `docs/research/` and `docs/adr/` for details. This open-source project does not, by itself, constitute a compliant or authorized system; any deployment holding real data requires its own security authorization.

## Data protection in code

High-risk identifiers are encrypted at the field level (AES-256-GCM, context-bound) and looked up through a keyed blind index. The app refuses to start without keys, and production refuses synthetic identifiers. Evidence tables are append-only, enforced by the database. See [docs/architecture/person-identity.md](docs/architecture/person-identity.md) and [docs/architecture/bitemporal-evidence.md](docs/architecture/bitemporal-evidence.md).
