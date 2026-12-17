"""A thin Case for continuity across renewals (#45, ADR 0008): docs/adr/0008-case-continuity.md.

``eligibility_case`` links a later filing to the coverage it continues and caches when the next
renewal is due. It does not own a determination, a segment, a notice or an appeal; those keep the
keys they already have. ``application.continues_case_id`` is null for a first-time application.

The table is ``eligibility_case``, not ``case``: the latter is a reserved SQL keyword.

Revision ID: 0026
Revises: 0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, TableGrant, grant_ddl, revoke_ddl

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "eligibility_case"
CASE_GRANT = TableGrant(insert=True, update_columns=("status", "renewal_due_date"))
APPLICATION_ADDS = ("continues_case_id",)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("program", sa.String(30), nullable=False),
        sa.Column("case_head_person_id", pg.UUID(as_uuid=True), nullable=False),
        # Not a foreign key: a hard FK here plus application.continues_case_id -> this table
        # would be a cycle between the two tables. Always set from a committed application.id
        # by CaseService, never from client input.
        sa.Column("opened_from_application_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("renewal_due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["case_head_person_id"],
            ["person.id"],
            name="fk_eligibility_case_case_head_person_id_person",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_eligibility_case"),
    )
    op.create_index("ix_eligibility_case_case_head_person_id", TABLE, ["case_head_person_id"])
    op.add_column(
        "application", sa.Column("continues_case_id", pg.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_application_continues_case_id_eligibility_case",
        "application",
        TABLE,
        ["continues_case_id"],
        ["id"],
    )
    op.create_index("ix_application_continues_case_id", "application", ["continues_case_id"])
    for statement in grant_ddl(TABLE, CASE_GRANT):
        op.execute(statement)
    op.execute(f"GRANT UPDATE ({', '.join(APPLICATION_ADDS)}) ON TABLE application TO {APP_ROLE}")
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {CONTEXT_POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context()) WITH CHECK (rie_has_context())"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_index("ix_application_continues_case_id", table_name="application")
    op.drop_constraint(
        "fk_application_continues_case_id_eligibility_case", "application", type_="foreignkey"
    )
    op.drop_column("application", "continues_case_id")
    op.drop_index("ix_eligibility_case_case_head_person_id", table_name=TABLE)
    op.drop_table(TABLE)
