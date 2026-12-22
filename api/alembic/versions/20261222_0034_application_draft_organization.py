"""Organizations and their members; saved drafts shared within the one that started them (#20, #42).

docs/architecture/organizations.md. An account admin keeps, in the database:

- ``app_user``: everyone who has signed in with a role, by subject, recorded at sign-in;
- ``organization``: a navigator or counselor agency (code set once, name, deactivated or not);
- ``organization_membership``: who works for which, dated and never deleted. At most one open
  per user; ending one, or deactivating its organization, is final.

``rie_org()`` is the signed-in actor's organization: their open membership in an active one. It
runs with the owner's rights and takes the actor from the audit context, so nothing the API
sends decides it. A trigger stamps it on each new ``application_draft`` (``organization_id``),
whatever the insert says, and the policy lets that organization's members see the draft as well
as those 0031 lets in. Drafts started before this have none and stay as they were.

Revision ID: 0034
Revises: 0031
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, CONTEXT_POLICY, TableGrant, grant_ddl, revoke_ddl

revision: str = "0034"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DRAFT = "application_draft"
GRANTS = {
    "app_user": TableGrant(insert=True, update_columns=("username", "last_seen_at")),
    "organization": TableGrant(
        insert=True, update_columns=("name", "deactivated_at", "deactivated_by")
    ),
    "organization_membership": TableGrant(insert=True, update_columns=("ended_at", "ended_by")),
}

FUNCTIONS = """
CREATE FUNCTION rie_org() RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT m.organization_id
  FROM organization_membership m JOIN organization o ON o.id = m.organization_id
  WHERE rie_has_context() AND m.subject = rie_actor()
    AND m.ended_at IS NULL AND o.deactivated_at IS NULL
$$;
CREATE FUNCTION rie_stamp_draft_organization() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  NEW.organization_id := rie_org();
  RETURN NEW;
END $$;
CREATE FUNCTION rie_final_once() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  -- TG_ARGV[0]: the column that, once set, may never change (an end or a deactivation).
  IF to_jsonb(OLD) ->> TG_ARGV[0] IS NOT NULL
     AND to_jsonb(OLD) ->> TG_ARGV[0] IS DISTINCT FROM to_jsonb(NEW) ->> TG_ARGV[0] THEN
    RAISE EXCEPTION '% of % is final', TG_ARGV[0], TG_TABLE_NAME;
  END IF;
  RETURN NEW;
END $$;
"""
FUNCTION_NAMES = ("rie_org()", "rie_stamp_draft_organization()", "rie_final_once()")

BEFORE = "created_by = rie_actor() OR saved_by = rie_actor() OR submission_key = rie_draft_key()"
# Evaluated once per statement, not per row; never a match without an organization (NULL).
AFTER = f"{BEFORE} OR organization_id = (SELECT rie_org())"


def _draft_policy(expression: str) -> None:
    scoped = f"rie_has_context() AND (rie_scope('all') OR {expression})"
    op.execute(f"ALTER POLICY {CONTEXT_POLICY} ON {DRAFT} USING ({scoped}) WITH CHECK ({scoped})")


def upgrade() -> None:
    op.create_table(
        "app_user",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("username", sa.String(200), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_app_user"),
        sa.UniqueConstraint("subject", name="uq_app_user_subject"),
    )
    op.create_table(
        "organization",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deactivated_by", sa.String(200), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_organization"),
        sa.UniqueConstraint("code", name="uq_organization_code"),
    )
    op.create_table(
        "organization_membership",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("started_by", sa.String(200), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.String(200), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_organization_membership"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name="fk_organization_membership_organization_id_organization",
        ),
        sa.ForeignKeyConstraint(
            ["subject"],
            ["app_user.subject"],
            name="fk_organization_membership_subject_app_user",
        ),
    )
    op.create_index(
        "ux_organization_membership_open",
        "organization_membership",
        ["subject"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        "ix_organization_membership_organization", "organization_membership", ["organization_id"]
    )
    # Plain SQL: the metadata naming convention would rename these (see 0033 on main).
    for table, name, condition in (
        ("organization", "ck_organization_code", "code ~ '^[a-z0-9][a-z0-9-]{0,62}$'"),
        ("organization", "ck_organization_name", "length(btrim(name)) > 0"),
        (
            "organization",
            "ck_organization_deactivated",
            "(deactivated_at IS NULL) = (deactivated_by IS NULL)",
        ),
        (
            "organization_membership",
            "ck_organization_membership_ended",
            "(ended_at IS NULL) = (ended_by IS NULL)",
        ),
    ):
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition})")

    for table, grant in GRANTS.items():
        for statement in grant_ddl(table, grant):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {CONTEXT_POLICY} ON {table} TO {APP_ROLE} "
            "USING (rie_has_context()) WITH CHECK (rie_has_context())"
        )

    op.execute(FUNCTIONS)
    for name in FUNCTION_NAMES:
        op.execute(f"REVOKE EXECUTE ON FUNCTION {name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {name} TO {APP_ROLE}")
    op.execute(
        "CREATE TRIGGER organization_deactivated_is_final BEFORE UPDATE ON organization "
        "FOR EACH ROW EXECUTE FUNCTION rie_final_once('deactivated_at')"
    )
    op.execute(
        "CREATE TRIGGER membership_end_is_final BEFORE UPDATE ON organization_membership "
        "FOR EACH ROW EXECUTE FUNCTION rie_final_once('ended_at')"
    )

    op.add_column(DRAFT, sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_application_draft_organization_id_organization",
        DRAFT,
        "organization",
        ["organization_id"],
        ["id"],
    )
    op.execute(
        f"CREATE TRIGGER application_draft_organization BEFORE INSERT ON {DRAFT} "
        "FOR EACH ROW EXECUTE FUNCTION rie_stamp_draft_organization()"
    )
    _draft_policy(AFTER)


def downgrade() -> None:
    _draft_policy(BEFORE)
    op.execute(f"DROP TRIGGER application_draft_organization ON {DRAFT}")
    op.drop_constraint("fk_application_draft_organization_id_organization", DRAFT)
    op.drop_column(DRAFT, "organization_id")
    op.execute("DROP TRIGGER membership_end_is_final ON organization_membership")
    op.execute("DROP TRIGGER organization_deactivated_is_final ON organization")
    for name in FUNCTION_NAMES:
        op.execute(f"DROP FUNCTION {name}")
    for table in reversed(list(GRANTS)):
        op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {table}")
        op.execute(revoke_ddl(table))
        op.drop_table(table)
