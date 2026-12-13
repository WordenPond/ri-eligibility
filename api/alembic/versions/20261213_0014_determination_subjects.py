"""Which application a determination decides, and everyone it has facts about (#113).

A determination cannot be changed once recorded, so both are stored when it is made. Existing
rows have no application and nobody besides ``person_id``, which is what the defaults say: no
row is updated.

Revision ID: 0014
Revises: 0013
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "determination",
        sa.Column(
            "other_person_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column("determination", sa.Column("application_id", pg.UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_determination_application_id_application",
        "determination",
        "application",
        ["application_id"],
        ["id"],
    )
    op.create_index("ix_determination_application_id", "determination", ["application_id"])


def downgrade() -> None:
    op.drop_column("determination", "application_id")  # and with it, its key and index
    op.drop_column("determination", "other_person_ids")
