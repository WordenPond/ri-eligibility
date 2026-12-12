"""Bitemporal policy parameter store (#21).

``parameter_value`` holds each dated, cited value loaded from ``api/params``; ``parameter_load``
records each load and the snapshot it produced. Both are written only by the schema owner
(``python -m app.params load``) and are read-only, deny-by-default under RLS, for the API.
Values are append-only: the bitemporal guard allows only closing ``recorded_period``.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, READ_ONLY, grant_ddl, revoke_ddl

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("parameter_load", "parameter_value")


def upgrade() -> None:
    op.create_table(
        "parameter_load",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "loaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("source_ref", sa.String(64), nullable=True),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("added", sa.Integer(), nullable=False),
        sa.Column("retired", sa.Integer(), nullable=False),
        sa.Column("unchanged", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_parameter_load"),
    )
    op.create_table(
        "parameter_value",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("parameter_id", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("valid_period", pg.DATERANGE(), nullable=False),
        sa.Column(
            "recorded_period",
            pg.TSTZRANGE(),
            server_default=sa.text("tstzrange(now(), NULL, '[)')"),
            nullable=False,
        ),
        sa.Column("value", pg.JSONB(), nullable=False),
        sa.Column("citation_source", sa.Text(), nullable=False),
        sa.Column("citation_url", sa.Text(), nullable=False),
        sa.Column("provenance", sa.String(20), nullable=False),
        sa.Column("approved_by", sa.Text(), nullable=True),
        sa.Column("change_ref", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("load_id", pg.UUID(as_uuid=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_parameter_value"),
        sa.ForeignKeyConstraint(
            ["load_id"], ["parameter_load.id"], name="fk_parameter_value_load_id_parameter_load"
        ),
        sa.CheckConstraint(
            "citation_url LIKE 'https://%'", name="ck_parameter_value_citation_https"
        ),
        sa.CheckConstraint(
            "(provenance = 'reviewed') = (approved_by IS NOT NULL)",
            name="ck_parameter_value_approval_matches",
        ),
    )
    op.create_index("ix_parameter_value_parameter_id", "parameter_value", ["parameter_id"])
    op.create_index("ix_parameter_value_load_id", "parameter_value", ["load_id"])
    # One value per parameter per day, at any point in recorded time.
    op.execute(
        "ALTER TABLE parameter_value ADD CONSTRAINT ex_parameter_value_no_overlap "
        "EXCLUDE USING gist (parameter_id WITH =, valid_period WITH &&, recorded_period WITH &&)"
    )
    op.execute(
        "CREATE TRIGGER tr_parameter_value_bitemporal_guard BEFORE UPDATE OR DELETE ON "
        "parameter_value FOR EACH ROW EXECUTE FUNCTION public.rie_bitemporal_guard()"
    )
    op.execute(
        "CREATE TRIGGER tr_parameter_value_bitemporal_truncate_guard BEFORE TRUNCATE ON "
        "parameter_value FOR EACH STATEMENT EXECUTE FUNCTION public.rie_bitemporal_guard()"
    )
    for table in TABLES:
        for statement in grant_ddl(table, READ_ONLY):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {CONTEXT_POLICY} ON {table} TO {APP_ROLE} "
            "USING (rie_has_context()) WITH CHECK (rie_has_context())"
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {table}")
        op.execute(revoke_ddl(table))
    op.drop_table("parameter_value")
    op.drop_table("parameter_load")
