"""Status evidence: immigration, disability, Medicare, other coverage, institutional stays.

Revision ID: 0007
Revises: 0006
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

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "immigration_status",
    "disability",
    "medicare_entitlement",
    "other_coverage",
    "institutional_stay",
)


def _person(table: str, column: str = "person_id", *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(
        column,
        pg.UUID(as_uuid=True),
        sa.ForeignKey("person.id", name=f"fk_{table}_{column}_person"),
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


def _evidence(table: str, *items: SchemaItem, checks: Sequence[tuple[str, str]]) -> None:
    op.create_table(
        table,
        *bitemporal_columns(),
        _person(table),
        *items,
        *_attributes(table),
        *bitemporal_table_args(table),
        *[sa.CheckConstraint(sql, name=name) for name, sql in checks],
    )


def upgrade() -> None:
    _evidence(
        "immigration_status",
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("status_granted_on", sa.Date(), nullable=True),
        sa.Column("entry_date", sa.Date(), nullable=True),
        sa.Column("prior_status", sa.String(30), nullable=True),
        sa.Column("document_type", sa.String(30), nullable=True),
        sa.Column("document_number_ciphertext", sa.String(255), nullable=True),
        sa.Column("document_expires_on", sa.Date(), nullable=True),
        sa.Column("save_case_number", sa.String(20), nullable=True),
        sa.Column("military_connection", sa.Boolean(), nullable=False),
        sa.Column("qualifying_quarters", sa.SmallInteger(), nullable=True),
        _person("immigration_status", "sponsor_person_id", nullable=True),
        checks=[
            (
                "citizen_has_no_noncitizen_detail",
                "status NOT IN ('us_citizen', 'us_national') OR (prior_status IS NULL "
                "AND sponsor_person_id IS NULL AND save_case_number IS NULL)",
            ),
            (
                "prior_status_only_for_lpr",
                "prior_status IS NULL OR (status = 'lawful_permanent_resident' "
                "AND prior_status NOT IN ('us_citizen', 'us_national', "
                "'lawful_permanent_resident'))",
            ),
            (
                "document_detail_needs_type",
                "document_type IS NOT NULL OR (document_number_ciphertext IS NULL "
                "AND document_expires_on IS NULL)",
            ),
            ("quarters_range", "qualifying_quarters BETWEEN 0 AND 200"),
            ("not_own_sponsor", "sponsor_person_id <> person_id"),
        ],
    )
    _evidence(
        "disability",
        sa.Column("disability_type", sa.String(30), nullable=False),
        sa.Column("determined_by", sa.String(30), nullable=False),
        sa.Column("onset_date", sa.Date(), nullable=True),
        sa.Column("determined_on", sa.Date(), nullable=True),
        sa.Column("next_review_on", sa.Date(), nullable=True),
        sa.Column("va_rating_percent", sa.SmallInteger(), nullable=True),
        checks=[
            (
                "self_reported_not_determined",
                "determined_by <> 'self_reported' OR determined_on IS NULL",
            ),
            (
                "onset_before_determination",
                "onset_date IS NULL OR determined_on IS NULL OR onset_date <= determined_on",
            ),
            (
                "review_after_determination",
                "determined_on IS NULL OR next_review_on IS NULL OR next_review_on > determined_on",
            ),
            (
                "va_rating_only_from_va",
                "va_rating_percent IS NULL OR (determined_by = 'veterans_affairs' "
                "AND va_rating_percent BETWEEN 0 AND 100 AND va_rating_percent % 10 = 0)",
            ),
        ],
    )
    _evidence(
        "medicare_entitlement",
        sa.Column("part", sa.String(30), nullable=False),
        sa.Column("premium_free", sa.Boolean(), nullable=True),
        sa.Column("plan_id", sa.String(20), nullable=True),
        sa.Column("state_buy_in", sa.Boolean(), nullable=False),
        checks=[
            ("premium_free_part_a", "(part = 'a') = (premium_free IS NOT NULL)"),
            ("plan_only_for_c_and_d", "plan_id IS NULL OR part IN ('c', 'd')"),
            ("buy_in_only_for_a_and_b", "NOT state_buy_in OR part IN ('a', 'b')"),
        ],
    )
    _evidence(
        "other_coverage",
        sa.Column("coverage_type", sa.String(30), nullable=False),
        sa.Column("carrier_name", sa.String(200), nullable=False),
        _person("other_coverage", "policy_holder_person_id", nullable=True),
        sa.Column("employer_name", sa.String(200), nullable=True),
        sa.Column("policy_number_ciphertext", sa.String(255), nullable=True),
        sa.Column("policy_last4", sa.String(4), nullable=True),
        sa.Column("employee_premium", sa.Numeric(12, 2), nullable=True),
        sa.Column("premium_frequency", sa.String(30), nullable=True),
        checks=[
            (
                "employer_only_for_job_coverage",
                "employer_name IS NULL OR coverage_type IN ('employer', 'cobra', 'retiree')",
            ),
            (
                "premium_with_frequency",
                "(employee_premium IS NULL) = (premium_frequency IS NULL) "
                "AND coalesce(employee_premium, 0) >= 0 "
                "AND coalesce(premium_frequency, 'monthly') <> 'hourly'",
            ),
            (
                "policy_last4_with_number",
                "(policy_number_ciphertext IS NULL) = (policy_last4 IS NULL)",
            ),
        ],
    )
    _evidence(
        "institutional_stay",
        sa.Column("facility_type", sa.String(30), nullable=False),
        sa.Column("facility_name", sa.String(200), nullable=False),
        sa.Column("facility_npi", sa.String(10), nullable=True),
        sa.Column("pending_disposition", sa.Boolean(), nullable=True),
        sa.Column("expected_discharge_on", sa.Date(), nullable=True),
        checks=[
            ("npi_format", "facility_npi ~ '^[0-9]{10}$'"),
            (
                "pending_disposition_only_correctional",
                "(facility_type = 'correctional') = (pending_disposition IS NOT NULL)",
            ),
        ],
    )

    for table in TABLES:
        for stmt in [*bitemporal_indexes(table), *bitemporal_ddl(table)]:
            op.execute(stmt)
        op.create_index(f"ix_{table}_person_id", table, ["person_id"])
    # One immigration status at a time; one row per Medicare part at a time; one stay at a
    # time (a transfer ends one stay and starts the next).
    op.execute(
        "ALTER TABLE immigration_status ADD CONSTRAINT ex_immigration_status_one_per_person "
        "EXCLUDE USING gist (person_id WITH =, valid_period WITH &&, recorded_period WITH &&)"
    )
    op.execute(
        "ALTER TABLE medicare_entitlement ADD CONSTRAINT ex_medicare_entitlement_one_per_part "
        "EXCLUDE USING gist (person_id WITH =, part WITH =, valid_period WITH &&, "
        "recorded_period WITH &&)"
    )
    op.execute(
        "ALTER TABLE institutional_stay ADD CONSTRAINT ex_institutional_stay_one_at_a_time "
        "EXCLUDE USING gist (person_id WITH =, valid_period WITH &&, recorded_period WITH &&)"
    )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
