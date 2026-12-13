"""Applications: a filing record and the people on it, without a copy of the facts (#112).

The API may read and insert, never change or delete. Both tables are deny-by-default under RLS,
and the list of people on an application is immutable even for the owner.

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, CONTEXT_POLICY, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GRANTS = {"application": APP_APPEND, "application_person": APP_APPEND}


def upgrade() -> None:
    op.create_table(
        "application",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("program", sa.String(30), nullable=False),
        sa.Column("application_date", sa.Date(), nullable=False),
        sa.Column("applicant_person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["applicant_person_id"], ["person.id"], name="fk_application_applicant_person_id_person"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_application"),
    )
    op.create_index("ix_application_applicant_person_id", "application", ["applicant_person_id"])
    op.create_table(
        "application_person",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["application.id"],
            name="fk_application_person_application_id_application",
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_application_person_person_id_person"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_application_person"),
        sa.UniqueConstraint("application_id", "person_id", name="uq_application_person_person"),
        sa.UniqueConstraint("application_id", "ref", name="uq_application_person_ref"),
        sa.UniqueConstraint("application_id", "position", name="uq_application_person_position"),
    )
    op.create_index("ix_application_person_person_id", "application_person", ["person_id"])
    for statement in immutable_ddl("application_person"):
        op.execute(statement)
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
    op.drop_table("application_person")
    op.drop_table("application")
