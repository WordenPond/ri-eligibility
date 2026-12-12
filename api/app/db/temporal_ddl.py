"""DDL that makes a table bitemporal and append-only. Used by migrations and tests.

The guard trigger allows exactly one kind of UPDATE, closing an open ``recorded_period`` when
a row is superseded. It forbids DELETE and TRUNCATE unless the session has opted into a legal
purge with ``SET LOCAL rie.allow_purge = 'on'``. Exclusion constraints (btree_gist) keep each fact
single-versioned in recorded time and each lineage free of bitemporal overlaps.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.sql.schema import SchemaItem

GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION rie_bitemporal_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
    IF coalesce(current_setting('rie.allow_purge', true), 'off') = 'on' THEN
      RETURN OLD;  -- NULL for TRUNCATE (statement-level), which is ignored
    END IF;
    RAISE EXCEPTION 'bitemporal table %: rows are append-only (delete forbidden)', TG_TABLE_NAME
      USING ERRCODE = 'restrict_violation';
  END IF;

  IF (to_jsonb(NEW) - 'recorded_period') IS DISTINCT FROM (to_jsonb(OLD) - 'recorded_period') THEN
    RAISE EXCEPTION 'bitemporal table %: only recorded_period may change', TG_TABLE_NAME
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NOT upper_inf(OLD.recorded_period) THEN
    RAISE EXCEPTION 'bitemporal table %: superseded versions are immutable', TG_TABLE_NAME
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF lower(NEW.recorded_period) IS DISTINCT FROM lower(OLD.recorded_period)
     OR upper_inf(NEW.recorded_period) THEN
    RAISE EXCEPTION 'bitemporal table %: may only close recorded_period', TG_TABLE_NAME
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END;
$$;
"""

DROP_GUARD_FUNCTION = "DROP FUNCTION IF EXISTS rie_bitemporal_guard()"


def bitemporal_ddl(table: str, schema: str | None = None) -> list[str]:
    """Statements that install the constraints, indexes and guard trigger on ``table``
    (in ``schema`` if given; names stay unqualified)."""
    target = f"{schema}.{table}" if schema else table
    return [
        f"ALTER TABLE {target} ADD CONSTRAINT ex_{table}_fact_single_version "
        f"EXCLUDE USING gist (fact_id WITH =, recorded_period WITH &&)",
        f"ALTER TABLE {target} ADD CONSTRAINT ex_{table}_lineage_no_overlap "
        f"EXCLUDE USING gist (lineage_id WITH =, valid_period WITH &&, recorded_period WITH &&)",
        f"CREATE INDEX ix_{table}_valid_period ON {target} USING gist (valid_period)",
        f"CREATE TRIGGER tr_{table}_bitemporal_guard BEFORE UPDATE OR DELETE ON {target} "
        f"FOR EACH ROW EXECUTE FUNCTION public.rie_bitemporal_guard()",
        # Row triggers do not fire on TRUNCATE, so guard it separately.
        f"CREATE TRIGGER tr_{table}_bitemporal_truncate_guard BEFORE TRUNCATE ON {target} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION public.rie_bitemporal_guard()",
    ]


def bitemporal_columns() -> list[sa.Column[object]]:
    """Columns every evidence table needs, for use in hand-written migrations.

    Keep in sync with :class:`app.db.temporal.BitemporalMixin` (the schema drift test checks).
    """
    return [
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("fact_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("lineage_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("valid_period", pg.DATERANGE(), nullable=False),
        sa.Column(
            "recorded_period",
            pg.TSTZRANGE(),
            nullable=False,
            server_default=sa.text("tstzrange(now(), NULL, '[)')"),
        ),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("verification_status", sa.String(30), nullable=False),
        sa.Column("reported_by_person_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("reported_on", sa.Date(), nullable=True),
        sa.Column("change_reason", sa.Text(), nullable=True),
    ]


def bitemporal_table_args(table: str) -> list[SchemaItem]:
    """Named checks and indexes matching the mixin, for ``op.create_table``."""
    return [
        sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
        sa.CheckConstraint("NOT isempty(valid_period)", name=f"ck_{table}_valid_period_not_empty"),
        sa.CheckConstraint(
            "NOT lower_inf(valid_period)", name=f"ck_{table}_valid_period_has_start"
        ),
    ]


def bitemporal_indexes(table: str, schema: str | None = None) -> list[str]:
    # Index names follow the models' naming convention, whose column labels include the schema.
    target = f"{schema}.{table}" if schema else table
    label = f"{schema}_{table}" if schema else table
    return [
        f"CREATE INDEX ix_{label}_fact_id ON {target} (fact_id)",
        f"CREATE INDEX ix_{label}_lineage_id ON {target} (lineage_id)",
    ]


IMMUTABLE_FUNCTION = """
CREATE OR REPLACE FUNCTION rie_immutable_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP IN ('DELETE', 'TRUNCATE')
     AND coalesce(current_setting('rie.allow_purge', true), 'off') = 'on' THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'table %: rows are immutable (% forbidden)', TG_TABLE_NAME, lower(TG_OP)
    USING ERRCODE = 'restrict_violation';
END;
$$;
"""


def immutable_ddl(table: str, *, drop: bool = False) -> list[str]:
    """Triggers making ``table`` insert-only (purge flag allows DELETE/TRUNCATE)."""
    names = (f"tr_{table}_immutable", f"tr_{table}_immutable_truncate")
    if drop:
        return [f"DROP TRIGGER IF EXISTS {n} ON {table}" for n in names]
    return [
        f"CREATE TRIGGER {names[0]} BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION rie_immutable_guard()",
        f"CREATE TRIGGER {names[1]} BEFORE TRUNCATE ON {table} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION rie_immutable_guard()",
    ]
