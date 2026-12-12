"""Financial evidence: employment, income, expenses, resources and ownership.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg
from sqlalchemy.sql.schema import SchemaItem

from alembic import op
from app.db.temporal_ddl import (
    bitemporal_columns,
    bitemporal_ddl,
    bitemporal_indexes,
    bitemporal_table_args,
)

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVIDENCE_TABLES = ("employment", "income", "expense", "resource_valuation", "resource_ownership")
MONEY = sa.Numeric(12, 2)


def _fk(column: str, table: str, target: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(
        column,
        pg.UUID(as_uuid=True),
        sa.ForeignKey(f"{target}.id", name=f"fk_{table}_{column}_{target}"),
        nullable=nullable,
    )


def _attributes(table: str) -> list[SchemaItem]:
    return [
        sa.Column("attributes_type", sa.String(50), nullable=True),
        sa.Column("attributes_version", sa.SmallInteger(), nullable=True),
        sa.Column("attributes", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.ForeignKeyConstraint(
            ["attributes_type", "attributes_version"],
            ["fact_type.code", "fact_type.version"],
            name=f"fk_{table}_attributes_fact_type",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(attributes) = 'object' AND ((attributes_type IS NULL) = "
            "(attributes_version IS NULL)) AND (attributes_type IS NOT NULL OR "
            "attributes = '{}'::jsonb)",
            name="attributes_typed",
        ),
    ]


def _evidence(table: str, *items: SchemaItem, checks: Sequence[tuple[str, str]] = ()) -> None:
    op.create_table(
        table,
        *bitemporal_columns(),
        *items,
        *bitemporal_table_args(table),
        *[sa.CheckConstraint(sql, name=name) for name, sql in checks],
    )


def upgrade() -> None:
    _evidence(
        "employment",
        _fk("person_id", "employment", "person"),
        sa.Column("employer_name", sa.String(200), nullable=False),
        sa.Column("self_employed", sa.Boolean(), nullable=False),
        sa.Column("hours_per_week", sa.Numeric(5, 2), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        *_attributes("employment"),
        checks=[("hours_range", "hours_per_week BETWEEN 0 AND 168")],
    )
    _evidence(
        "income",
        _fk("person_id", "income", "person"),
        sa.Column("income_type", sa.String(30), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("frequency", sa.String(30), nullable=False),
        sa.Column("hours_per_week", sa.Numeric(5, 2), nullable=True),
        sa.Column("business_expenses", MONEY, nullable=True),
        sa.Column("employment_lineage_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("payer_name", sa.String(200), nullable=True),
        *_attributes("income"),
        checks=[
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
        ],
    )
    _evidence(
        "expense",
        _fk("person_id", "expense", "person"),
        sa.Column("expense_type", sa.String(30), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("frequency", sa.String(30), nullable=False),
        _fk("for_person_id", "expense", "person", nullable=True),
        _fk("address_id", "expense", "address", nullable=True),
        *_attributes("expense"),
        checks=[("amount_non_negative", "amount >= 0"), ("not_hourly", "frequency <> 'hourly'")],
    )
    op.create_table(
        "resource",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_resource"),
    )
    _evidence(
        "resource_valuation",
        _fk("resource_id", "resource_valuation", "resource"),
        sa.Column("resource_type", sa.String(30), nullable=False),
        sa.Column("fair_market_value", MONEY, nullable=False),
        sa.Column("encumbrance", MONEY, nullable=False),
        sa.Column("cash_surrender_value", MONEY, nullable=True),
        sa.Column("institution_name", sa.String(200), nullable=True),
        sa.Column("account_number_ciphertext", sa.String(255), nullable=True),
        sa.Column("account_last4", sa.String(4), nullable=True),
        *_attributes("resource_valuation"),
        checks=[
            (
                "values_non_negative",
                "fair_market_value >= 0 AND encumbrance >= 0 "
                "AND coalesce(cash_surrender_value, 0) >= 0",
            ),
            (
                "account_last4_with_number",
                "(account_number_ciphertext IS NULL) = (account_last4 IS NULL)",
            ),
        ],
    )
    _evidence(
        "resource_ownership",
        _fk("resource_id", "resource_ownership", "resource"),
        _fk("person_id", "resource_ownership", "person"),
        sa.Column("ownership_share", sa.Numeric(5, 4), nullable=False),
        sa.Column("can_access", sa.Boolean(), nullable=False),
        checks=[("share_range", "ownership_share > 0 AND ownership_share <= 1")],
    )

    for table in EVIDENCE_TABLES:
        for stmt in [*bitemporal_indexes(table), *bitemporal_ddl(table)]:
            op.execute(stmt)
    for table in ("employment", "income", "expense", "resource_ownership"):
        op.create_index(f"ix_{table}_person_id", table, ["person_id"])
    for table in ("resource_valuation", "resource_ownership"):
        op.create_index(f"ix_{table}_resource_id", table, ["resource_id"])
    # One description/value of a resource at a time; one ownership row per owner at a time.
    op.execute(
        "ALTER TABLE resource_valuation ADD CONSTRAINT ex_resource_valuation_one_per_resource "
        "EXCLUDE USING gist (resource_id WITH =, valid_period WITH &&, recorded_period WITH &&)"
    )
    op.execute(
        "ALTER TABLE resource_ownership ADD CONSTRAINT ex_resource_ownership_one_per_owner "
        "EXCLUDE USING gist (resource_id WITH =, person_id WITH =, valid_period WITH &&, "
        "recorded_period WITH &&)"
    )


def downgrade() -> None:
    for table in reversed(EVIDENCE_TABLES):
        op.drop_table(table)
    op.drop_table("resource")
