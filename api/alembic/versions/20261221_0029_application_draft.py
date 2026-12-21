"""An application saved to finish later (#42): docs/architecture/application-drafts.md.

``application_draft`` holds what a worker typed into an intake form, encrypted, keyed by the form's
``submission_key``. The API saves it again (``version`` goes up) and closes it, which erases what
was typed; it never deletes a row.

Revision ID: 0029
Revises: 0028
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, TableGrant, grant_ddl, revoke_ddl

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application_draft"
GRANT = TableGrant(
    insert=True,
    update_columns=(
        "application_date",
        "content_ciphertext",
        "names_ciphertext",
        "content_digest",
        "version",
        "saved_by",
        "saved_at",
        "closed_at",
        "closed_as",
    ),
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("submission_key", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("form", sa.String(10), nullable=False),
        sa.Column("application_date", sa.Date(), nullable=True),
        sa.Column("content_ciphertext", sa.Text(), nullable=True),
        sa.Column("names_ciphertext", sa.Text(), nullable=True),
        sa.Column("content_digest", sa.String(64), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("saved_by", sa.String(200), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_as", sa.String(10), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("submission_key", name="pk_application_draft"),
        sa.CheckConstraint("form IN ('snap', 'one')", name="ck_application_draft_form"),
        sa.CheckConstraint("version >= 1", name="ck_application_draft_version"),
        # Open, with what was typed; or closed, with nothing of it left.
        sa.CheckConstraint(
            "(closed_at IS NULL AND closed_as IS NULL AND content_ciphertext IS NOT NULL"
            " AND names_ciphertext IS NOT NULL AND content_digest IS NOT NULL)"
            " OR (closed_at IS NOT NULL AND closed_as IN ('filed', 'discarded')"
            " AND content_ciphertext IS NULL AND names_ciphertext IS NULL"
            " AND content_digest IS NULL)",
            name="ck_application_draft_open_or_erased",
        ),
    )
    op.create_index(
        "ix_application_draft_open",
        TABLE,
        ["application_date"],
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    for statement in grant_ddl(TABLE, GRANT):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {CONTEXT_POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context()) WITH CHECK (rie_has_context())"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_index("ix_application_draft_open", table_name=TABLE)
    op.drop_table(TABLE)
