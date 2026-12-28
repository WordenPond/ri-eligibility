# Database roles and privileges

Issue #20. Code: `api/app/db/privileges.py` (the spec), `api/app/db/roles.py` (login role
setup), migration `0009`. Tests: `api/tests/test_privileges.py`.

## Why

If the API connects as the schema owner or a superuser, every database-level safeguard depends on
the application code behaving:

- **The purge flag:** the evidence guard triggers allow DELETE and TRUNCATE once a session sets
  `rie.allow_purge`, and any session can set it.
- **Audit partitions:** an owner can drop them, or disable the triggers.
- **Row-level security:** owners and superusers bypass it entirely.

A compromised or buggy API should not be able to destroy evidence or the audit trail (AC-6 least
privilege, AU-9 protection of audit information, SI-7 integrity).

## Roles

| Role | Used by | Can |
|---|---|---|
| Schema owner (`MIGRATION_DATABASE_URL`) | `alembic`, `python -m app.db.roles`, `python -m app.facts sync` | Everything: DDL, the purge flag (legal-hold purges), retention drops of audit partitions |
| `rie_app` (NOLOGIN group) | Holds the API's privileges | Exactly `TABLE_PRIVILEGES` |
| API login role, e.g. `rie_api` (`DATABASE_URL`) | The API, and the test suite | Inherits `rie_app`; not a superuser, no BYPASSRLS, owns nothing |

What `rie_app` may do:

- **Evidence tables:** SELECT and INSERT, plus UPDATE of `recorded_period` only. The guard
  trigger further limits that to closing an open period.
- **`person`:** UPDATE of `status` and `merged_into_person_id` only (merge and unmerge).
- **`identity_link`:** UPDATE of `unlinked_at` and `unlink_reason` only.
- **`audit_event`, `address`, `application`, `application_person` and the anchor tables:** SELECT
  and INSERT.
- **`fact_type`:** SELECT only. Registration is a deploy step run by the owner.
- **`alembic_version`:** nothing.
- **Never:** DELETE, TRUNCATE, DDL, `session_replication_role`, or disabling triggers.
- **Audit partitions:** created only through `rie_audit_ensure_partition`, a `SECURITY DEFINER`
  function with a pinned `search_path`. PUBLIC may not execute it.
