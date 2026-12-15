"""Determinations that use federal tax information keep their snapshot and trace in ``fti`` (#88).

A determination stores its whole input snapshot and explanation trace. When those include
IRS-sourced data (FTI), they may not be copied into the public ``determination`` table (IRS Pub
1075). Until now such determinations were refused. Now:

- ``determination.fti`` says that the determination used FTI. Its ``input_snapshot``,
  ``input_hash``, ``trace`` and ``trace_hash`` are then empty, and filled otherwise (a check).
- ``fti.fti_determination`` holds those four, one row per such determination. It is insert-only
  like ``determination`` and visible only under the ``rie_fti`` policy (FTI access).

The downgrade refuses while any determination used FTI: putting its snapshot and trace back in the
public table would commingle FTI, and dropping them would lose the record of a decision.

Revision ID: 0023
Revises: 0022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_APPEND, APP_ROLE, FTI_POLICY, grant_ddl, revoke_ddl

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FTI = "fti"
TABLE = "fti_determination"
QUALIFIED = f"{FTI}.{TABLE}"
HELD = ("input_snapshot", "input_hash", "trace", "trace_hash")
CHECK = "ck_determination_fti_apart"
REFUSE_DOWNGRADE = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM determination WHERE fti) THEN
    RAISE EXCEPTION 'determinations that used federal tax information exist; '
      'downgrading would commingle FTI or lose them (#88)';
  END IF;
END $$
"""


def upgrade() -> None:
    op.add_column(
        "determination",
        sa.Column("fti", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    for column in HELD:
        op.alter_column("determination", column, nullable=True)
    held = ", ".join(HELD)
    op.create_check_constraint(
        CHECK.removeprefix("ck_determination_"),
        "determination",
        f"CASE WHEN fti THEN num_nonnulls({held}) = 0 ELSE num_nulls({held}) = 0 END",
    )
    op.create_table(
        TABLE,
        sa.Column("determination_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("input_snapshot", pg.JSONB(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("trace", pg.JSONB(), nullable=False),
        sa.Column("trace_hash", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["determination_id"],
            ["public.determination.id"],
            name=f"fk_{TABLE}_determination_id_determination",
        ),
        sa.PrimaryKeyConstraint("determination_id", name=f"pk_{TABLE}"),
        schema=FTI,
    )
    op.execute(
        f"CREATE TRIGGER tr_{TABLE}_immutable BEFORE UPDATE OR DELETE ON {QUALIFIED} "
        "FOR EACH ROW EXECUTE FUNCTION public.rie_immutable_guard()"
    )
    op.execute(
        f"CREATE TRIGGER tr_{TABLE}_immutable_truncate BEFORE TRUNCATE ON {QUALIFIED} "
        "FOR EACH STATEMENT EXECUTE FUNCTION public.rie_immutable_guard()"
    )
    for statement in grant_ddl(QUALIFIED, APP_APPEND):
        op.execute(statement)
    op.execute(f"ALTER TABLE {QUALIFIED} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {FTI_POLICY} ON {QUALIFIED} TO {APP_ROLE} "
        "USING (public.rie_fti_allowed()) WITH CHECK (public.rie_fti_allowed())"
    )


def downgrade() -> None:
    op.execute(REFUSE_DOWNGRADE)
    op.execute(f"DROP POLICY {FTI_POLICY} ON {QUALIFIED}")
    op.execute(revoke_ddl(QUALIFIED))
    op.drop_table(TABLE, schema=FTI)
    op.drop_constraint(CHECK.removeprefix("ck_determination_"), "determination", type_="check")
    for column in HELD:
        op.alter_column("determination", column, nullable=False)
    op.drop_column("determination", "fti")
