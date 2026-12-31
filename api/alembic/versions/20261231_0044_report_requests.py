"""Reports counted outside the processes that serve pages, and kept (#399): docs/architecture/reports.md.

A report asked for is a ``report_request``; the ``reports`` worker counts it and keeps the result
as its ``report_count``. Both are insert-only and about nobody, like ``report_run``, so their
policy asks only for a context: the permission ``report:run`` is the gate.

Revision ID: 0044
Revises: 0043
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("report_request", "report_count")
POLICY = "rie_context"


def upgrade() -> None:
    op.create_table(
        "report_request",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("report", sa.String(40), nullable=False),
        sa.Column("since", sa.Date(), nullable=False),
        sa.Column("until", sa.Date(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("keep", sa.Boolean(), nullable=False),
        sa.Column(
            "updates_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("report_run.id", name="fk_report_request_updates_id_report_run"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_report_request"),
    )
    op.create_index(
        "ix_report_request_period", "report_request", ["report", "since", "until", "created_at"]
    )
    op.create_table(
        "report_count",
        sa.Column(
            "request_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("report_request.id", name="fk_report_count_request_id_report_request"),
            nullable=False,
        ),
        sa.Column("content", pg.JSONB(), nullable=True),
        sa.Column("refused", sa.String(60), nullable=True),
        sa.Column(
            "run_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("report_run.id", name="fk_report_count_run_id_report_run"),
            nullable=True,
        ),
        sa.Column("release_ref", sa.String(64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("request_id", name="pk_report_count"),
    )
    for table in TABLES:
        for statement in immutable_ddl(table):
            op.execute(statement)
        for statement in grant_ddl(table, APP_APPEND):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {POLICY} ON {table} TO {APP_ROLE} "
            "USING (rie_has_context()) WITH CHECK (rie_has_context())"
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY {POLICY} ON {table}")
        op.execute(revoke_ddl(table))
        for statement in immutable_ddl(table, drop=True):
            op.execute(statement)
        op.drop_table(table)
