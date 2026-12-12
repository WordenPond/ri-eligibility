"""Immutable determinations and bitemporal eligibility segments (#23).

``determination`` is insert-only (``rie_immutable_guard``). ``eligibility_segment`` follows
the bitemporal guard: only ``recorded_period`` may be closed, and current segments of one
person and program never overlap. Both are deny-by-default under RLS.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import (
    APP_APPEND,
    APP_ROLE,
    CONTEXT_POLICY,
    EVIDENCE,
    grant_ddl,
    revoke_ddl,
)
from app.db.temporal_ddl import immutable_ddl

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GRANTS = {"determination": APP_APPEND, "eligibility_segment": EVIDENCE}


def upgrade() -> None:
    op.create_table(
        "determination",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("program", sa.String(30), nullable=False),
        sa.Column("rule_id", sa.String(120), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("dates", pg.JSONB(), nullable=False),
        sa.Column("evidence_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("params_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("param_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("release_ref", sa.String(64), nullable=True),
        sa.Column("ruleset_fingerprint", sa.String(64), nullable=False),
        sa.Column("input_type", sa.String(200), nullable=False),
        sa.Column("input_snapshot", pg.JSONB(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("reason_codes", pg.ARRAY(sa.String(40)), nullable=False),
        sa.Column("trace", pg.JSONB(), nullable=False),
        sa.Column("trace_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_determination_person_id_person"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_determination"),
    )
    op.create_index("ix_determination_person_id", "determination", ["person_id"])
    op.create_table(
        "eligibility_segment",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("program", sa.String(30), nullable=False),
        sa.Column("eligibility_group", sa.String(40), nullable=True),
        sa.Column("period", pg.DATERANGE(), nullable=False),
        sa.Column("determination_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "recorded_period",
            pg.TSTZRANGE(),
            server_default=sa.text("tstzrange(now(), NULL, '[)')"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_eligibility_segment_person_id_person"
        ),
        sa.ForeignKeyConstraint(
            ["determination_id"],
            ["determination.id"],
            name="fk_eligibility_segment_determination_id_determination",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_eligibility_segment"),
    )
    op.create_index("ix_eligibility_segment_person_id", "eligibility_segment", ["person_id"])
    op.create_index(
        "ix_eligibility_segment_determination_id", "eligibility_segment", ["determination_id"]
    )
    op.execute(
        "ALTER TABLE eligibility_segment ADD CONSTRAINT ex_eligibility_segment_no_overlap "
        "EXCLUDE USING gist (person_id WITH =, program WITH =, period WITH &&, "
        "recorded_period WITH &&)"
    )
    for statement in immutable_ddl("determination"):
        op.execute(statement)
    op.execute(
        "CREATE TRIGGER tr_eligibility_segment_bitemporal_guard BEFORE UPDATE OR DELETE ON "
        "eligibility_segment FOR EACH ROW EXECUTE FUNCTION public.rie_bitemporal_guard()"
    )
    op.execute(
        "CREATE TRIGGER tr_eligibility_segment_bitemporal_truncate_guard BEFORE TRUNCATE ON "
        "eligibility_segment FOR EACH STATEMENT EXECUTE FUNCTION public.rie_bitemporal_guard()"
    )
    for table, spec in GRANTS.items():
        for statement in grant_ddl(table, spec):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {CONTEXT_POLICY} ON {table} TO {APP_ROLE} "
            "USING (rie_has_context()) WITH CHECK (rie_has_context())"
        )


def downgrade() -> None:
    for table in reversed(GRANTS):
        op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {table}")
        op.execute(revoke_ddl(table))
    op.drop_table("eligibility_segment")
    op.drop_table("determination")
