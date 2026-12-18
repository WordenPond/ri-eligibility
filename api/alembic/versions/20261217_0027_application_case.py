"""Which case a filing continues, one row per person (#45, ADR 0008): one application can have
several applying people (MSP, EAD, LTSS), each continuing a different case. A single
``application.continues_case_id`` column cannot represent that, so it moves to a join table,
``application_case``, used by every program including SNAP.

Also makes ``eligibility_case.opened_from_application_id`` a real foreign key: the cycle that
kept it from being one (``application.continues_case_id`` <-> ``eligibility_case.id``) is gone
once ``continues_case_id`` is dropped.

Revision ID: 0027
Revises: 0026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, TableGrant, grant_ddl, revoke_ddl

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application_case"
GRANT = TableGrant(insert=True)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("case_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["application.id"],
            name="fk_application_case_application_id_application",
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_application_case_person_id_person"
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["eligibility_case.id"],
            name="fk_application_case_case_id_eligibility_case",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_application_case"),
        sa.UniqueConstraint(
            "application_id", "person_id", name="uq_application_case_application_person"
        ),
    )
    op.create_index("ix_application_case_application_id", TABLE, ["application_id"])
    op.create_index("ix_application_case_person_id", TABLE, ["person_id"])
    op.create_index("ix_application_case_case_id", TABLE, ["case_id"])
    for statement in grant_ddl(TABLE, GRANT):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {CONTEXT_POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context()) WITH CHECK (rie_has_context())"
    )

    # Carry forward anything already linked under the column this replaces, one row per
    # applicant, before it is dropped below — a database that ran 0026 before this migration
    # must not lose the link.
    op.execute(
        f"""
        INSERT INTO {TABLE} (id, application_id, person_id, case_id, created_by)
        SELECT gen_random_uuid(), a.id, a.applicant_person_id, a.continues_case_id, 'migration-0027'
        FROM application a
        WHERE a.continues_case_id IS NOT NULL
        """  # noqa: S608 (constants)
    )

    op.execute(f"REVOKE UPDATE (continues_case_id) ON TABLE application FROM {APP_ROLE}")
    op.drop_index("ix_application_continues_case_id", table_name="application")
    op.drop_constraint(
        "fk_application_continues_case_id_eligibility_case", "application", type_="foreignkey"
    )
    op.drop_column("application", "continues_case_id")

    op.create_foreign_key(
        "fk_eligibility_case_opened_from_application_id_application",
        "eligibility_case",
        "application",
        ["opened_from_application_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_eligibility_case_opened_from_application_id_application",
        "eligibility_case",
        type_="foreignkey",
    )

    op.add_column(
        "application", sa.Column("continues_case_id", pg.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_application_continues_case_id_eligibility_case",
        "application",
        "eligibility_case",
        ["continues_case_id"],
        ["id"],
    )
    op.create_index("ix_application_continues_case_id", "application", ["continues_case_id"])
    op.execute(f"GRANT UPDATE (continues_case_id) ON TABLE application TO {APP_ROLE}")

    # Carry back the applicant's own link; continues_case_id has no room for anyone else's
    # (MSP, EAD and LTSS can continue a different case per person on the same application),
    # so a downgrade after one of those recorded a second person's link loses that one only.
    op.execute(
        """
        UPDATE application a
        SET continues_case_id = ac.case_id
        FROM application_case ac
        WHERE ac.application_id = a.id AND ac.person_id = a.applicant_person_id
        """
    )

    op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_index("ix_application_case_case_id", table_name=TABLE)
    op.drop_index("ix_application_case_person_id", table_name=TABLE)
    op.drop_index("ix_application_case_application_id", table_name=TABLE)
    op.drop_table(TABLE)
