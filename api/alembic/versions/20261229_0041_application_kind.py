"""Which kind of application it is, where kinds share a program (#42):
docs/architecture/one-application.md.

``application.kind``: ``ead`` or ``ltss``, which are one program. They were told apart by the
answers their applicant has on record, which can't tell when one person asks for both on one
application. It is empty for every other program, and for those filed before this, which are still
told apart by their answers.

Revision ID: 0041
Revises: 0040
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0041"
down_revision: str | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application"
CHECK = "ck_application_kind"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("kind", sa.String(10), nullable=True))
    op.create_check_constraint(
        op.f(CHECK),
        TABLE,
        "kind IS NULL OR (kind IN ('ead', 'ltss') AND program = 'non_magi_medicaid')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.drop_column(TABLE, "kind")
