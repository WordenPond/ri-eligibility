"""Notices of a fair hearing and of its decision (#47): docs/architecture/appeals.md.

Three insert-only tables, each an event on a hearing request: what the hearing officer wrote about a
decision (``hearing_decision_text``), that a hearing which was over goes on
(``hearing_reopening``), and that a notice was given (``hearing_notice``). A reopened hearing is
decided again, so there is one decision a round instead of one a request.

The downgrade refuses, and changes nothing, once a hearing was decided twice: the older schema
can't hold both decisions.

Revision ID: 0039
Revises: 0038
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEDULE = "hearing_schedule"
DECISION = "hearing_decision"
TEXT = "hearing_decision_text"
REOPENING = "hearing_reopening"
NOTICE = "hearing_notice"

POLICY = "rie_context"
# As for hearing_schedule and hearing_decision (0034): seen by whoever sees the request's person.
SCOPED = (
    "rie_has_context() AND (rie_scope('all') OR EXISTS (SELECT 1 FROM hearing_request r "
    "WHERE r.id = hearing_request_id AND rie_sees_person(r.person_id)))"
)


def _event(table: str, *columns: sa.schema.SchemaItem) -> None:
    op.create_table(
        table,
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("hearing_request_id", pg.UUID(as_uuid=True), nullable=False),
        *columns,
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.ForeignKeyConstraint(
            ["hearing_request_id"],
            ["hearing_request.id"],
            name=f"fk_{table}_hearing_request_id_hearing_request",
        ),
        sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
    )
    op.create_index(f"ix_{table}_hearing_request_id", table, ["hearing_request_id"])


def _names(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=f"fk_{table}_{column}_{target}")


def upgrade() -> None:
    op.add_column(
        SCHEDULE,
        sa.Column("less_notice", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        DECISION, sa.Column("round", sa.Integer(), server_default=sa.text("1"), nullable=False)
    )
    op.add_column(DECISION, sa.Column("withdrawn_orally", sa.Boolean(), nullable=True))
    op.drop_constraint("uq_hearing_decision_request", DECISION, type_="unique")
    op.create_unique_constraint(
        "uq_hearing_decision_round", DECISION, ["hearing_request_id", "round"]
    )

    _event(
        TEXT,
        sa.Column("hearing_decision_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("language", sa.String(5), nullable=False),
        sa.Column("facts", sa.Text(), nullable=True),
        sa.Column("conclusions", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("regulations", sa.Text(), nullable=True),
        sa.Column("effect", sa.Text(), nullable=True),
        _names(TEXT, "hearing_decision_id", DECISION),
    )
    op.create_index(f"ix_{TEXT}_hearing_decision_id", TEXT, ["hearing_decision_id"])
    _event(
        REOPENING,
        sa.Column("hearing_decision_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("asked_on", sa.Date(), nullable=False),
        _names(REOPENING, "hearing_decision_id", DECISION),
        sa.UniqueConstraint("hearing_decision_id", name="uq_hearing_reopening_decision"),
    )
    _event(
        NOTICE,
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("hearing_schedule_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("hearing_decision_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("language", sa.String(5), nullable=False),
        sa.Column("wording_version", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("given_on", sa.Date(), nullable=False),
        sa.Column("representative_lineage_id", pg.UUID(as_uuid=True), nullable=True),
        _names(NOTICE, "hearing_schedule_id", SCHEDULE),
        _names(NOTICE, "hearing_decision_id", DECISION),
    )
    op.create_index(f"ix_{NOTICE}_hearing_schedule_id", NOTICE, ["hearing_schedule_id"])
    op.create_index(f"ix_{NOTICE}_hearing_decision_id", NOTICE, ["hearing_decision_id"])

    for table in (TEXT, REOPENING, NOTICE):
        for statement in immutable_ddl(table):
            op.execute(statement)
        for statement in grant_ddl(table, APP_APPEND):
            op.execute(statement)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {POLICY} ON {table} TO {APP_ROLE} "
            f"USING ({SCOPED}) WITH CHECK ({SCOPED})"
        )


def downgrade() -> None:
    # First, so that it fails before anything is dropped when a hearing was decided twice.
    op.create_unique_constraint("uq_hearing_decision_request", DECISION, ["hearing_request_id"])
    for table in (NOTICE, REOPENING, TEXT):
        op.execute(f"DROP POLICY {POLICY} ON {table}")
        op.execute(revoke_ddl(table))
        for statement in immutable_ddl(table, drop=True):
            op.execute(statement)
        op.drop_table(table)
    op.drop_constraint("uq_hearing_decision_round", DECISION, type_="unique")
    op.drop_column(DECISION, "withdrawn_orally")
    op.drop_column(DECISION, "round")
    op.drop_column(SCHEDULE, "less_notice")
