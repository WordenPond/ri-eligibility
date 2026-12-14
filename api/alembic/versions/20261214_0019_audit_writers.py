"""Find who recorded a row of evidence, from the audit log (#156).

``rie_audit_writers`` gives the actor of each event that wrote one of these rows, and nothing
else. It runs with its owner's rights: under row-level security the API's own role can't use an
index on an array, because the operator isn't leakproof, and would read the whole log. Like the
policy on the table, it gives nothing without an audit context.

Revision ID: 0019
Revises: 0018
"""

from collections.abc import Sequence

from alembic import op
from app.db.privileges import APP_ROLE

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTION = "rie_audit_writers(uuid[])"
WRITERS = """
CREATE FUNCTION rie_audit_writers(written uuid[]) RETURNS TABLE (row_id uuid, actor_id text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT DISTINCT ON (r.id) r.id, e.actor_id::text
  FROM audit_event e CROSS JOIN LATERAL unnest(e.resource_ids) AS r(id)
  WHERE rie_has_context()
    AND e.resource_ids && written
    AND r.id = ANY (written)
    AND e.action IN ('create', 'update', 'delete')
  ORDER BY r.id, e.seq
$$
"""


def upgrade() -> None:
    op.execute("CREATE INDEX ix_audit_event_resource ON audit_event USING gin (resource_ids)")
    op.execute(WRITERS)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute("DROP INDEX ix_audit_event_resource")
