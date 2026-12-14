"""Record when and how a household was given a notice (#130).

``notice_delivery`` is insert-only (``rie_immutable_guard``): a giving is never changed or taken
back. It is deny-by-default under RLS, like every other table the API uses.

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, CONTEXT_POLICY, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "notice_delivery"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("determination_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "other_person_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("language", sa.String(5), nullable=False),
        sa.Column("wording_version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("given_on", sa.Date(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["determination_id"],
            ["determination.id"],
            name="fk_notice_delivery_determination_id_determination",
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_notice_delivery_person_id_person"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notice_delivery"),
    )
    op.create_index("ix_notice_delivery_determination_id", TABLE, ["determination_id"])
    op.create_index("ix_notice_delivery_person_id", TABLE, ["person_id"])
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
