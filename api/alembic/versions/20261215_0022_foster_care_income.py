"""Record whom a foster care or guardianship payment is for (#164).

Such a payment counts for SNAP only if the person it is for is a member of the household (7 CFR
273.1(b)(4), 273.9(b)(2)(ii), (c)(15); 218-RICR-20-00-1 sections 1.5.2(A)(2)(a)(14), 1.5.3(A)(24)).
Who gets it is ``person_id``. Income gets the type ``foster_care`` and the column
``for_person_id``, which holds a person exactly for that type. Every existing row has neither, so
the check holds for all of them. The column is nullable and new; the downgrade drops it only once
no row uses it, so no recorded fact is lost.

Revision ID: 0022
Revises: 0021
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (("public", "income"), ("fti", "fti_income"))
FOR_FOSTER_CARE = "(income_type = 'foster_care') = (for_person_id IS NOT NULL)"


def upgrade() -> None:
    for schema, table in TABLES:
        op.add_column(
            table,
            sa.Column(
                "for_person_id",
                sa.UUID(),
                sa.ForeignKey("public.person.id", name=f"fk_{table}_for_person_id_person"),
                nullable=True,
            ),
            schema=schema,
        )
        # The naming convention makes it ck_<table>_for_person_iff_foster_care.
        op.create_check_constraint(
            "for_person_iff_foster_care", table, FOR_FOSTER_CARE, schema=schema
        )


def downgrade() -> None:
    for schema, table in TABLES:
        used = op.get_bind().scalar(
            sa.text(f"SELECT count(*) FROM {schema}.{table} WHERE for_person_id IS NOT NULL")  # noqa: S608
        )
        if used:
            raise RuntimeError(f"{schema}.{table} records foster care payments; not dropping them")
        op.drop_constraint(op.f(f"ck_{table}_for_person_iff_foster_care"), table, schema=schema)
        op.drop_column(table, "for_person_id", schema=schema)
