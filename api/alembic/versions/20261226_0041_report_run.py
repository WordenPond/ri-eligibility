"""Federal reports as they were run to be submitted (#334, ADR 0012): docs/architecture/reports.md.

Totals only, about nobody, so its policy asks only for a context: the permission ``report:run`` is
the gate. Insert-only.

Revision ID: 0039
Revises: 0038
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "report_run"
POLICY = "rie_context"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("report", sa.String(40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("since", sa.Date(), nullable=False),
        sa.Column("until", sa.Date(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("params_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("release_ref", sa.String(64), nullable=True),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("content", pg.JSONB(), nullable=False),
        sa.Column(
            "updates_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("report_run.id", name="fk_report_run_updates_id_report_run"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_report_run"),
    )
    op.create_index("ix_report_run_created_at", TABLE, ["created_at"])
    for statement in immutable_ddl(TABLE):
        op.execute(statement)
    for statement in grant_ddl(TABLE, APP_APPEND):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context()) WITH CHECK (rie_has_context())"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    for statement in immutable_ddl(TABLE, drop=True):
        op.execute(statement)
    op.drop_table(TABLE)
