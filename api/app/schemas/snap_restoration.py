"""Checking a SNAP application for benefits lost in a past month (#171):
docs/architecture/snap-restoration.md.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.notices import Language
from app.schemas.notice import ContactOut, SectionOut
from app.services.snap_restoration import NOT_RESTORABLE, Reason, RestorationResult


class CheckRestorationIn(BaseModel):
    """What month to check, and the day the household asked for this, if not today (7 CFR
    273.17(a)(1)): the lookback is counted from the earlier of that and the agency's own
    discovery of the loss, which a worker checking this is never later than."""

    model_config = ConfigDict(extra="forbid")

    benefit_month: date = Field(lt=date(9999, 1, 1))
    requested_on: date | None = Field(default=None, lt=date(9999, 1, 1))

    @field_validator("benefit_month")
    @classmethod
    def _first_day(cls, month: date) -> date:
        if month.day != 1:
            raise ValueError("must be the first day of a month")
        return month


class RestorationOut(BaseModel):
    """What checking one past month found. ``actual_amount`` is what the household got for
    ``benefit_month`` as decided then; ``correct_amount`` is what ``snap.eligibility`` gives for
    it with every fact now on record. ``restored_amount`` is their difference, owed as a lump sum
    added to the next issuance (7 CFR 273.17(f); 218-RICR-20-00-1 section 1.19(H)), and is 0
    unless ``restorable``. ``demo`` is true when a figure nobody has reviewed yet was used (only
    possible in DEMO MODE): then nothing is restored for real, whatever ``restorable`` says."""

    restoration_id: uuid.UUID
    application_id: uuid.UUID
    benefit_month: date
    original_determination_id: uuid.UUID | None
    correct_determination_id: uuid.UUID
    demo: bool
    actual_amount: Decimal
    correct_amount: Decimal
    restorable: bool
    restored_amount: Decimal
    reason: Reason
    counted_from: date
    lookback_months: int
    created_at: datetime

    @classmethod
    def of(cls, result: RestorationResult) -> Self:
        row = result.record
        return cls(
            restoration_id=row.id,
            application_id=row.application_id,
            benefit_month=row.benefit_month,
            original_determination_id=row.original_determination_id,
            correct_determination_id=row.correct_determination_id,
            demo=row.demo,
            actual_amount=row.actual_amount,
            correct_amount=row.correct_amount,
            restorable=row.restorable,
            restored_amount=row.restored_amount,
            reason=row.reason,
            counted_from=row.counted_from,
            lookback_months=row.lookback_months,
            created_at=row.created_at,
        )


class RestorationNoticeOut(BaseModel):
    """The notice of a restoration check, in English or Spanish, the same every time it is
    asked for: docs/architecture/snap-restoration.md."""

    restoration_id: uuid.UUID
    application_id: uuid.UUID
    language: Language
    wording_version: int
    draft: bool  # nobody has reviewed the wording
    demo: bool  # the check used a figure nobody has reviewed yet (#136): never real
    dated: date  # the day the check was made, in Rhode Island
    addressee: str
    title: str
    disclaimers: list[str]
    sections: list[SectionOut]
    contacts: list[ContactOut]


__all__ = ["NOT_RESTORABLE", "CheckRestorationIn", "RestorationNoticeOut", "RestorationOut"]
