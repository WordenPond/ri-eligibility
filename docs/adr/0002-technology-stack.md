# 0002. Technology stack

- Status: Accepted
- Date: 2026-12-11

## Context
The maintainers have production experience with this stack (from the TikketQ project). Eligibility systems need strong relational integrity, effective-dated data and a typed API contract.

## Decision
- PostgreSQL (current supported major version) as the system of record.
- Python FastAPI for the API.
- SQLAlchemy 2.0 ORM with Alembic migrations for persistence, kept separate from Pydantic v2 schemas for the API contract. The two are deliberately decoupled so the temporal/versioned storage model can evolve without breaking the API.
- React + TypeScript + Vite frontend.
- Docker Compose for local development and CI. Hosting stays cloud-agnostic until ADR 0004.

## Consequences
SQLModel was considered and rejected: it merges table and API models, which makes temporal and versioned modeling and complex inheritance harder.
