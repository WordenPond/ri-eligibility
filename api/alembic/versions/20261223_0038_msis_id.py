"""The State's numbers for people and cases reported in T-MSIS (#50): docs/architecture/tmsis.md.

One row per person (``msis_id``) and per case (``msis_case``), assigned the first time it is
reported and never changed or deleted (insert-only). Read and written within the record scope:
the person's, or the case's.

Revision ID: 0038
Revises: 0037
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "msis_id"
SEQUENCE = "msis_number_seq"
CASES = "msis_case"
CASE_SEQUENCE = "msis_case_number_seq"
POLICY = "rie_context"


def _numbered(table: str, sequence: str, scoped: str) -> None:
    """Insert-only, granted to the API with its sequence, deny-by-default under RLS."""
    op.execute(f"ALTER SEQUENCE {sequence} OWNED BY {table}.number")
    for statement in immutable_ddl(table):
        op.execute(statement)
    for statement in grant_ddl(table, APP_APPEND):
        op.execute(statement)
    op.execute(f"GRANT USAGE ON SEQUENCE {sequence} TO {APP_ROLE}")
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY} ON {table} TO {APP_ROLE} USING ({scoped}) WITH CHECK ({scoped})"
    )


def _unnumbered(table: str, sequence: str) -> None:
    op.execute(f"DROP POLICY {POLICY} ON {table}")
    op.execute(f"REVOKE USAGE ON SEQUENCE {sequence} FROM {APP_ROLE}")
    op.execute(revoke_ddl(table))
    for statement in immutable_ddl(table, drop=True):
        op.execute(statement)
    op.drop_table(table)  # drops the sequence it owns


def upgrade() -> None:
    op.execute(f"CREATE SEQUENCE {SEQUENCE} AS bigint MINVALUE 1 MAXVALUE 9999999999 NO CYCLE")
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("person.id", name="fk_msis_id_person_id_person"),
            nullable=False,
        ),
        sa.Column(
            "number",
            sa.String(20),
            server_default=sa.text(f"'RI' || lpad(nextval('{SEQUENCE}')::text, 10, '0')"),
            nullable=False,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_msis_id"),
        sa.UniqueConstraint("person_id", name="uq_msis_id_person_id"),
        sa.UniqueConstraint("number", name="uq_msis_id_number"),
    )
    _numbered(
        TABLE,
        SEQUENCE,
        "rie_has_context() AND (rie_scope('all') OR rie_sees_person(person_id))",
    )
    op.execute(
        f"CREATE SEQUENCE {CASE_SEQUENCE} AS bigint MINVALUE 1 MAXVALUE 99999999999 NO CYCLE"
    )
    op.create_table(
        CASES,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "case_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("eligibility_case.id", name="fk_msis_case_case_id_eligibility_case"),
            nullable=False,
        ),
        sa.Column(
            "number",
            sa.String(12),
            server_default=sa.text(f"'C' || lpad(nextval('{CASE_SEQUENCE}')::text, 11, '0')"),
            nullable=False,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_msis_case"),
        sa.UniqueConstraint("case_id", name="uq_msis_case_case_id"),
        sa.UniqueConstraint("number", name="uq_msis_case_number"),
    )
    # A case is seen by whoever sees it under its own policy (its head's record scope).
    _numbered(
        CASES,
        CASE_SEQUENCE,
        "rie_has_context() AND (rie_scope('all') OR "
        "EXISTS (SELECT 1 FROM eligibility_case c WHERE c.id = case_id))",
    )


def downgrade() -> None:
    _unnumbered(CASES, CASE_SEQUENCE)
    _unnumbered(TABLE, SEQUENCE)
