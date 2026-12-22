"""Record who completed a draft (#42): docs/architecture/application-drafts.md.

``application_draft.closed_by`` keeps the actor id of whoever filed the application or threw the
draft away. Before this, the row named only who created it and who last saved it, and who closed
it was only on the closing audit event. Drafts already closed take it from that event (the
latest ``update`` of the row that wrote ``closed_at``); audit fails closed, so every closed draft
has one, and the migration stops rather than guess if one doesn't.

Every closed draft must now name who closed it, and an open one must not.

Revision ID: 0033
Revises: 0030
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.db.privileges import APP_ROLE

revision: str = "0033"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application_draft"
# Named twice over by the metadata naming convention when 0029 created it.
CHECK = "ck_application_draft_ck_application_draft_open_or_erased"

OPEN_OR_ERASED = (
    "(closed_at IS NULL AND closed_as IS NULL AND content_ciphertext IS NOT NULL"
    " AND names_ciphertext IS NOT NULL AND content_digest IS NOT NULL)"
    " OR (closed_at IS NOT NULL AND closed_as IN ('filed', 'discarded')"
    " AND content_ciphertext IS NULL AND names_ciphertext IS NULL"
    " AND content_digest IS NULL)"
)
OPEN_OR_ERASED_BY = (
    "(closed_at IS NULL AND closed_as IS NULL AND closed_by IS NULL"
    " AND content_ciphertext IS NOT NULL AND names_ciphertext IS NOT NULL"
    " AND content_digest IS NOT NULL)"
    " OR (closed_at IS NOT NULL AND closed_as IN ('filed', 'discarded') AND closed_by IS NOT NULL"
    " AND content_ciphertext IS NULL AND names_ciphertext IS NULL"
    " AND content_digest IS NULL)"
)

# The closing event of each closed draft: its actor completed it.
BACKFILL = f"""
UPDATE {TABLE} AS d
SET closed_by = (
    SELECT e.actor_id FROM audit_event AS e
    WHERE e.resource_type = '{TABLE}'
      AND e.action = 'update'
      AND d.submission_key = ANY (e.resource_ids)
      AND 'closed_at' = ANY (e.fields)
    ORDER BY e.seq DESC
    LIMIT 1
)
WHERE d.closed_at IS NOT NULL
"""  # noqa: S608 (built from constants only)

NONE_UNKNOWN = f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {TABLE} WHERE closed_at IS NOT NULL AND closed_by IS NULL) THEN
    RAISE EXCEPTION 'a closed application_draft has no closing audit event to say who closed it';
  END IF;
END $$
"""  # noqa: S608 (built from constants only)


def _replace_check(condition: str) -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {CHECK}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {CHECK} CHECK ({condition})")


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("closed_by", sa.String(200), nullable=True))
    op.execute(BACKFILL)
    op.execute(NONE_UNKNOWN)
    _replace_check(OPEN_OR_ERASED_BY)
    op.execute(f"GRANT UPDATE (closed_by) ON TABLE {TABLE} TO {APP_ROLE}")


def downgrade() -> None:
    # Who closed each draft stays on its closing audit event, which this keeps.
    op.execute(f"REVOKE UPDATE (closed_by) ON TABLE {TABLE} FROM {APP_ROLE}")
    _replace_check(OPEN_OR_ERASED)
    op.drop_column(TABLE, "closed_by")