- **Who wrote a row:** `rie_audit_writers`, the same kind of function, gives the actor ids of the
  audit events that wrote these rows, and nothing without an audit context (#156). Under row-level
  security the API's role can't use an index on an array column and would read the whole log.
- **Who accessed a record:** `rie_access_history`, the same kind of function again, gives the audit
  events about one person, and nothing without an audit context (#178). It returns only what the
  table's policy would, but through the index.
- **Which decisions name someone:** `rie_determinations_naming`, the same kind of function, gives
  the ids of the decisions with facts about a person who isn't the one who applied, and none for
  someone outside the caller's scope (migration 0040). The decisions themselves are then read under
  the table's own policy.

- **What changed, for the work queue:** `rie_mark_work`, the function of the triggers on every table the
  queues read, writes `work_mark` with its owner's rights (migration 0041). Nobody may call it, and the
  API may only read what it wrote ([work-queue.md](work-queue.md)).

The triggers stay as a second layer: they stop even the owner from rewriting evidence or the audit
log by accident.

## Rules for new tables

1. Add the table to `TABLE_PRIVILEGES` with the narrowest `TableGrant` the code needs.
2. Its migration calls `grant_ddl(table, <grant>)`. Migrations keep their own frozen copy of the
   grants, so a later change to the spec never rewrites history.
3. Add it to `MARKS` or `NOT_MARKED` in `app/db/work_marks.py` ([work-queue.md](work-queue.md#a-new-table)).
4. `test_privileges.py` fails if a table has no decision, or if the live grants differ from the
   spec, column by column.

## Setup

- **Migrate step:** `alembic upgrade head && python -m app.db.roles && python -m app.facts sync`,
  run as the owner. `app.db.roles` reads the API's user and password from `DATABASE_URL`, creates
  or updates the login role, and puts it in `rie_app`. It is idempotent, so running it again with
  a new password rotates the password. It never prints the password.
- **Production:** settings refuse to start unless `MIGRATION_DATABASE_URL` is set and names a
  different user from `DATABASE_URL`. Elsewhere the owner URL defaults to `DATABASE_URL`.
- **Local defaults:**
  - dev stack: `rie_api` / `rie_api_local_dev`;
  - `make deploy-local`: a random `DEPLOY_APP_DB_PASSWORD` in `.env.deploy`, and the API
    container never receives the owner's password;
  - CI: `rie_api` / `rie_api_ci_only`.
- **Tests:** they run as the API role, so a missing grant fails a test rather than production.
  Fixtures use the owner only to purge between tests, to register fact types, and to test the
  triggers against the owner itself.

## Connections

Each API process keeps two pools, both as the API's role:

| Pool | Used by | Settings (default) |
|---|---|---|
| `get_engine` | Requests, batch jobs | `DB_POOL_SIZE` (5) + `DB_MAX_OVERFLOW` (10) |
| `get_audit_engine` | The audit log only | `AUDIT_POOL_SIZE` (5) |

- **Why two:** a request writes audit events while it still holds its own connection
  ([audit-log.md](audit-log.md#storage-and-integrity)). From one pool, enough requests at once
  each hold one and wait for another that never comes free. **Code that holds a connection must
  never take a second one from the same pool.**
- **How many in all:** up to 20 for each process, by default. Processes times that has to stay
  below Postgres's `max_connections` (100 unless changed), with room for migrations and jobs.
- **When all are taken** a request waits `DB_POOL_TIMEOUT_SECONDS` (30), then fails.
- The audit log writes one event at a time whatever the size of its pool, because the hash chain
  is in order. A bigger pool doesn't make it faster.

## Row-level security (deny by default)

Every table the API uses has row-level security enabled, with exactly one policy for `rie_app`.
It is not forced, so the schema owner (migrations, retention) is not bound.

- **`rie_context`** (all tables): rows are visible and writable only while a context is set
  (`rie_has_context()`). A code path that forgets to bind an audit context gets an empty table
  and a refused insert, not someone else's data.
- **`rie_fti`** (`fti` schema): additionally requires FTI access (`rie_fti_allowed()`).

The context reaches Postgres through `app/db/context.py`.

- **What it sets:** before each statement, the current `AuditContext` is applied as
  transaction-local settings `rie.actor`, `rie.purpose` and `rie.fti`.
- **When:** only when the context differs from what this transaction last saw. Entering or
  leaving `acting_as(...)` takes effect at the very next statement, even mid-transaction.
- **Resets:** the cached value is cleared at each transaction start and after a savepoint
  rollback, because both discard the settings.

Whose records each user may see (assisters the people they filed for, policy administrators
nobody) is a further setting, `rie.scope`, read by every policy on a table about people:
[record-scope.md](record-scope.md) (#20).

## Federal tax information (FTI)

IRS data (IRC 6103(l)(7) and (l)(21), for example income from the Federal Data Services Hub) is
kept apart, as IRS Pub 1075 requires for integrated eligibility systems.

- **Where it is stored:** only in the `fti` schema: `fti.fti_income`, and the snapshot and trace
  of a determination that used it, `fti.fti_determination` ([determinations.md](determinations.md#federal-tax-information), #88). Every public
  evidence table carries `CHECK (source <> 'fdsh_irs')`, and `fti_income` requires the IRS source,
  so FTI cannot be commingled even by the owner.
- **Who may see it:** `authorize` grants FTI access only when the user's roles include
  `fti:read` and the purpose is in `FTI_PURPOSES`.
  - `fti:read`: eligibility workers and supervisors; never assisters, policy admins or auditors.
  - `FTI_PURPOSES`: eligibility determination and appeal. This is a design choice; confirm it
    against Pub 1075 and the State's safeguard agreement.
  - `AuditContext` refuses FTI access for any other purpose.
- **How it is enforced:** RLS hides FTI rows from everyone else, including direct queries.
  `FinancialEvidence` stores IRS-sourced income in the FTI table, refuses to record it without
  access, and includes it in `incomes_of` only for contexts with access.
- **Auditing:** reads and writes of FTI rows carry the `fti` data class.
- **Existing rows:** migration 0010 moved any IRS-sourced income out of `income`, and its
  downgrade moves it back.

Still for a real deployment:

- separate encryption keys per code authority;
- labeling FTI in screens, notices and exports;
- the training and background attestations behind `fti:read`.
