"""One filing that opens applications for several programs (#42): docs/architecture/one-application.md.

``application_filing`` holds who filed and when, and the key of a retried submission, which an
``application`` row can't hold for several at once (its key is unique). Each application a filing
opened points to it with ``application.filing_id``; one filed for a single program has none.

Revision ID: 0028
Revises: 0027
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, TableGrant, grant_ddl, revoke_ddl

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application_filing"
GRANT = TableGrant(insert=True)
LINK = "fk_application_filing_id_application_filing"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("application_date", sa.Date(), nullable=False),
        sa.Column("applicant_person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("submission_key", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["applicant_person_id"],
            ["person.id"],
            name="fk_application_filing_applicant_person_id_person",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_application_filing"),
        sa.UniqueConstraint("submission_key", name="uq_application_filing_submission_key"),
    )
    op.create_index("ix_application_filing_applicant_person_id", TABLE, ["applicant_person_id"])
    for statement in grant_ddl(TABLE, GRANT):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {CONTEXT_POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context()) WITH CHECK (rie_has_context())"
    )
    op.add_column("application", sa.Column("filing_id", pg.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(LINK, "application", TABLE, ["filing_id"], ["id"])
    op.create_index("ix_application_filing_id", "application", ["filing_id"])


def downgrade() -> None:
    op.drop_index("ix_application_filing_id", table_name="application")
    op.drop_constraint(LINK, "application", type_="foreignkey")
    op.drop_column("application", "filing_id")
    op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_index("ix_application_filing_applicant_person_id", table_name=TABLE)
    op.drop_table(TABLE)
