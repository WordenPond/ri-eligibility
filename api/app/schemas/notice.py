"""A notice as the API shows it (#114): docs/architecture/snap-notice.md."""

import uuid
from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from app.models.notices import DeliveryMethod, NoticeDelivery
from app.notices import Language

# An approval or a denial of the application, or what a later decision on it changes.
NoticeKind = Literal[
    "approval",
    "denial",
    "reduction",
    "termination",
    "change",
    "pending",
    "renewal",
    "expiration",
    "missed_interview",
    "migrant_reminder",
]
# The notice that a SNAP certification period ends (#45): recorded against the decision that sets
# the period, but never that decision's own notice.
EXPIRATION = "expiration"
# The notice of missed interview (7 CFR 273.2(e)(3), 273.14(b)(3)(iii); #45).
MISSED_INTERVIEW = "missed_interview"
# The mid-certification reminder letter of a migrant or seasonal farmworker household (RICR
# 1.7(C)(3), 1.13.1(A)(1)(e); #45).
MIGRANT_REMINDER = "migrant_reminder"
# Notices that are not a decision's own, though recorded against one.
NOT_A_DECISIONS = (EXPIRATION, MISSED_INTERVIEW, MIGRANT_REMINDER)


class SourceOut(BaseModel):
    """The law or regulation a statement rests on."""

    source: str
    url: str


class LineOut(BaseModel):
    """A line of a table, such as a month and its amount."""

    label: str
    value: str


class PassageOut(BaseModel):
    """One statement, with a list or a table under it if it has one."""

    text: str
    items: list[str] = []
    lines: list[LineOut] = []
    reason_code: str | None = None  # the reason it explains
    sources: list[SourceOut]


class SectionOut(BaseModel):
    id: str  # the same in every language
    heading: str
    passages: list[PassageOut]


class ContactOut(BaseModel):
    label: str
    name: str | None = None
    phone: str


class CopyOut(BaseModel):
    """An authorized representative who gets a copy of the notice (#42): the designation, by its
    lineage, and whom it names."""

    representative: uuid.UUID
    name: str
    organization: str | None = None


class NoticeOut(BaseModel):
    """``contacts`` is whom to call today. Everything else follows from the determination, and
    stays the same."""

    determination_id: uuid.UUID
    application_id: uuid.UUID
    kind: NoticeKind
    effective_on: date | None = None  # from when benefits change, if the notice is about that
    waits: bool = False  # nothing changes until the household was given this notice
    language: Language
    wording_version: int
    draft: bool  # nobody has reviewed the wording
    demo: bool  # made in DEMO MODE, with a figure that nobody had reviewed
    dated: date  # the day of the decision in Rhode Island
    addressee: str
    title: str
    disclaimers: list[str]  # always shown with the notice
    sections: list[SectionOut]
    contacts: list[ContactOut]
    # Who gets a copy (42 CFR 435.923(b)(3)); the same on every copy.
    copies: list[CopyOut] = Field(default_factory=list)


class RecordDeliveryIn(BaseModel):
    """Record that a household was given a notice (#130). ``given_on`` defaults to today in
    Rhode Island."""

    model_config = ConfigDict(extra="forbid")

    language: Language
    method: DeliveryMethod
    given_on: date | None = None
    # The copy for this authorized representative (#42), by the designation's lineage.
    representative: uuid.UUID | None = None


class DeliveryOut(BaseModel):
    """One record of a notice being given. Append-only, and the same each time it is read."""

    id: uuid.UUID
    determination_id: uuid.UUID
    language: Language
    wording_version: int  # which words went out, so what was given stays reproducible
    kind: NoticeKind
    method: DeliveryMethod
    given_on: date
    effective_on: date | None = None  # from when the notice says that benefits change
    recorded_at: datetime
    recorded_by: str  # the actor who recorded it, never a name
    representative: uuid.UUID | None = None  # given as the copy for this representative

    @classmethod
    def of(cls, row: NoticeDelivery) -> Self:
        return cls(
            id=row.id,
            determination_id=row.determination_id,
            language=Language(row.language),
            wording_version=row.wording_version,
            kind=row.kind,
            method=row.method,
            given_on=row.given_on,
            effective_on=row.effective_on,
            recorded_at=row.created_at,
            recorded_by=row.created_by,
            representative=row.representative_lineage_id,
        )
