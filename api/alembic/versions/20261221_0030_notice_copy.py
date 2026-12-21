"""A notice given to an authorized representative, as their copy (#42):
docs/architecture/authorized-representatives.md.

``notice_delivery.representative_lineage_id`` names the designation (a ``person_fact`` lineage of
type ``authorized_representative``) whose copy was given; none when the household was given it.
The table stays insert-only.

Revision ID: 0030
Revises: 0029
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "notice_delivery",
        sa.Column("representative_lineage_id", pg.UUID(as_uuid=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("notice_delivery", "representative_lineage_id")
