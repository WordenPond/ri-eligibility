"""The unreviewed figures a determination used, which make it a DEMO MODE decision (#136).

A determination cannot be changed once recorded, so the mark is stored when it is made. No
existing row can have used a draft, because they were refused until now. The default says so, and
no row is updated. Going back loses the mark.

Revision ID: 0015
Revises: 0014
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "determination",
        sa.Column(
            "draft_parameters",
            pg.ARRAY(sa.String(120)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("determination", "draft_parameters")
