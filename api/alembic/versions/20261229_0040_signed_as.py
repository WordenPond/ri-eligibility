"""Signed by a representative (#42): docs/architecture/apply-online.md.

``application_signature.signed_as``: the applicant, or someone they named to sign for them. Every
signature already on record is an applicant's: nobody else could sign online.

A representative files without seeing afterwards what they filed (``filed`` is theirs only while
they file), so having created a person, an application or a signature shows it only to whoever has
that scope. Everyone who could create one until now has it, or ``all``.

Revision ID: 0040
Revises: 0039
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application_signature"
CHECK = "ck_application_signature_signed_as"
POLICY = "rie_context"
# Who made the row, and the person it is about.
MADE = {
    "person": ("created_by", "id"),
    "application": ("created_by", "applicant_person_id"),
    "application_filing": ("created_by", "applicant_person_id"),
    TABLE: ("signed_by", "person_id"),
}


def _policies(made: str) -> None:
    for table, (by, person) in MADE.items():
        scoped = (
            "rie_has_context() AND (rie_scope('all') OR "
            f"{made.format(by=by)} OR rie_sees_person({person}))"
        )
        op.execute(f"ALTER POLICY {POLICY} ON {table} USING ({scoped}) WITH CHECK ({scoped})")


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column("signed_as", sa.String(20), server_default="applicant", nullable=False),
    )
    op.create_check_constraint(op.f(CHECK), TABLE, "signed_as IN ('applicant', 'representative')")
    _policies("(rie_scope('filed') AND {by} = rie_actor())")


def downgrade() -> None:
    _policies("{by} = rie_actor()")
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.drop_column(TABLE, "signed_as")
