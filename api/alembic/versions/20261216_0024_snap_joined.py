"""Someone who joined a SNAP household after the application was filed (#182).

``snap_joined`` is a filing record like ``application_person``: the application, the person, the
day they joined and the day it was reported. What is true of them is evidence. The API may read
and insert, never change or delete. It is deny-by-default under RLS and immutable even for the
owner.

The downgrade refuses while anyone has joined: dropping the table would lose who did.

Revision ID: 0024
Revises: 0023
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, CONTEXT_POLICY, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "snap_joined"
REFUSE_DOWNGRADE = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM snap_joined) THEN
    RAISE EXCEPTION 'people joined SNAP households after applying; downgrading would lose '
      'who did (#182)';
  END IF;
END $$
"""


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("application_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("since", sa.Date(), nullable=False),
        sa.Column("reported_on", sa.Date(), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["application_id"], ["application.id"], name="fk_snap_joined_application_id_application"
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_snap_joined_person_id_person"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_snap_joined"),
        sa.UniqueConstraint("application_id", "person_id", name="uq_snap_joined_person"),
    )
    op.create_index("ix_snap_joined_application_id", TABLE, ["application_id"])
    op.create_index("ix_snap_joined_person_id", TABLE, ["person_id"])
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
    op.execute(REFUSE_DOWNGRADE)
    op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_table(TABLE)
