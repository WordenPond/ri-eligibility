"""Record a check for SNAP benefits lost in a past month, and what was found (#171).

``restoration`` is the "accounting system" 7 CFR 273.17(h) and 218-RICR-20-00-1 section 1.19(J)
ask for: one row per month a worker asked to check, insert-only (``rie_immutable_guard``) like a
determination. It never grants eligibility.

Revision ID: 0025
Revises: 0024
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, CONTEXT_POLICY, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "restoration"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "other_person_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("benefit_month", sa.Date(), nullable=False),
        sa.Column("original_determination_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("correct_determination_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("actual_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("correct_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("restorable", sa.Boolean(), nullable=False),
        sa.Column("restored_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("reason", sa.String(30), nullable=False),
        sa.Column("counted_from", sa.Date(), nullable=False),
        sa.Column("lookback_months", sa.Integer(), nullable=False),
        sa.Column("demo", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.CheckConstraint(
            "restored_amount >= 0", name="ck_restoration_restored_amount_not_negative"
        ),
        sa.CheckConstraint(
            "restorable OR restored_amount = 0", name="ck_restoration_not_restorable_is_zero"
        ),
        sa.ForeignKeyConstraint(
            ["application_id"], ["application.id"], name="fk_restoration_application_id_application"
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_restoration_person_id_person"
        ),
        sa.ForeignKeyConstraint(
            ["original_determination_id"],
            ["determination.id"],
            name="fk_restoration_original_determination_id_determination",
        ),
        sa.ForeignKeyConstraint(
            ["correct_determination_id"],
            ["determination.id"],
            name="fk_restoration_correct_determination_id_determination",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_restoration"),
    )
    op.create_index("ix_restoration_application_id", TABLE, ["application_id"])
    op.create_index("ix_restoration_person_id", TABLE, ["person_id"])
    for statement in immutable_ddl(TABLE):
        op.execute(statement)
    for statement in grant_ddl(TABLE, APP_APPEND):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {CONTEXT_POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context()) WITH CHECK (rie_has_context())"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    for statement in immutable_ddl(TABLE, drop=True):
        op.execute(statement)
    op.drop_table(TABLE)
