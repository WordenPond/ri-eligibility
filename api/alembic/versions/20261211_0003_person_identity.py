"""Person identity: person, names, demographics, identifiers, identity links.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.temporal_ddl import (
    GUARD_FUNCTION,
    bitemporal_columns,
    bitemporal_ddl,
    bitemporal_indexes,
    bitemporal_table_args,
)

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVIDENCE_TABLES = ("person_name", "person_demographic", "person_identifier")


def _person_fk(table: str) -> sa.Column[object]:
    return sa.Column(
        "person_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("person.id", name=f"fk_{table}_person_id_person"),
        nullable=False,
    )


def upgrade() -> None:
    # Guard v2 also blocks TRUNCATE. 0002 installs the code's current guard, so on a fresh
    # database this is a no-op; on one already at 0002 it upgrades the function. v2 is a
    # strict superset of v1, so downgrade leaves it in place.
    op.execute(GUARD_FUNCTION)

    op.create_table(
        "person",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column(
            "merged_into_person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("person.id", name="fk_person_merged_into_person_id_person"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_person"),
        sa.CheckConstraint(
            "(status = 'merged') = (merged_into_person_id IS NOT NULL)",
            name="ck_person_merged_has_target",
        ),
        sa.CheckConstraint("merged_into_person_id <> id", name="ck_person_not_merged_into_self"),
    )

    op.create_table(
        "person_name",
        *bitemporal_columns(),
        _person_fk("person_name"),
        sa.Column("name_use", sa.String(30), nullable=False),
        sa.Column("given_name", sa.String(100), nullable=False),
        sa.Column("middle_name", sa.String(100), nullable=True),
        sa.Column("family_name", sa.String(100), nullable=False),
        sa.Column("suffix", sa.String(20), nullable=True),
        *bitemporal_table_args("person_name"),
    )
    op.create_table(
        "person_demographic",
        *bitemporal_columns(),
        _person_fk("person_demographic"),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("sex_at_birth", sa.String(30), nullable=False),
        sa.Column("gender_identity", sa.String(50), nullable=True),
        sa.Column("race", pg.ARRAY(sa.String(50)), nullable=False),
        sa.Column("ethnicity", pg.ARRAY(sa.String(50)), nullable=False),
        sa.Column("preferred_language", sa.String(10), nullable=False),
        sa.Column("needs_interpreter", sa.Boolean(), nullable=False),
        *bitemporal_table_args("person_demographic"),
    )
    op.create_table(
        "person_identifier",
        *bitemporal_columns(),
        _person_fk("person_identifier"),
        sa.Column("id_type", sa.String(30), nullable=False),
        sa.Column("value_ciphertext", sa.String(255), nullable=False),
        sa.Column("value_blind_index", sa.String(64), nullable=False),
        sa.Column("last4", sa.String(4), nullable=False),
        sa.Column("issuer", sa.String(50), nullable=True),
        *bitemporal_table_args("person_identifier"),
    )
    op.create_index(
        "ix_person_identifier_value_blind_index", "person_identifier", ["value_blind_index"]
    )

    for table in EVIDENCE_TABLES:
        for stmt in [*bitemporal_indexes(table), *bitemporal_ddl(table)]:
            op.execute(stmt)

    # Business singletons (one current value per slot at any instant):
    op.execute(
        "ALTER TABLE person_name ADD CONSTRAINT ex_person_name_one_legal_and_preferred "
        "EXCLUDE USING gist (person_id WITH =, name_use WITH =, valid_period WITH &&, "
        "recorded_period WITH &&) WHERE (name_use IN ('legal', 'preferred'))"
    )
    op.execute(
        "ALTER TABLE person_demographic ADD CONSTRAINT ex_person_demographic_one_per_person "
        "EXCLUDE USING gist (person_id WITH =, valid_period WITH &&, recorded_period WITH &&)"
    )
    op.execute(
        "ALTER TABLE person_identifier ADD CONSTRAINT ex_person_identifier_one_per_type "
        "EXCLUDE USING gist (person_id WITH =, id_type WITH =, valid_period WITH &&, "
        "recorded_period WITH &&)"
    )
    # The same identifier value can't belong to two different people at the same time.
    op.execute(
        "ALTER TABLE person_identifier ADD CONSTRAINT ex_person_identifier_value_unique "
        "EXCLUDE USING gist (id_type WITH =, value_blind_index WITH =, person_id WITH <>, "
        "valid_period WITH &&, recorded_period WITH &&)"
    )

    op.create_table(
        "identity_link",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("source_system", sa.String(50), nullable=False),
        sa.Column("source_record_id", sa.String(100), nullable=False),
        sa.Column(
            "person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("person.id", name="fk_identity_link_person_id_person"),
            nullable=False,
        ),
        sa.Column("match_method", sa.String(30), nullable=False),
        sa.Column("match_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("unlinked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unlink_reason", sa.String(200), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_identity_link"),
    )
    op.create_index(
        "uq_identity_link_active_source_record",
        "identity_link",
        ["source_system", "source_record_id"],
        unique=True,
        postgresql_where=sa.text("unlinked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("identity_link")
    for table in reversed(EVIDENCE_TABLES):
        op.drop_table(table)
    op.drop_table("person")
