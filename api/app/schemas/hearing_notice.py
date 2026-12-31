"""The notices about a fair hearing, as the API shows them (#47): docs/architecture/appeals.md."""

import uuid
from datetime import date, datetime
from typing import Self

from pydantic import BaseModel, ConfigDict

from app.models.hearings import HearingNotice, HearingNoticeKind
from app.models.notices import DeliveryMethod
from app.notices import Language
from app.schemas.notice import ContactOut, CopyOut, SectionOut


class HearingNoticeOut(BaseModel):
    """Like ``NoticeOut``, about a hearing. ``contacts``, and how to reach the hearing office, are
    as they are today; everything else follows from what is on record, and stays the same."""

    hearing_id: uuid.UUID
    application_id: uuid.UUID
    kind: HearingNoticeKind
    language: Language
    wording_version: int
    draft: bool
    demo: bool
    dated: date  # the day the hearing was set, or the day it was decided
    addressee: str
    title: str
    disclaimers: list[str]
    sections: list[SectionOut]
    contacts: list[ContactOut]
    copies: list[CopyOut]


class HearingNoticeGivenIn(BaseModel):
    """``given_on``: the day it was handed over or mailed; today in Rhode Island by default."""

    model_config = ConfigDict(extra="forbid")

    kind: HearingNoticeKind
    language: Language
    method: DeliveryMethod
    given_on: date | None = None
    representative: uuid.UUID | None = None


class HearingNoticeGivenOut(BaseModel):
    """One record of a notice being given. Append-only, and the same each time it is read."""

    id: uuid.UUID
    kind: HearingNoticeKind
    language: Language
    wording_version: int
    method: DeliveryMethod
    given_on: date
    recorded_at: datetime
    recorded_by: str
    representative: uuid.UUID | None

    @classmethod
    def of(cls, row: HearingNotice) -> Self:
        return cls(
            id=row.id,
            kind=row.kind,
            language=Language(row.language),
            wording_version=row.wording_version,
            method=row.method,
            given_on=row.given_on,
            recorded_at=row.created_at,
            recorded_by=row.created_by,
            representative=row.representative_lineage_id,
        )


__all__ = ["HearingNoticeGivenIn", "HearingNoticeGivenOut", "HearingNoticeOut"]
