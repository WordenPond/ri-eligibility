"""Fact-type registry mirror and the generic person_fact evidence table (#16)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.schema import SchemaItem

from app.db.base import Base
from app.db.temporal import EvidenceBase


class FactTypeRecord(Base):
    """A registered fact-type version. Immutable once written (enforced by trigger)."""

    __tablename__ = "fact_type"

    code: Mapped[str] = mapped_column(String(50), primary_key=True)
    version: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    json_schema: Mapped[dict[str, Any]] = mapped_column(JSONB)
    data_classes: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PersonFact(EvidenceBase):
    """A fact of a registered type about a person; ``attributes`` match that exact version."""

    __tablename__ = "person_fact"

    person_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("person.id"), index=True
    )
    fact_type_code: Mapped[str] = mapped_column(String(50))
    fact_type_version: Mapped[int] = mapped_column(SmallInteger)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        return (
            ForeignKeyConstraint(
                ["fact_type_code", "fact_type_version"],
                ["fact_type.code", "fact_type.version"],
                name="fk_person_fact_fact_type",
            ),
            CheckConstraint("jsonb_typeof(attributes) = 'object'", name="attributes_is_object"),
            Index("ix_person_fact_fact_type_code", "fact_type_code"),
        )
