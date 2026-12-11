"""Fact-type registry and generic person_fact evidence; immutable-row guard.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.db.temporal_ddl import (
    IMMUTABLE_FUNCTION,
    bitemporal_columns,
    bitemporal_ddl,
    bitemporal_indexes,
    bitemporal_table_args,
    immutable_ddl,
)

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(IMMUTABLE_FUNCTION)
    op.create_table(
        "fact_type",
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("json_schema", pg.JSONB(), nullable=False),
        sa.Column("data_classes", pg.ARRAY(sa.String(20)), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("code", "version", name="pk_fact_type"),
        sa.CheckConstraint("version >= 1", name="ck_fact_type_version_positive"),
    )
    op.create_table(
        "person_fact",
        *bitemporal_columns(),
        sa.Column(
            "person_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("person.id", name="fk_person_fact_person_id_person"),
            nullable=False,
        ),
        sa.Column("fact_type_code", sa.String(50), nullable=False),
        sa.Column("fact_type_version", sa.SmallInteger(), nullable=False),
        sa.Column("attributes", pg.JSONB(), nullable=False),
        *bitemporal_table_args("person_fact"),
        sa.ForeignKeyConstraint(
            ["fact_type_code", "fact_type_version"],
            ["fact_type.code", "fact_type.version"],
            name="fk_person_fact_fact_type",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(attributes) = 'object'", name="ck_person_fact_attributes_is_object"
        ),
    )
    for stmt in [*bitemporal_indexes("person_fact"), *bitemporal_ddl("person_fact")]:
        op.execute(stmt)
    op.create_index("ix_person_fact_person_id", "person_fact", ["person_id"])
    op.create_index("ix_person_fact_fact_type_code", "person_fact", ["fact_type_code"])
    # Registered versions and addresses never change once written.
    for table in ("fact_type", "address"):
        for stmt in immutable_ddl(table):
            op.execute(stmt)


def downgrade() -> None:
    op.drop_table("person_fact")
    op.drop_table("fact_type")
    for stmt in immutable_ddl("address", drop=True):
        op.execute(stmt)
    op.execute("DROP FUNCTION IF EXISTS rie_immutable_guard()")
