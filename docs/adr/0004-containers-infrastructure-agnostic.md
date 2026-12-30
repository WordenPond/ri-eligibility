# 0004. Containers on open standards, so that any infrastructure can run it

- Status: Accepted
- Date: 2026-12-26

## Context
The goal is a full open-source replacement for RIBridges (project owner, 2026-12-26). Who will run
it, and where, is the State's to decide. Waiting for that choice (#10) held up work that doesn't
depend on it, such as batch jobs, document storage and monitoring.

The API and the web app already ship as container images, and ADR 0002 keeps the code
cloud-agnostic.

## Decision
- **Every part we ship runs as a container** (project owner, 2026-12-26). The same images run on a
  developer's machine, in tests and in a real deployment. Only configuration differs.
- **We depend on open standards, never on one provider's own service:**

  | Need | What we depend on |
  |---|---|
  | Database | Standard PostgreSQL, with no provider's extensions. In a container or run by the operator |
  | Batch jobs | The API image with another command. Work waiting is kept in PostgreSQL, not in a separate message broker |
  | Files, and audit copies that can't be rewritten | The S3 API, with object lock |
  | Sign-in | OpenID Connect (ADR 0007) |
  | Encryption keys | The `KeyProvider` interface (`app/core/crypto.py`). An operator's key service plugs in there |
  | Metrics and traces | OpenTelemetry |

- **Docker Compose** stays for development, tests and human testing. A real deployment gets
  **Kubernetes** manifests, because every large provider and an operator's own data center can run
  them.
- **Containers keep nothing.** State lives in PostgreSQL and file storage, so that any copy can be
  stopped or added.

Only the images, PostgreSQL, OpenID Connect and the `KeyProvider` interface exist today, and keys
still come from environment variables. The rest of the table says how each part is to be built.

## Consequences
- Building no longer waits for a hosting choice. **Where it runs stays open (#10).**
- **Containers don't make a deployment compliant.** Wherever it runs has to meet IRS Pub 1075, CMS
  ARC-AMPE and SSA's requirements (research 05 part B). That limits the State's choices, not ours.
- The operator is responsible for the database's failover, backups and tested restores. A single
  database container, as in our Compose files, is never enough for real data.
- We give up some convenience of providers' own queues, functions and databases.
- Nothing is deployed anywhere by this decision.
