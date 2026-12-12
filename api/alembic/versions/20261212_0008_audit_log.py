"""Audit log: monthly-partitioned, append-only, hash-chained audit_event.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-12
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = """
CREATE TABLE audit_event (
    seq bigint NOT NULL,
    occurred_at timestamptz NOT NULL,
    event_id uuid NOT NULL,
    actor_id varchar(200) NOT NULL,
    actor_type varchar(30) NOT NULL,
    on_behalf_of varchar(200),
    action varchar(30) NOT NULL,
    purpose varchar(30) NOT NULL,
    reason text,
    resource_type varchar(64) NOT NULL,
    resource_ids uuid[] NOT NULL,
    subject_person_ids uuid[] NOT NULL,
    data_classes varchar(20)[] NOT NULL,
    fields varchar(64)[] NOT NULL,
    outcome varchar(30) NOT NULL,
    request_id varchar(64),
    client_ip inet,
    prev_hash bytea,
    hash bytea NOT NULL,
    CONSTRAINT pk_audit_event PRIMARY KEY (seq, occurred_at),
    CONSTRAINT ck_audit_event_break_the_glass_reason
        CHECK (purpose <> 'break_the_glass' OR coalesce(length(trim(reason)), 0) > 0)
) PARTITION BY RANGE (occurred_at)
"""

# Everything but the chain columns, in a fixed order, as text. Runs with TimeZone=UTC so the
# timestamp renders the same regardless of the session's settings.
CANONICAL = """
CREATE FUNCTION rie_audit_canonical(e audit_event) RETURNS text
LANGUAGE sql STABLE SET TimeZone = 'UTC' AS $$
  SELECT jsonb_build_array(
    e.seq, e.occurred_at, e.event_id, e.actor_id, e.actor_type, e.on_behalf_of, e.action,
    e.purpose, e.reason, e.resource_type, e.resource_ids, e.subject_person_ids,
    e.data_classes, e.fields, e.outcome, e.request_id, host(e.client_ip)
  )::text
$$
"""

# Serializes writers with a transaction-scoped advisory lock, so seq order is chain order.
# Audit rows are written in their own short transactions (app/services/audit.py).
CHAIN = """
CREATE FUNCTION rie_audit_chain() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('rie_audit_chain'));
  NEW.seq := nextval('audit_event_seq');
  SELECT hash INTO NEW.prev_hash FROM audit_event ORDER BY seq DESC LIMIT 1;
  NEW.hash := sha256(coalesce(NEW.prev_hash, '\\x'::bytea)
                     || convert_to(rie_audit_canonical(NEW), 'UTF8'));
  RETURN NEW;
END;
$$
"""

# Returns the rows that fail: a hash that doesn't match the content, or a prev_hash that
# doesn't match the row before. The first remaining row's link isn't checked, so dropping
# expired partitions (retention) doesn't break verification.
VERIFY = """
CREATE FUNCTION rie_audit_verify() RETURNS TABLE (seq bigint, problem text)
LANGUAGE plpgsql STABLE AS $$
DECLARE
  e audit_event;
  previous bytea;
  first boolean := true;
BEGIN
  FOR e IN SELECT * FROM audit_event ORDER BY audit_event.seq LOOP
    IF NOT first AND e.prev_hash IS DISTINCT FROM previous THEN
      seq := e.seq; problem := 'broken link'; RETURN NEXT;
    END IF;
    IF e.hash IS DISTINCT FROM sha256(coalesce(e.prev_hash, '\\x'::bytea)
                                      || convert_to(rie_audit_canonical(e), 'UTF8')) THEN
      seq := e.seq; problem := 'content changed'; RETURN NEXT;
    END IF;
    previous := e.hash;
    first := false;
  END LOOP;
END;
$$
"""

# Creates the month's partition if missing, with the insert-only guard on the partition
# itself (statement-level TRUNCATE triggers are not inherited from the parent).
ENSURE_PARTITION = """
CREATE FUNCTION rie_audit_ensure_partition(month date) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
  start date := date_trunc('month', month)::date;
  name text := format('audit_event_y%sm%s', to_char(start, 'YYYY'), to_char(start, 'MM'));
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('rie_audit_partition'));
  IF to_regclass(name) IS NULL THEN
    EXECUTE format(
      'CREATE TABLE %I PARTITION OF audit_event FOR VALUES FROM (%L) TO (%L)',
      name,
      start::timestamp AT TIME ZONE 'UTC',
      (start + interval '1 month')::timestamp AT TIME ZONE 'UTC'
    );
    EXECUTE format(
      'CREATE TRIGGER %I BEFORE TRUNCATE ON %I '
      'FOR EACH STATEMENT EXECUTE FUNCTION rie_immutable_guard()',
      'tr_' || name || '_immutable_truncate', name
    );
  END IF;
  RETURN name;
END;
$$
"""


def upgrade() -> None:
    op.execute("CREATE SEQUENCE audit_event_seq AS bigint")
    op.execute(TABLE)
    op.execute("CREATE INDEX ix_audit_event_subject ON audit_event USING gin (subject_person_ids)")
    op.execute("CREATE INDEX ix_audit_event_actor ON audit_event (actor_id, occurred_at)")
    for ddl in (CANONICAL, CHAIN, VERIFY, ENSURE_PARTITION):
        op.execute(ddl)
    op.execute(
        "CREATE TRIGGER tr_audit_event_chain BEFORE INSERT ON audit_event "
        "FOR EACH ROW EXECUTE FUNCTION rie_audit_chain()"
    )
    # Insert-only (rie_immutable_guard from 0005): row triggers are inherited by partitions.
    op.execute(
        "CREATE TRIGGER tr_audit_event_immutable BEFORE UPDATE OR DELETE ON audit_event "
        "FOR EACH ROW EXECUTE FUNCTION rie_immutable_guard()"
    )
    op.execute(
        "CREATE TRIGGER tr_audit_event_immutable_truncate BEFORE TRUNCATE ON audit_event "
        "FOR EACH STATEMENT EXECUTE FUNCTION rie_immutable_guard()"
    )


def downgrade() -> None:
    # The canonical function takes the table's row type, so it goes before the table.
    op.execute("DROP TRIGGER tr_audit_event_chain ON audit_event")
    for fn in (
        "rie_audit_ensure_partition(date)",
        "rie_audit_verify()",
        "rie_audit_chain()",
        "rie_audit_canonical(audit_event)",
    ):
        op.execute(f"DROP FUNCTION {fn}")
    op.execute("DROP TABLE audit_event")  # partitions go with it
    op.execute("DROP SEQUENCE audit_event_seq")
