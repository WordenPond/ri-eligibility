"""Whether someone has a military connection can be unknown (decision of 2026-12-28).

``immigration_status.military_connection`` takes no value when nobody said: it exempts a lawful
permanent resident from the five-year wait (8 U.S.C. 1613(b)(2)), so an answer left out must stay
open, never become a no. Rows recorded before keep their true or false; evidence is never updated.

The downgrade refuses, and changes nothing, once a row holds no value: the older schema would have
to turn "unknown" into an answer.

Revision ID: 0040
Revises: 0039
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "immigration_status"

REFUSE_UNKNOWN = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM immigration_status WHERE military_connection IS NULL) THEN
    RAISE EXCEPTION 'a military connection is recorded as unknown; '
      'downgrading would turn it into an answer';
  END IF;
END $$
"""


def upgrade() -> None:
    op.alter_column(TABLE, "military_connection", nullable=True)


def downgrade() -> None:
    op.execute(REFUSE_UNKNOWN)
    op.alter_column(TABLE, "military_connection", nullable=False)
