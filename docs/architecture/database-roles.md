# Database roles and privileges

Issue #20 (part 1). Code: `api/app/db/privileges.py` (the spec), `api/app/db/roles.py` (login role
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
- **`audit_event`, `address`, and the anchor tables:** SELECT and INSERT.
- **`fact_type`:** SELECT only. Registration is a deploy step run by the owner.
- **`alembic_version`:** nothing.
- **Never:** DELETE, TRUNCATE, DDL, `session_replication_role`, or disabling triggers.
- **Audit partitions:** created only through `rie_audit_ensure_partition`, a `SECURITY DEFINER`
  function with a pinned `search_path`. PUBLIC may not execute it.

The triggers stay as a second layer: they stop even the owner from rewriting evidence or the audit
log by accident.

## Rules for new tables

1. Add the table to `TABLE_PRIVILEGES` with the narrowest `TableGrant` the code needs.
2. Its migration calls `grant_ddl(table, <grant>)`. Migrations keep their own frozen copy of the
   grants, so a later change to the spec never rewrites history.
3. `test_privileges.py` fails if a table has no decision, or if the live grants differ from the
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

## Next (#20)

Row-level security policies and FTI isolation build on this: they only bind a role that is not the
owner.
