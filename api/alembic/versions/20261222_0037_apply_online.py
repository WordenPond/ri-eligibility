"""Applying online (#20, #42): docs/architecture/apply-online.md.

- ``application_signature``: how an applicant signed what they filed themself (the name typed,
  the attestation, when, and with which sign-in). Insert-only; seen by staff, by the sign-in that
  signed, and by whoever may see the person who signed.
- ``own_application_draft``: what an applicant saved to finish later. One open at a time for each
  sign-in, encrypted, and seen by nobody but that sign-in: not staff, not auditors. Erased once
  filed or discarded; the row keeps only its dates.
- ``account_link``: anyone but staff may add only a link of their own sign-in, as themself, to
  someone they recorded. The API adds one when an applicant's filing recorded them as a new
  person; claiming a code still goes through ``rie_link_account``.

Revision ID: 0037
Revises: 0036
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, TableGrant, grant_ddl, revoke_ddl

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SIGNATURE = "application_signature"
DRAFT = "own_application_draft"
LINK = "account_link"
GRANTS = {
    SIGNATURE: TableGrant(insert=True),
    DRAFT: TableGrant(
        insert=True,
        update_columns=(
            "content_ciphertext",
            "content_digest",
            "version",
            "saved_at",
            "closed_at",
            "closed_as",
        ),
    ),
}
POLICIES = {
    SIGNATURE: "rie_scope('all') OR signed_by = rie_actor() OR rie_sees_person(person_id)",
    # Never ``rie_scope('all')``: an unfinished application is nobody's business but its own.
    DRAFT: "created_by = rie_actor()",
}
LINK_SEES = "rie_has_context() AND (rie_scope('all') OR subject = rie_actor())"
LINK_ADDS = (
    "rie_has_context() AND (rie_scope('all') OR (subject = rie_actor() AND kind = 'self'"
    " AND EXISTS (SELECT 1 FROM person p"
    " WHERE p.id = account_link.person_id AND p.created_by = rie_actor())))"
)


def upgrade() -> None:
    op.create_table(
        SIGNATURE,
        sa.Column("filing_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("signed_name", sa.String(200), nullable=False),
        sa.Column("attestation", sa.String(20), nullable=False),
        sa.Column("language", sa.String(2), nullable=False),
        sa.Column("signed_by", sa.String(200), nullable=False),
        sa.Column(
            "signed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("filing_id", name="pk_application_signature"),
        sa.ForeignKeyConstraint(
            ["filing_id"],
            ["application_filing.id"],
            name="fk_application_signature_filing_id_application_filing",
        ),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_application_signature_person_id_person"
        ),
        sa.CheckConstraint("language IN ('en', 'es')", name="ck_application_signature_language"),
        sa.CheckConstraint(
            "length(btrim(signed_name)) > 0", name="ck_application_signature_signed_name"
        ),
    )
    op.create_index("ix_application_signature_person_id", SIGNATURE, ["person_id"])
    op.create_table(
        DRAFT,
        sa.Column("submission_key", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("content_ciphertext", sa.Text(), nullable=True),
        sa.Column("content_digest", sa.String(64), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_as", sa.String(10), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("submission_key", name="pk_own_application_draft"),
        sa.CheckConstraint(
            "(closed_at IS NULL) = (content_ciphertext IS NOT NULL)"
            " AND (closed_at IS NULL) = (content_digest IS NOT NULL)"
            " AND (closed_at IS NULL) = (closed_as IS NULL)",
            name="ck_own_application_draft_erased_once_closed",
        ),
        sa.CheckConstraint(
            "closed_as IS NULL OR closed_as IN ('filed', 'discarded')",
            name="ck_own_application_draft_closed_as",
        ),
    )
    op.create_index(
        "uq_own_application_draft_open",
        DRAFT,
        ["created_by"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    for table, grant in GRANTS.items():
        for statement in grant_ddl(table, grant):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        scoped = f"rie_has_context() AND ({POLICIES[table]})"
        op.execute(
            f"CREATE POLICY {CONTEXT_POLICY} ON {table} TO {APP_ROLE} "
            f"USING ({scoped}) WITH CHECK ({scoped})"
        )
    op.execute(
        f"ALTER POLICY {CONTEXT_POLICY} ON {LINK} USING ({LINK_SEES}) WITH CHECK ({LINK_ADDS})"
    )


def downgrade() -> None:
    op.execute(
        f"ALTER POLICY {CONTEXT_POLICY} ON {LINK} USING ({LINK_SEES}) WITH CHECK ({LINK_SEES})"
    )
    for table in (DRAFT, SIGNATURE):
        op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {table}")
        op.execute(revoke_ddl(table))
    op.drop_index("uq_own_application_draft_open", table_name=DRAFT)
    op.drop_table(DRAFT)
    op.drop_index("ix_application_signature_person_id", table_name=SIGNATURE)
    op.drop_table(SIGNATURE)
