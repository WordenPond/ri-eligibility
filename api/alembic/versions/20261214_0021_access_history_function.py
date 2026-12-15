"""Let "who accessed my record" use its index under row-level security (#178).

``AuditLog.access_history`` filters ``audit_event`` by ``subject_person_ids @> ARRAY[person]``.
There is a GIN index for it (``ix_audit_event_subject``), but under row-level security the API's
role can't use it: PostgreSQL only uses an index for a condition whose operator is leakproof, and
the array operators aren't, so the API reads every partition in full. ``rie_access_history`` runs
with its owner's rights, so the index is usable, and like the table's policy it gives nothing
without an audit context. This mirrors ``rie_audit_writers`` (migration 0020, #156).

Revision ID: 0021
Revises: 0020
"""

from collections.abc import Sequence

from alembic import op
from app.db.privileges import APP_ROLE

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTION = "rie_access_history(uuid)"
HISTORY = """
CREATE FUNCTION rie_access_history(subject uuid) RETURNS SETOF audit_event
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT * FROM audit_event
  WHERE rie_has_context() AND subject_person_ids @> ARRAY[subject]
$$
"""


def upgrade() -> None:
    op.execute(HISTORY)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
