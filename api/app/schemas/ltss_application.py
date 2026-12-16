"""The application contract for Medicaid long-term services and supports (#231):
docs/architecture/ltss-application.md. The same as the other SSI-method applications, with the
setting of care, the State's assessment of the level of care, Medicare, medical expenses,
transfers of assets and the months before the application asked for. Only the applicant
applies; a spouse on it is the community spouse.
"""

from collections.abc import Iterator
from decimal import Decimal
from typing import Literal

from pydantic import Field, StrictBool

from app.rules.programs.ltss.eligibility import LevelOfCare
from app.rules.programs.ltss.transfers import CareSetting, TransferExemption
from app.schemas.msp_application import ApplyingPersonIn, SsiApplicationIn
from app.schemas.snap_application import MAX_ITEMS, Amount, IsoDate, Ref, _Model, _Problem


class LevelOfCareIn(_Model):
    """What the State's assessment found: BHDDH assesses the ICF/IID level, EOHHS the others."""

    level: LevelOfCare
    assessed_by: Literal["eohhs", "bhddh"]
    assessed_on: IsoDate | None = None


class LtssMedicareIn(_Model):
    """The applicant's Medicare: Part A premium-free, bought or none, and Part B."""

    part_a: Literal["premium_free", "bought", "none"] | None = None
    part_b: StrictBool | None = None


class TransferIn(_Model):
    """An asset ``by`` (the applicant or the spouse) gave away or sold."""

    by: Ref
    transferred_on: IsoDate
    equity_value: Amount
    received: Amount | None = None
    returned: Amount | None = None
    exemption: TransferExemption | None = None


class LtssApplicationIn(SsiApplicationIn[ApplyingPersonIn]):
    """``medical_expenses``: allowable medical expenses a month not paid by anyone else, for a
    spend-down (0 if none). ``retroactive_from``: the first day of the first month before the
    month of application the applicant asks to cover, if any."""

    setting: CareSetting
    level_of_care: LevelOfCareIn | None
    medicare: LtssMedicareIn
    medical_expenses: Amount
    transfers: list[TransferIn] = Field(max_length=MAX_ITEMS)
    retroactive_from: IsoDate | None = None

    def _person(self, i: int, person: ApplyingPersonIn) -> Iterator[_Problem]:
        if person.applying != (person.ref == self.applicant):
            message = "Only the applicant applies; a spouse on it is the community spouse"
            yield "answers_conflict", ("people", i, "applying"), message

    def _answers(self) -> Iterator[_Problem]:
        level = self.level_of_care
        if level is not None and (level.level is LevelOfCare.ICF_IID) != (
            level.assessed_by == "bhddh"
        ):
            message = "BHDDH assesses the ICF/IID level, and EOHHS the others"
            yield "answers_conflict", ("level_of_care", "assessed_by"), message
        if level is not None and level.assessed_on and level.assessed_on > self.application_date:
            message = "Assessed after the application date"
            yield "date_after_application", ("level_of_care", "assessed_on"), message
        people = self.by_ref()
        for i, t in enumerate(self.transfers):
            if t.by not in people:
                yield "unknown_ref", ("transfers", i, "by"), "Not one of the people on it"
            if t.transferred_on > self.application_date:
                message = "Transferred after the application date"
                yield "date_after_application", ("transfers", i, "transferred_on"), message
            given = max(Decimal(t.equity_value) - Decimal(t.received or 0), Decimal(0))
            if Decimal(t.returned or 0) > given:
                message = "More given back than was given for less than its value"
                yield "answers_conflict", ("transfers", i, "returned"), message
        asked = self.retroactive_from
        if asked is not None and asked.day != 1:
            yield "first_day", ("retroactive_from",), "Must be the first day of a month"
        elif asked is not None and asked >= self.application_date.replace(day=1):
            message = "A month before the month of application"
            yield "answers_conflict", ("retroactive_from",), message
