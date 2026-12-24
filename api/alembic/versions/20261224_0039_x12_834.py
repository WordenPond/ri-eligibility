"""Managed care plans and the X12 834 files sent to them (#51): docs/architecture/x12-834.md.

``managed_care_plan`` is kept by policy administrators (insert, and its name, FEIN and trading
partner ID updated); it names nobody. ``x12_interchange`` numbers each 834 file and
``x12_834_member`` keeps what each file told a plan about each person; both are insert-only.
A member row is read and written within the person's record scope.

Revision ID: 0039
Revises: 0038
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, TableGrant, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PLANS = "managed_care_plan"
INTERCHANGES = "x12_interchange"
MEMBERS = "x12_834_member"
SEQUENCE = "x12_control_number_seq"
POLICY = "rie_context"
PLAN_GRANT = TableGrant(
    insert=True, update_columns=("name", "fein", "trading_partner_id", "updated_at")
)


def _policy(table: str, scoped: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY} ON {table} TO {APP_ROLE} USING ({scoped}) WITH CHECK ({scoped})"
    )


def _id() -> sa.Column[object]:
    return sa.Column("id", pg.UUID(as_uuid=True), nullable=False)


def upgrade() -> None:
    op.create_table(
        PLANS,
        _id(),
        sa.Column("plan_id", sa.String(12), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("fein", sa.String(10), nullable=False),
        sa.Column("trading_partner_id", sa.String(15), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_managed_care_plan"),
        sa.UniqueConstraint("plan_id", name="uq_managed_care_plan_plan_id"),
        sa.CheckConstraint("fein ~ '^[0-9]{2}-[0-9]{7}$'", name="ck_managed_care_plan_fein"),
    )
    for statement in grant_ddl(PLANS, PLAN_GRANT):
        op.execute(statement)
    _policy(PLANS, "rie_has_context()")

    # ISA13 is nine digits; GS06 and ST02 carry the same number.
    op.execute(f"CREATE SEQUENCE {SEQUENCE} AS integer MINVALUE 1 MAXVALUE 999999999 NO CYCLE")
    op.create_table(
        INTERCHANGES,
        _id(),
        sa.Column(
            "control_number",
            sa.Integer(),
            server_default=sa.text(f"nextval('{SEQUENCE}')"),
            nullable=False,
        ),
        sa.Column(
            "plan_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey(f"{PLANS}.id", name="fk_x12_interchange_plan_id_managed_care_plan"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("covers", sa.Date(), nullable=False),
        sa.Column(
            "made_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_x12_interchange"),
        sa.UniqueConstraint("control_number", name="uq_x12_interchange_control_number"),
    )
    op.execute(f"ALTER SEQUENCE {SEQUENCE} OWNED BY {INTERCHANGES}.control_number")
    for statement in immutable_ddl(INTERCHANGES):
        op.execute(statement)
    for statement in grant_ddl(INTERCHANGES, APP_APPEND):
        op.execute(statement)
    op.execute(f"GRANT USAGE ON SEQUENCE {SEQUENCE} TO {APP_ROLE}")
    _policy(INTERCHANGES, "rie_has_context()")

    op.create_table(
        MEMBERS,
        _id(),
        sa.Column(
            "interchange_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey(
                f"{INTERCHANGES}.id", name="fk_x12_834_member_interchange_id_x12_interchange"
            ),
            nullable=False,
        ),
        sa.Column(
            "person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("person.id", name="fk_x12_834_member_person_id_person"),
            nullable=False,
        ),
        sa.Column("maintenance", sa.String(3), nullable=False),
        sa.Column("pay_level", sa.String(4), nullable=True),
        sa.Column("starts", sa.Date(), nullable=False),
        sa.Column("ends", sa.Date(), nullable=True),
        sa.Column("msis_number", sa.String(20), nullable=False),
        sa.Column(
            "address_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("address.id", name="fk_x12_834_member_address_id_address"),
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_x12_834_member"),
    )
    op.create_index("ix_x12_834_member_interchange_id", MEMBERS, ["interchange_id"])
    for statement in immutable_ddl(MEMBERS):
        op.execute(statement)
    for statement in grant_ddl(MEMBERS, APP_APPEND):
        op.execute(statement)
    _policy(MEMBERS, "rie_has_context() AND (rie_scope('all') OR rie_sees_person(person_id))")


def downgrade() -> None:
    op.execute(f"DROP POLICY {POLICY} ON {MEMBERS}")
    op.execute(revoke_ddl(MEMBERS))
    for statement in immutable_ddl(MEMBERS, drop=True):
        op.execute(statement)
    op.drop_table(MEMBERS)
    op.execute(f"DROP POLICY {POLICY} ON {INTERCHANGES}")
    op.execute(f"REVOKE USAGE ON SEQUENCE {SEQUENCE} FROM {APP_ROLE}")
    op.execute(revoke_ddl(INTERCHANGES))
    for statement in immutable_ddl(INTERCHANGES, drop=True):
        op.execute(statement)
    op.drop_table(INTERCHANGES)  # drops the sequence it owns
    op.execute(f"DROP POLICY {POLICY} ON {PLANS}")
    op.execute(revoke_ddl(PLANS))
    op.drop_table(PLANS)
