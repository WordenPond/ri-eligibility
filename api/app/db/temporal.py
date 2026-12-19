"""Bitemporal evidence: the storage pattern for every fact about a person (ADR 0005).

Every evidence row records two independent time dimensions:

* ``valid_period`` (``daterange``): when the fact is true *in the world*
  (e.g. "earns $520 biweekly from 2026-03-01").
* ``recorded_period`` (``tstzrange``): when the system *believed* this row
  (from the transaction that inserted it until the transaction that superseded it).

Rows are append-only. Nothing is updated in place except closing ``recorded_period`` when a
row is superseded, and nothing is deleted (except a deliberate, flagged legal purge). The
database enforces this with a trigger, so history cannot be silently rewritten.

Identity:

* ``fact_id``: one logical fact. All *corrections* of it share the ``fact_id``.
* ``lineage_id``: one ongoing stream of facts (e.g. "Ana's job at Synthetic Grocery").
  A *change* (succession) ends one fact and starts the next in the same lineage.

Two exclusion constraints keep the timeline consistent:

1. A fact has at most one version believed at any instant.
2. Within a lineage, no two facts overlap in *both* valid time and recorded time.
"""

import uuid
from datetime import date
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import CheckConstraint, Date, Enum, Text, text
from sqlalchemy.dialects.postgresql import DATERANGE, TSTZRANGE, UUID, Range
from sqlalchemy.orm import Mapped, declared_attr, mapped_column
from sqlalchemy.sql.schema import SchemaItem

from app.db.base import Base, UUIDPrimaryKeyMixin

# Unbounded upper (NULL), not 'infinity': upper_inf() is true for both, but only an unbounded
# range round-trips to Python (psycopg cannot represent an infinite timestamp).
OPEN_RECORDED = text("tstzrange(now(), NULL, '[)')")


# Schema for federal tax information (IRS Pub 1075 segregation).
# See docs/architecture/database-roles.md.
FTI_SCHEMA = "fti"


class EvidenceSource(StrEnum):
    """Where a fact came from (drives verification rules and notices)."""

    SELF_ATTESTED = "self_attested"
    CASEWORKER = "caseworker"
    DOCUMENT = "document"
    COLLATERAL_CONTACT = "collateral_contact"
    FDSH_SSA = "fdsh_ssa"
    FDSH_VLP = "fdsh_vlp"
    FDSH_IRS = "fdsh_irs"  # FTI
    WORK_NUMBER = "work_number"
    SWICA = "swica"
    SSA_SVES = "ssa_sves"
    UI_AGENCY = "ui_agency"  # pays unemployment insurance (7 CFR 272.8(a)(1)(iv))
    TANF_AGENCY = "tanf_agency"  # pays TANF, RI Works (7 CFR 272.8(a)(2)(i))
    SSA_LIS_LEAD = "ssa_lis_lead"
    CMS_MMA = "cms_mma"
    NAC = "nac"  # the National Accuracy Clearinghouse (7 CFR 272.18)
    AVS = "avs"  # an asset verification system (Social Security Act 1940)
    SYNTHETIC = "synthetic"


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    PENDING = "pending"
    VERIFIED = "verified"
    REASONABLY_COMPATIBLE = "reasonably_compatible"
    DISCREPANT = "discrepant"
    NOT_REQUIRED = "not_required"


def valid_range(start: date, end: date | None = None) -> Range[date]:
    """A half-open ``[start, end)`` valid period; ``end=None`` means open-ended."""
    if end is not None and end <= start:
        raise ValueError(f"valid period end {end} must be after start {start}")
    return Range(start, end, bounds="[)")


class BitemporalMixin:
    """Columns shared by every evidence table. Subclass :class:`EvidenceBase` rather than this.

    Concrete tables must install the guard trigger and exclusion constraints with
    :func:`app.db.temporal_ddl.bitemporal_ddl` in their migration.
    """

    # Columns that describe a row version rather than the fact itself. Everything else is
    # "payload" and is copied forward on corrections and changes.
    TEMPORAL_COLUMNS = frozenset(
        {
            "id",
            "fact_id",
            "lineage_id",
            "valid_period",
            "recorded_period",
            "source",
            "verification_status",
            "reported_by_person_id",
            "reported_on",
            "change_reason",
        }
    )

    fact_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    lineage_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    valid_period: Mapped[Range[date]] = mapped_column(DATERANGE)
    recorded_period: Mapped[Range[object]] = mapped_column(TSTZRANGE, server_default=OPEN_RECORDED)
    source: Mapped[EvidenceSource] = mapped_column(
        Enum(
            EvidenceSource,
            native_enum=False,
            length=40,
            validate_strings=True,
            values_callable=lambda e: [m.value for m in e],
        )
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(
            VerificationStatus,
            native_enum=False,
            length=30,
            validate_strings=True,
            values_callable=lambda e: [m.value for m in e],
        ),
        default=VerificationStatus.UNVERIFIED,
    )
    reported_by_person_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reported_on: Mapped[date | None] = mapped_column(Date)
    change_reason: Mapped[str | None] = mapped_column(Text)

    # Tables in the fti schema hold federal tax information; everywhere else it is refused.
    __schema__: ClassVar[str | None] = None

    @declared_attr.directive
    def __table_args__(cls) -> tuple[Any, ...]:  # noqa: N805
        args: list[Any] = [
            CheckConstraint("NOT isempty(valid_period)", name="valid_period_not_empty"),
            CheckConstraint("NOT lower_inf(valid_period)", name="valid_period_has_start"),
            *cls.extra_table_args(),
        ]
        if cls.__schema__ != FTI_SCHEMA:
            # FTI must stay segregated (IRS Pub 1075): only the fti schema may hold it.
            irs = EvidenceSource.FDSH_IRS.value
            args.append(CheckConstraint(f"source <> '{irs}'", name="no_fti"))
        if cls.__schema__:
            args.append({"schema": cls.__schema__})
        return tuple(args)

    @classmethod
    def extra_table_args(cls) -> tuple[SchemaItem, ...]:
        """Override to add constraints/indexes without losing the temporal checks."""
        return ()

    @classmethod
    def payload_columns(cls) -> list[str]:
        table = cls.__table__  # type: ignore[attr-defined]
        return [c.key for c in table.columns if c.key not in cls.TEMPORAL_COLUMNS]


class EvidenceBase(UUIDPrimaryKeyMixin, BitemporalMixin, Base):
    """Abstract base for evidence tables: ``id`` is the row-version id."""

    # Data classes a row holds, for the audit log (#19); tables override as needed.
    audit_data_classes: ClassVar[frozenset[str]] = frozenset({"pii"})

    __abstract__ = True
