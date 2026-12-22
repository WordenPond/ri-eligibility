"""A sign-in linked to the person it is, or acts for (#20): docs/architecture/account-links.md.

A worker who has checked who someone is gives them a one-time code; signed in, they type it, and
from then on their sign-in sees that person's records (scope ``own``):

- linked as **themself**: their own records, and everyone on the applications they made;
- linked as an **authorized representative**: the person they act for, while the designation is
  in force on the day in Rhode Island.

``account_link`` keeps a keyed digest of the code, never the code. ``rie_link_account(digest)``
claims an unused, unexpired code for the signed-in user, with its owner's rights: until then the
row is not the user's to read. ``rie_sees_person`` learns ``own``.

Revision ID: 0032
Revises: 0031
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, TableGrant, grant_ddl, revoke_ddl

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "account_link"
POLICY = "rie_context"
GRANT = TableGrant(insert=True, update_columns=("ended_at", "ended_by"))
LINK_FUNCTION = "rie_link_account(text)"
_DEFINER = "SECURITY DEFINER SET search_path = public, pg_temp"

LINK = """
CREATE FUNCTION rie_link_account(digest text) RETURNS uuid
LANGUAGE sql VOLATILE {_DEFINER} AS $$
  UPDATE account_link SET subject = rie_actor(), linked_at = now()
  WHERE rie_has_context() AND code_digest = digest AND subject IS NULL AND ended_at IS NULL
    AND expires_at > now()
  RETURNING id
$$
""".replace("{_DEFINER}", _DEFINER)

_FILED = """
    EXISTS (SELECT 1 FROM person p WHERE p.id = pid AND p.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM application_person ap JOIN application a ON a.id = ap.application_id
               WHERE ap.person_id = pid AND a.created_by = rie_actor())
    OR EXISTS (SELECT 1 FROM snap_joined j JOIN application a ON a.id = j.application_id
               WHERE j.person_id = pid AND a.created_by = rie_actor())"""

# The person a link names, and a record merged into it or it into (one merge either way).
_SAME = """(l.person_id = pid
        OR EXISTS (SELECT 1 FROM person m WHERE m.id = pid AND m.merged_into_person_id = l.person_id)
        OR EXISTS (SELECT 1 FROM person m WHERE m.id = l.person_id AND m.merged_into_person_id = pid))"""

_OWN = """
    EXISTS (SELECT 1 FROM account_link l
      WHERE l.subject = rie_actor() AND l.ended_at IS NULL AND (
        (l.kind = 'self' AND ({_SAME}
          OR EXISTS (SELECT 1 FROM application a JOIN application_person ap ON ap.application_id = a.id
                     WHERE a.applicant_person_id = l.person_id AND ap.person_id = pid)
          OR EXISTS (SELECT 1 FROM application a JOIN snap_joined j ON j.application_id = a.id
                     WHERE a.applicant_person_id = l.person_id AND j.person_id = pid)))
        OR (l.kind = 'representative' AND {_SAME} AND EXISTS (
          SELECT 1 FROM person_fact f
          WHERE f.lineage_id = l.representative_lineage_id
            AND f.fact_type_code = 'authorized_representative'
            AND upper_inf(f.recorded_period)
            AND f.valid_period @> (now() AT TIME ZONE 'America/New_York')::date))))""".replace(
    "{_SAME}", _SAME
)


def _sees_person(own: bool) -> str:
    extra = f"\n  OR (rie_scope('own') AND ({_OWN}))" if own else ""
    return f"""
CREATE OR REPLACE FUNCTION rie_sees_person(pid uuid) RETURNS boolean
LANGUAGE sql STABLE {_DEFINER} AS $$
  SELECT rie_scope('all') OR (rie_scope('filed') AND ({_FILED}
  )){extra}
$$
"""


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("representative_lineage_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("issued_by", sa.String(200), nullable=False),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.String(200), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_account_link"),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_account_link_person_id_person"
        ),
        sa.UniqueConstraint("code_digest", name="uq_account_link_code_digest"),
        sa.CheckConstraint("kind IN ('self', 'representative')", name="ck_account_link_kind"),
        sa.CheckConstraint(
            "(kind = 'representative') = (representative_lineage_id IS NOT NULL)",
            name="ck_account_link_representative",
        ),
        sa.CheckConstraint(
            "(subject IS NULL) = (linked_at IS NULL)", name="ck_account_link_linked"
        ),
        sa.CheckConstraint("(ended_at IS NULL) = (ended_by IS NULL)", name="ck_account_link_ended"),
    )
    op.create_index("ix_account_link_person_id", TABLE, ["person_id"])
    op.create_index("ix_account_link_subject", TABLE, ["subject"])
    for statement in grant_ddl(TABLE, GRANT):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    # Staff see every link; a signed-in person, their own.
    scoped = "rie_has_context() AND (rie_scope('all') OR subject = rie_actor())"
    op.execute(
        f"CREATE POLICY {POLICY} ON {TABLE} TO {APP_ROLE} USING ({scoped}) WITH CHECK ({scoped})"
    )
    op.execute(LINK)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {LINK_FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {LINK_FUNCTION} TO {APP_ROLE}")
    op.execute(_sees_person(own=True))


def downgrade() -> None:
    op.execute(_sees_person(own=False))
    op.execute(f"DROP FUNCTION {LINK_FUNCTION}")
    op.execute(f"DROP POLICY {POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    op.drop_index("ix_account_link_subject", table_name=TABLE)
    op.drop_index("ix_account_link_person_id", table_name=TABLE)
    op.drop_table(TABLE)
