"""Household graph: relationships, addresses, residence, living/meal groups, tax facts.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.temporal_ddl import (
    bitemporal_columns,
    bitemporal_ddl,
    bitemporal_indexes,
    bitemporal_table_args,
)

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVIDENCE_TABLES = (
    "relationship",
    "residence",
    "living_group_member",
    "meal_group_member",
    "parental_control",
    "tax_filing_intent",
    "tax_dependent_claim",
)

LEGAL_TYPES = "('legal_guardian', 'ward', 'caretaker_relative', 'cared_for_child')"


def _fk(column: str, table: str, target: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(
        column,
        pg.UUID(as_uuid=True),
        sa.ForeignKey(f"{target}.id", name=f"fk_{table}_{column}_{target}"),
        nullable=nullable,
    )


def _evidence(
    table: str, *columns: sa.Column[object], checks: Sequence[tuple[str, str]] = ()
) -> None:
    op.create_table(
        table,
        *bitemporal_columns(),
        *columns,
        *bitemporal_table_args(table),
        *[sa.CheckConstraint(sql, name=f"ck_{table}_{name}") for name, sql in checks],
    )


def _exclude(table: str, name: str, columns: str) -> None:
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT ex_{table}_{name} EXCLUDE USING gist "
        f"({columns}, valid_period WITH &&, recorded_period WITH &&)"
    )


def _group(table: str) -> None:
    op.create_table(
        table,
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
    )


def upgrade() -> None:
    _evidence(
        "relationship",
        _fk("from_person_id", "relationship", "person"),
        _fk("to_person_id", "relationship", "person"),
        sa.Column("rel_type", sa.String(30), nullable=False),
        sa.Column("rel_category", sa.String(30), nullable=False),
        checks=[
            ("canonical_order", "from_person_id < to_person_id"),
            (
                "category_matches_type",
                f"(rel_category = 'legal') = (rel_type IN {LEGAL_TYPES})",
            ),
        ],
    )

    op.create_table(
        "address",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("line1", sa.String(100), nullable=False),
        sa.Column("line2", sa.String(100), nullable=True),
        sa.Column("city", sa.String(60), nullable=False),
        sa.Column("state", sa.String(2), nullable=False),
        sa.Column("zip5", sa.String(5), nullable=False),
        sa.Column("zip4", sa.String(4), nullable=True),
        sa.Column("county_fips", sa.String(5), nullable=True),
        sa.Column("usps_validated", sa.Boolean(), nullable=False),
        sa.Column("normalized_key", sa.String(300), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_address"),
        sa.UniqueConstraint("normalized_key", name="uq_address_normalized_key"),
        sa.CheckConstraint("state ~ '^[A-Z]{2}$'", name="ck_address_state_format"),
        sa.CheckConstraint("zip5 ~ '^[0-9]{5}$'", name="ck_address_zip5_format"),
        sa.CheckConstraint("zip4 ~ '^[0-9]{4}$'", name="ck_address_zip4_format"),
        sa.CheckConstraint("county_fips ~ '^[0-9]{5}$'", name="ck_address_county_fips_format"),
    )

    _evidence(
        "residence",
        _fk("person_id", "residence", "person"),
        _fk("address_id", "residence", "address", nullable=True),
        sa.Column("residence_type", sa.String(30), nullable=False),
        sa.Column("living_arrangement", sa.String(30), nullable=False),
        checks=[
            (
                "address_unless_homeless",
                "address_id IS NOT NULL OR (residence_type = 'home' "
                "AND living_arrangement = 'homeless')",
            ),
        ],
    )

    _group("living_group")
    _evidence(
        "living_group_member",
        _fk("living_group_id", "living_group_member", "living_group"),
        _fk("person_id", "living_group_member", "person"),
    )
    _group("meal_group")
    _evidence(
        "meal_group_member",
        _fk("meal_group_id", "meal_group_member", "meal_group"),
        _fk("person_id", "meal_group_member", "person"),
    )

    _evidence(
        "parental_control",
        _fk("child_person_id", "parental_control", "person"),
        _fk("controlling_person_id", "parental_control", "person"),
        checks=[("not_self", "child_person_id <> controlling_person_id")],
    )

    _evidence(
        "tax_filing_intent",
        _fk("person_id", "tax_filing_intent", "person"),
        sa.Column("tax_year", sa.SmallInteger(), nullable=False),
        sa.Column("expects_to_file", sa.Boolean(), nullable=False),
        sa.Column("filing_status", sa.String(30), nullable=True),
        _fk("joint_filer_person_id", "tax_filing_intent", "person", nullable=True),
        checks=[
            ("tax_year_range", "tax_year BETWEEN 2000 AND 2100"),
            ("status_iff_filing", "expects_to_file = (filing_status IS NOT NULL)"),
            (
                "joint_filer_iff_joint",
                "(coalesce(filing_status, '') = 'married_filing_jointly') "
                "= (joint_filer_person_id IS NOT NULL)",
            ),
            ("joint_filer_not_self", "joint_filer_person_id <> person_id"),
        ],
    )
    _evidence(
        "tax_dependent_claim",
        _fk("claimant_person_id", "tax_dependent_claim", "person"),
        _fk("dependent_person_id", "tax_dependent_claim", "person"),
        sa.Column("tax_year", sa.SmallInteger(), nullable=False),
        sa.Column("expected", sa.Boolean(), nullable=False),
        sa.Column("claimed_on_last_return", sa.Boolean(), nullable=False),
        checks=[
            ("tax_year_range", "tax_year BETWEEN 2000 AND 2100"),
            ("not_self", "claimant_person_id <> dependent_person_id"),
        ],
    )

    for table in EVIDENCE_TABLES:
        for stmt in [*bitemporal_indexes(table), *bitemporal_ddl(table)]:
            op.execute(stmt)

    # One relationship per pair and category at a time (family + legal may coexist).
    _exclude(
        "relationship",
        "one_per_pair_category",
        "from_person_id WITH =, to_person_id WITH =, rel_category WITH =",
    )
    op.create_index("ix_relationship_to_person_id", "relationship", ["to_person_id"])
    op.create_index("ix_relationship_from_person_id", "relationship", ["from_person_id"])
    # One home, one mailing and one temporary residence per person at a time.
    _exclude("residence", "one_per_type", "person_id WITH =, residence_type WITH =")
    op.create_index("ix_residence_address_id", "residence", ["address_id"])
    # A person is in at most one living group and one meal group at a time.
    _exclude("living_group_member", "one_group_per_person", "person_id WITH =")
    _exclude("meal_group_member", "one_group_per_person", "person_id WITH =")
    op.create_index(
        "ix_living_group_member_living_group_id", "living_group_member", ["living_group_id"]
    )
    op.create_index("ix_meal_group_member_meal_group_id", "meal_group_member", ["meal_group_id"])
    _exclude(
        "parental_control",
        "one_per_pair",
        "child_person_id WITH =, controlling_person_id WITH =",
    )
    # One filing intent per person and tax year.
    _exclude("tax_filing_intent", "one_per_year", "person_id WITH =, tax_year WITH =")
    # Only one taxpayer may claim a given dependent for a year: the tie-breaker rules of
    # 26 USC 152(c)(4) and the multiple-support rule of 152(d)(3) each designate one.
    _exclude(
        "tax_dependent_claim",
        "one_claimant_per_year",
        "dependent_person_id WITH =, tax_year WITH =",
    )
    op.create_index(
        "ix_tax_dependent_claim_claimant_person_id",
        "tax_dependent_claim",
        ["claimant_person_id"],
    )


def downgrade() -> None:
    for table in reversed(EVIDENCE_TABLES):
        op.drop_table(table)
    op.drop_table("meal_group")
    op.drop_table("living_group")
    op.drop_table("address")
