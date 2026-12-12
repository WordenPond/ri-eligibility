"""Row-level security (deny by default) and federal tax information segregated in ``fti``.

- ``rie_has_context()`` / ``rie_fti_allowed()`` read the transaction-local settings that
  ``app.db.context`` sets from the signed-in user's audit context.
- Every table the API uses enables RLS with one policy for ``rie_app``: rows are visible and
  writable only while a context is set. The schema owner is not bound (no FORCE).
- ``fti.fti_income`` holds IRS-sourced income, visible only when the context may read FTI.
  Existing IRS-sourced rows move there, and every public evidence table refuses the IRS source.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.privileges import APP_ROLE, EVIDENCE, grant_ddl, revoke_ddl
from app.db.temporal_ddl import (
    bitemporal_columns,
    bitemporal_ddl,
    bitemporal_indexes,
    bitemporal_table_args,
)

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FTI = "fti"
FTI_INCOME = "fti_income"
QUALIFIED = f"{FTI}.{FTI_INCOME}"
IRS = "fdsh_irs"

# Frozen here: tables added later enable RLS in their own migrations.
EVIDENCE_TABLES = (
    "disability",
    "employment",
    "expense",
    "immigration_status",
    "income",
    "institutional_stay",
    "living_group_member",
    "meal_group_member",
    "medicare_entitlement",
    "other_coverage",
    "parental_control",
    "person_demographic",
    "person_fact",
    "person_identifier",
    "person_name",
    "relationship",
    "residence",
    "resource_ownership",
    "resource_valuation",
    "tax_dependent_claim",
    "tax_filing_intent",
)
OTHER_API_TABLES = (
    "address",
    "audit_event",
    "fact_type",
    "identity_link",
    "living_group",
    "meal_group",
    "person",
    "resource",
)
CONTEXT_POLICY = "rie_context"
FTI_POLICY = "rie_fti"

INCOME_COLUMNS = (
    "id, fact_id, lineage_id, valid_period, recorded_period, source, "
    "verification_status, reported_by_person_id, reported_on, change_reason, person_id, "
    "income_type, amount, frequency, hours_per_week, business_expenses, employment_lineage_id, "
    "payer_name, attributes_type, attributes_version, attributes"
)

FUNCTIONS = """
CREATE FUNCTION rie_has_context() RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT coalesce(current_setting('rie.actor', true), '') <> ''
$$;
CREATE FUNCTION rie_fti_allowed() RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT public.rie_has_context() AND coalesce(current_setting('rie.fti', true), 'off') = 'on'
$$;
"""
MONEY = sa.Numeric(12, 2)


def _copy_income(source: str, target: str, where: str = "TRUE") -> str:
    # Built only from this module's constants, never from input.
    cols = INCOME_COLUMNS
    return f"INSERT INTO {target} ({cols}) SELECT {cols} FROM {source} WHERE {where}"  # noqa: S608


def _create_fti_income() -> None:
    op.create_table(
        FTI_INCOME,
        *bitemporal_columns(),
        sa.Column(
            "person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("public.person.id", name=f"fk_{FTI_INCOME}_person_id_person"),
            nullable=False,
        ),
        sa.Column("income_type", sa.String(30), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("frequency", sa.String(30), nullable=False),
        sa.Column("hours_per_week", sa.Numeric(5, 2), nullable=True),
        sa.Column("business_expenses", MONEY, nullable=True),
        sa.Column("employment_lineage_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("payer_name", sa.String(200), nullable=True),
        sa.Column("attributes_type", sa.String(50), nullable=True),
        sa.Column("attributes_version", sa.SmallInteger(), nullable=True),
        sa.Column("attributes", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.ForeignKeyConstraint(
            ["attributes_type", "attributes_version"],
            ["public.fact_type.code", "public.fact_type.version"],
            name=f"fk_{FTI_INCOME}_attributes_fact_type",
        ),
        *bitemporal_table_args(FTI_INCOME),
        *[
            sa.CheckConstraint(sql, name=name)
            for name, sql in (
                (
                    "attributes_typed",
                    "jsonb_typeof(attributes) = 'object' AND ((attributes_type IS NULL) = "
                    "(attributes_version IS NULL)) AND (attributes_type IS NOT NULL OR "
                    "attributes = '{}'::jsonb)",
                ),
                ("amount_non_negative", "amount >= 0"),
                ("hours_iff_hourly", "(frequency = 'hourly') = (hours_per_week IS NOT NULL)"),
                ("hours_range", "hours_per_week BETWEEN 0 AND 168"),
                (
                    "business_expenses_only_self_employment",
                    "business_expenses IS NULL OR (income_type = 'self_employment' "
                    "AND business_expenses >= 0)",
                ),
                (
                    "employment_only_earned",
                    "employment_lineage_id IS NULL OR income_type IN "
                    "('wages', 'tips', 'self_employment')",
                ),
                ("only_fti", f"source = '{IRS}'"),
            )
        ],
        schema=FTI,
    )
    for stmt in [
        *bitemporal_indexes(FTI_INCOME, FTI),
        *bitemporal_ddl(FTI_INCOME, FTI),
        f"CREATE INDEX ix_{FTI}_{FTI_INCOME}_person_id ON {QUALIFIED} (person_id)",
    ]:
        op.execute(stmt)


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA {FTI}")
    op.execute(f"REVOKE ALL ON SCHEMA {FTI} FROM PUBLIC")
    op.execute(f"GRANT USAGE ON SCHEMA {FTI} TO {APP_ROLE}")
    _create_fti_income()
    for stmt in grant_ddl(QUALIFIED, EVIDENCE):
        op.execute(stmt)

    # Move any IRS-sourced income out of the commingled table (owner-only purge flag).
    op.execute(_copy_income("income", QUALIFIED, f"source = '{IRS}'"))
    op.execute("SET LOCAL rie.allow_purge = 'on'")
    op.execute(f"DELETE FROM income WHERE source = '{IRS}'")  # noqa: S608 (constants)
    op.execute("SET LOCAL rie.allow_purge = 'off'")
    for table in EVIDENCE_TABLES:
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_no_fti CHECK (source <> '{IRS}')"
        )

    op.execute(FUNCTIONS)
    for table in (*EVIDENCE_TABLES, *OTHER_API_TABLES):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {CONTEXT_POLICY} ON {table} TO {APP_ROLE} "
            "USING (rie_has_context()) WITH CHECK (rie_has_context())"
        )
    op.execute(f"ALTER TABLE {QUALIFIED} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {FTI_POLICY} ON {QUALIFIED} TO {APP_ROLE} "
        "USING (public.rie_fti_allowed()) WITH CHECK (public.rie_fti_allowed())"
    )


def downgrade() -> None:
    op.execute(f"DROP POLICY {FTI_POLICY} ON {QUALIFIED}")
    for table in (*EVIDENCE_TABLES, *OTHER_API_TABLES):
        op.execute(f"DROP POLICY {CONTEXT_POLICY} ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION rie_fti_allowed()")
    op.execute("DROP FUNCTION rie_has_context()")
    for table in EVIDENCE_TABLES:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_no_fti")
    op.execute(_copy_income(QUALIFIED, "income"))
    op.execute(revoke_ddl(QUALIFIED))
    op.drop_table(FTI_INCOME, schema=FTI)
    op.execute(f"REVOKE USAGE ON SCHEMA {FTI} FROM {APP_ROLE}")
    op.execute(f"DROP SCHEMA {FTI}")
