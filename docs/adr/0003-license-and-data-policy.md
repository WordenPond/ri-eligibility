# 0003. License, public repository, and synthetic-data-only policy

- Status: Accepted
- Date: 2026-12-11

## Context
The project should be reusable by states, vendors and civic technologists. 42 CFR 433.112 favors reuse and open standards for Medicaid systems. The system is designed to hold real PII/PHI/FTI in a deployment, but the repository is public.

## Decision
- License: Apache-2.0, which is permissive and includes a patent grant.
- Public GitHub repository. `main` is protected: PRs are required with one approving review and passing CI. The owner can bypass as admin until additional reviewers are added.
- The repository contains **synthetic data only**. Enforcement: `.gitignore`, a pre-commit hook (SSN pattern and secret scan) and gitleaks in CI.

## Consequences
Any dependency must have a license compatible with Apache-2.0 distribution. AGPL dependencies (e.g. PolicyEngine-US) may only be used as external test oracles, not vendored or linked. See the rules-engine research.
