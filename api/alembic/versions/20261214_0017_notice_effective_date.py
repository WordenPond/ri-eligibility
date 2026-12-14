"""When a change of benefits takes effect, and which decision ended a period (#131, #157).

``notice_delivery.effective_on``: the day the household was told that its benefits change.
``eligibility_segment.ended_by_determination_id``: the later decision that cut a period short.
Both are empty for every row there is: no notice of a change could be given before, and nothing
was ever cut short by a decision that left someone out.

Revision ID: 0017
Revises: 0016
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FOREIGN_KEY = "fk_eligibility_segment_ended_by_determination_id_determination"


def upgrade() -> None:
    op.add_column("notice_delivery", sa.Column("effective_on", sa.Date(), nullable=True))
    op.add_column(
        "eligibility_segment",
        sa.Column("ended_by_determination_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        FOREIGN_KEY, "eligibility_segment", "determination", ["ended_by_determination_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint(FOREIGN_KEY, "eligibility_segment", type_="foreignkey")
    op.drop_column("eligibility_segment", "ended_by_determination_id")
    op.drop_column("notice_delivery", "effective_on")
