"""Who the staff are (ADR 0011, #337): docs/architecture/worker-activity.md.

One row per staff sign-in, written when it reads its own profile, so that the supervisor's
dashboard can name the actors of the audit log. Every member of staff (scope ``all``) may read it;
a sign-in may write only its own row. Never deleted.

Revision ID: 0033
Revises: 0032
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, TableGrant, grant_ddl, revoke_ddl

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "staff_member"
POLICY = "rie_context"
GRANT = TableGrant(insert=True, update_columns=("username", "roles", "last_seen_at"))


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("username", sa.String(200), nullable=True),
        sa.Column("roles", pg.ARRAY(sa.String(40)), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_staff_member"),
        sa.UniqueConstraint("actor_id", name="uq_staff_member_actor_id"),
    )
    for statement in grant_ddl(TABLE, GRANT):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    # Staff read every row; a sign-in writes only its own.
    read = "rie_has_context() AND (rie_scope('all') OR actor_id = rie_actor())"
    write = "rie_has_context() AND actor_id = rie_actor()"
    op.execute(
        f"CREATE POLICY {POLICY} ON {TABLE} TO {APP_ROLE} USING ({read}) WITH CHECK ({write})"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_table(TABLE)
