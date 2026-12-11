"""DDL that makes a table bitemporal and append-only. Used by migrations and tests.

The guard trigger allows exactly one kind of UPDATE, closing an open ``recorded_period`` when
a row is superseded. It forbids DELETE unless the session has opted into a legal purge with
``SET LOCAL rie.allow_purge = 'on'``. Exclusion constraints (btree_gist) keep each fact
single-versioned in recorded time and each lineage free of bitemporal overlaps.
"""

GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION rie_bitemporal_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF coalesce(current_setting('rie.allow_purge', true), 'off') = 'on' THEN
      RETURN OLD;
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


def bitemporal_ddl(table: str) -> list[str]:
    """Statements that install the constraints, indexes and guard trigger on ``table``."""
    return [
        f"ALTER TABLE {table} ADD CONSTRAINT ex_{table}_fact_single_version "
        f"EXCLUDE USING gist (fact_id WITH =, recorded_period WITH &&)",
        f"ALTER TABLE {table} ADD CONSTRAINT ex_{table}_lineage_no_overlap "
        f"EXCLUDE USING gist (lineage_id WITH =, valid_period WITH &&, recorded_period WITH &&)",
        f"CREATE INDEX ix_{table}_valid_period ON {table} USING gist (valid_period)",
        f"CREATE TRIGGER tr_{table}_bitemporal_guard BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION rie_bitemporal_guard()",
    ]
