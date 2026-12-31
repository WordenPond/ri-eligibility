"""What reports read of a determination, as a table of its own (#399): docs/architecture/reports.md.

Reports took three values out of every decision's input snapshot, and conclusions out of its trace.
Both are kept apart from their row, so each was one more read from disk: with 300,000 applications
that was most of a report's time (docs/architecture/load-test.md). ``determination_report`` holds
those values, written with each new determination (``DeterminationService.determine``).

Determinations are never changed, so nothing is added to their rows: this is a table beside them,
insert-only like them, and the decisions already made get theirs here, copied from what they
recorded. The copy is the same as ``report_of`` in ``app/services/determinations.py`` (a test
compares them). A decision that used federal tax information has neither snapshot nor trace on its
public row (#88), so it gets nothing from them here either.

It is visible as its determination is: the same policy, on a copy of ``person_id``.

Revision ID: 0043
Revises: 0042
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import immutable_ddl

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "determination_report"
POLICY = "rie_context"
# As ``REPORTED`` was when this ran; a later one copies what it adds itself.
REPORTED = (
    "expedited",
    "certification_months",
    "certification_type",
    "coverage_group",
    "community_engagement",
    "community_engagement_asked",
)


def _array(value: str) -> str:
    return f"CASE WHEN jsonb_typeof({value}) = 'array' THEN {value} ELSE '[]'::jsonb END"


LATE = " || ".join(
    _array(f"d.input_snapshot -> '{key}'") for key in ("late_on_day_30", "late_after_period")
)
NAMES = ", ".join(f"'{name}'" for name in REPORTED)
# Each determination's row, as ``report_of`` makes it (tests/test_determination_report.py).
SELECT = f"""
SELECT
    d.id,
    d.person_id,
    (d.input_snapshot ->> 'recertifies')::date,
    COALESCE(
        (SELECT jsonb_agg(
                    jsonb_build_object('fact', n -> 'fact', 'given_on', n -> 'given_on')
                    ORDER BY at)
         FROM jsonb_array_elements({LATE}) WITH ORDINALITY AS l(n, at)),
        '[]'::jsonb),
    COALESCE(
        (SELECT jsonb_object_agg(i ->> 'name', i -> 'value' ORDER BY at)
         FROM jsonb_array_elements({_array("d.trace -> 'inputs'")}) WITH ORDINALITY AS c(i, at)
         WHERE i ->> 'source' = 'derived'
           AND COALESCE(jsonb_array_length({_array("i -> 'derived_from'")}), 0) = 0
           AND i ->> 'name' IN ({NAMES})),
        '{{}}'::jsonb)
FROM determination d
"""  # noqa: S608 (constants)
COPY = f"INSERT INTO {TABLE} (determination_id, person_id, recertifies, late, concluded) {SELECT}"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column(
            "determination_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey(
                "determination.id", name="fk_determination_report_determination_id_determination"
            ),
            nullable=False,
        ),
        sa.Column(
            "person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("person.id", name="fk_determination_report_person_id_person"),
            nullable=False,
        ),
        sa.Column("recertifies", sa.Date(), nullable=True),
        sa.Column("late", pg.JSONB(), nullable=False),
        sa.Column("concluded", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("determination_id", name="pk_determination_report"),
    )
    op.execute(COPY)
    for statement in immutable_ddl(TABLE):
        op.execute(statement)
    for statement in grant_ddl(TABLE, APP_APPEND):
        op.execute(statement)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {POLICY} ON {TABLE} TO {APP_ROLE} "
        "USING (rie_has_context() AND (rie_scope('all') OR rie_sees_person(person_id))) "
        "WITH CHECK (rie_has_context() AND (rie_scope('all') OR rie_sees_person(person_id)))"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {POLICY} ON {TABLE}")
    op.execute(revoke_ddl(TABLE))
    for statement in immutable_ddl(TABLE, drop=True):
        op.execute(statement)
    op.drop_table(TABLE)
