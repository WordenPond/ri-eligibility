"""Fair hearings and appeals (#47): docs/architecture/appeals.md.

Three insert-only tables, following the ``determination``/``notice_delivery`` pattern: one
immutable intake fact (``hearing_request``) and two kinds of event layered on top
(``hearing_schedule``, ``hearing_decision``), read by latest. ``hearing_decision`` allows at most
one row per request: a hearing is decided once.

Revision ID: 0034
Revises: 0033
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REQUEST = "hearing_request"
SCHEDULE = "hearing_schedule"
DECISION = "hearing_decision"

POLICY = "rie_context"

# Scoped like determination/notice_delivery (#20, record-scope.md): a request names the person
# directly; schedule and decision are events on a request, so they join through it.
_THROUGH_REQUEST = (
    f"EXISTS (SELECT 1 FROM {REQUEST} r WHERE r.id = hearing_request_id "  # noqa: S608
    "AND rie_sees_person(r.person_id))"
)
_SCOPE = {
    REQUEST: "rie_sees_person(person_id)",
    SCHEDULE: _THROUGH_REQUEST,
    DECISION: _THROUGH_REQUEST,
}


def upgrade() -> None:
    op.create_table(
        REQUEST,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("program", sa.String(30), nullable=False),
        sa.Column("person_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "other_person_ids",
            pg.ARRAY(pg.UUID(as_uuid=True)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("application_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("determination_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_on", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("continued_benefits_elected", sa.Boolean(), nullable=False),
        sa.Column("expedited", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name="fk_hearing_request_person_id_person"
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["application.id"],
            name="fk_hearing_request_application_id_application",
        ),
        sa.ForeignKeyConstraint(
            ["determination_id"],
            ["determination.id"],
            name="fk_hearing_request_determination_id_determination",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_hearing_request"),
    )
    op.create_index("ix_hearing_request_person_id", REQUEST, ["person_id"])
    op.create_index("ix_hearing_request_application_id", REQUEST, ["application_id"])
    op.create_index("ix_hearing_request_determination_id", REQUEST, ["determination_id"])

    op.create_table(
        SCHEDULE,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("hearing_request_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "adjustment_conference",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["hearing_request_id"],
            ["hearing_request.id"],
            name="fk_hearing_schedule_hearing_request_id_hearing_request",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_hearing_schedule"),
    )
    op.create_index("ix_hearing_schedule_hearing_request_id", SCHEDULE, ["hearing_request_id"])

    op.create_table(
        DECISION,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("hearing_request_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("decided_on", sa.Date(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("redecide_application_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("redecide_month", sa.Date(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["hearing_request_id"],
            ["hearing_request.id"],
            name="fk_hearing_decision_hearing_request_id_hearing_request",
        ),
        sa.ForeignKeyConstraint(
            ["redecide_application_id"],
            ["application.id"],
            name="fk_hearing_decision_redecide_application_id_application",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_hearing_decision"),
        sa.UniqueConstraint("hearing_request_id", name="uq_hearing_decision_request"),
    )
    op.create_index("ix_hearing_decision_hearing_request_id", DECISION, ["hearing_request_id"])

    for table in (REQUEST, SCHEDULE, DECISION):
        for statement in immutable_ddl(table):
            op.execute(statement)
        for statement in grant_ddl(table, APP_APPEND):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        scoped = f"rie_has_context() AND (rie_scope('all') OR {_SCOPE[table]})"
        op.execute(
            f"CREATE POLICY {POLICY} ON {table} TO {APP_ROLE} "
            f"USING ({scoped}) WITH CHECK ({scoped})"
        )


def downgrade() -> None:
    for table in (DECISION, SCHEDULE, REQUEST):
        op.execute(f"DROP POLICY {POLICY} ON {table}")
        op.execute(revoke_ddl(table))
        for statement in immutable_ddl(table, drop=True):
            op.execute(statement)
    op.drop_table(DECISION)
    op.drop_table(SCHEDULE)
    op.drop_table(REQUEST)
