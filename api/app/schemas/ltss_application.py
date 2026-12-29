"""The application contract for Medicaid long-term services and supports (#231):
docs/architecture/ltss-application.md. The same as the other SSI-method applications, with the
setting of care, the State's assessment of the level of care, Medicare, medical expenses,
transfers of assets and the months before the application asked for. Only the applicant is
decided on it. A spouse on it who isn't ``applying`` is the community spouse; one who is seeks
long-term care too, on an application of their own.
"""

import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StringConstraints, model_validator

from app.models.financial import SHELTER_EXPENSE_TYPES, ExpenseType
from app.models.status import FacilityType
from app.rules.programs.ltss.eligibility import LevelOfCare
from app.rules.programs.ltss.transfers import CareSetting, TransferExemption
from app.schemas.msp_application import ApplyingPersonIn, SsiApplicationIn, _refused
from app.schemas.snap_application import (
    MAX_ITEMS,
    Amount,
    IsoDate,
    Name,
    PersonRefOut,
    Ref,
    _Model,
    _Problem,
)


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


SHELTER_ONLY = frozenset(
    {
        ExpenseType.RENT,
        ExpenseType.MORTGAGE,
        ExpenseType.PROPERTY_TAX,
        ExpenseType.HOMEOWNERS_INSURANCE,
        ExpenseType.CONDO_FEES,
    }
)
UTILITIES = SHELTER_EXPENSE_TYPES - SHELTER_ONLY
INSTITUTION_FACILITY = {
    CareSetting.NURSING_FACILITY: FacilityType.NURSING_FACILITY,
    CareSetting.ICF_IDD: FacilityType.ICF_IID,
    CareSetting.LONG_TERM_HOSPITAL: FacilityType.HOSPITAL,
}


class FacilityIn(_Model):
    """The institution the applicant is in, and the day they were admitted. ``npi``: its
    National Provider Identifier, if known, which the T-MSIS Eligible file reports (#50)."""

    name: Name
    admitted_on: IsoDate
    npi: Annotated[str, StringConstraints(pattern=r"^[0-9]{10}$")] | None = None


class ShareExpenseIn(_Model):
    """A monthly cost: of the applicant's or the spouse's home, or the applicant's health
    insurance premiums, deductibles and co-payments."""

    person: Ref
    type: ExpenseType
    amount: Amount


class SpecialIn(_Model):
    """Special needs, monthly (210-RICR-50-00-8 section 8.6(A)(2)): therapeutic employment
    earnings and what is withheld from them; court-approved guardianship expenses and legal
    fees; a guardian ad litem's fee; a legal fee for income or resources obtained, and what was
    obtained; payments a court or taxing authority orders."""

    therapeutic_earnings: Amount | None = None
    therapeutic_deductions: Amount | None = None
    guardianship: Amount | None = None
    guardianship_legal: Amount | None = None
    guardian_ad_litem: Amount | None = None
    settlement_legal_fee: Amount | None = None
    settlement: Amount | None = None
    ordered: Amount | None = None


class HomeIn(_Model):
    """A single person's home while they are in an institution: a physician certifies a likely
    return within six months (``None``: nobody knows yet), and whether a spouse or dependent
    lived there at admission. Its costs are the applicant's home expenses."""

    return_certified: StrictBool | None
    someone_at_home: StrictBool


class ShareIn(_Model):
    """What the patient share needs. ``living``: where someone at home lives; ``double_room`` in
    assisted living. ``dependent_family``: a child, parent or sibling under 19 at home whom the
    applicant or spouse claim as a tax dependent. ``facility``: for care in an institution.
    ``None`` in ``ssi_1619b``, ``dependent_family`` or ``home.return_certified`` is what nobody
    knows yet: the rest is kept, and the share stays open until it is answered."""

    living: Literal["own", "anothers", "assisted_living"] | None = None
    double_room: StrictBool | None = None
    ssi_1619b: StrictBool | None
    dependent_family: StrictBool | None
    facility: FacilityIn | None = None
    expenses: list[ShareExpenseIn] = Field(max_length=MAX_ITEMS)
    spousal_allowance_ordered: Amount | None = None
    special: SpecialIn | None = None
    home: HomeIn | None = None

    @property
    def complete(self) -> bool:
        home = self.home is None or self.home.return_certified is not None
        return home and self.ssi_1619b is not None and self.dependent_family is not None


class LtssApplicationIn(SsiApplicationIn[ApplyingPersonIn]):
    """``medical_expenses``: allowable medical expenses a month not paid by anyone else, for a
    spend-down (0 if none), and ``transfers``: either is ``None`` when the person can't say yet, and
    stays open. ``retroactive_from``: the first day of the first month before the
    month of application the applicant asks to cover, if any. ``share``: what the patient share
    needs; without it, the share is left open."""

    setting: CareSetting
    level_of_care: LevelOfCareIn | None
    medicare: LtssMedicareIn
    medical_expenses: Amount | None
    transfers: list[TransferIn] | None = Field(max_length=MAX_ITEMS)
    retroactive_from: IsoDate | None = None
    share: ShareIn | None = None

    @property
    def spouse_applying(self) -> bool:
        """Whether the spouse seeks long-term care too, and so is no community spouse."""
        spouse = self.by_ref().get(self.spouse) if self.spouse is not None else None
        return spouse is not None and spouse.applying

    def _person(self, i: int, person: ApplyingPersonIn) -> Iterator[_Problem]:
        return iter(())

    def _answers(self) -> Iterator[_Problem]:
        level = self.level_of_care
        if level is not None:
            yield from level_problems(level)
        if level is not None and level.assessed_on and level.assessed_on > self.application_date:
            message = "Assessed after the application date"
            yield "date_after_application", ("level_of_care", "assessed_on"), message
        people = self.by_ref()
        for i, t in enumerate(self.transfers or []):
            if t.by not in people:
                yield "unknown_ref", ("transfers", i, "by"), "Not one of the people on it"
            if t.transferred_on > self.application_date:
                message = "Transferred after the application date"
                yield "date_after_application", ("transfers", i, "transferred_on"), message
            yield from returned_problems(i, t)
        yield from share_problems(
            self.share,
            self.setting,
            self.application_date,
            people=set(people),
            applicant=self.applicant,
            spouse_at_home=self.spouse is not None and not self.spouse_applying,
        )
        asked = self.retroactive_from
        if asked is not None and asked.day != 1:
            yield "first_day", ("retroactive_from",), "Must be the first day of a month"
        elif asked is not None and asked >= self.application_date.replace(day=1):
            message = "A month before the month of application"
            yield "answers_conflict", ("retroactive_from",), message


def level_problems(level: LevelOfCareIn) -> Iterator[_Problem]:
    if (level.level is LevelOfCare.ICF_IID) != (level.assessed_by == "bhddh"):
        message = "BHDDH assesses the ICF/IID level, and EOHHS the others"
        yield "answers_conflict", ("level_of_care", "assessed_by"), message


def returned_problems(i: int, t: TransferIn) -> Iterator[_Problem]:
    given = max(Decimal(t.equity_value) - Decimal(t.received or 0), Decimal(0))
    if Decimal(t.returned or 0) > given:
        message = "More given back than was given for less than its value"
        yield "answers_conflict", ("transfers", i, "returned"), message


def share_problems(
    share: ShareIn | None,
    setting: CareSetting,
    on: date,
    *,
    people: set[str],
    applicant: str,
    spouse_at_home: bool,
) -> Iterator[_Problem]:
    """What the patient share's answers get wrong for the setting and for who is at home."""
    if share is None:
        return
    home_care = setting is CareSetting.HOME_AND_COMMUNITY
    if (share.living is None) == home_care:
        message = "Where someone receiving care at home lives, and only them"
        yield "answers_conflict", ("share", "living"), message
    if share.double_room is not None and share.living != "assisted_living":
        message = "Only assisted living has a double room"
        yield "answers_conflict", ("share", "double_room"), message
    if share.facility is not None and home_care:
        yield "answers_conflict", ("share", "facility"), "Only care in an institution"
    if share.facility is not None and share.facility.admitted_on > on:
        message = "Admitted after the application date"
        yield "date_after_application", ("share", "facility", "admitted_on"), message
    if share.home is not None and (home_care or spouse_at_home):
        message = "Only for a single person in an institution, or a couple who both are"
        yield "answers_conflict", ("share", "home"), message
    if share.spousal_allowance_ordered is not None and not spouse_at_home:
        message = "Only with a spouse on the application who doesn't seek long-term care"
        yield "answers_conflict", ("share", "spousal_allowance_ordered"), message
    for i, e in enumerate(share.expenses):
        at: tuple[int | str, ...] = ("share", "expenses", i)
        if e.person not in people:
            yield "unknown_ref", (*at, "person"), "Not one of the people on it"
        elif e.person != applicant and not spouse_at_home:
            message = "Their own costs go on their own application"
            yield "answers_conflict", (*at, "person"), message
        health = e.type is ExpenseType.HEALTH_INSURANCE_PREMIUM
        if not (e.type in SHELTER_EXPENSE_TYPES or (health and e.person == applicant)):
            message = "A cost of a home, or the applicant's health insurance"
            yield "answers_conflict", (*at, "type"), message


# -- Answers after filing (#42): docs/architecture/ltss-application.md#answers-after-filing -----


class ExemptionIn(_Model):
    """Why an asset given away, already on record, causes no penalty, once a reason is found
    (210-RICR-50-00-6 section 6.6(B)(1)); ``None`` when it turns out there is none."""

    transfer: uuid.UUID
    exemption: TransferExemption | None


class TransferOut(_Model):
    """An asset given away on record. ``id`` is what an ``ExemptionIn`` names.
    ``exemption_verified``: whether a document shows that the exemption holds."""

    id: uuid.UUID
    by: uuid.UUID
    transferred_on: date
    equity_value: str
    exemption: TransferExemption | None
    exemption_verified: bool


class LtssAnswersIn(_Model):
    """What a worker adds to an application on file: only what is given is recorded. ``transfers``
    adds to those on record, and an empty list says there are none; ``exemptions`` are of those on
    record. ``proof``: what the person
    said, or a document seen, such as the State's assessment, which verifies the level of care."""

    setting: CareSetting | None = None
    level_of_care: LevelOfCareIn | None = None
    part_a: Literal["premium_free", "bought", "none"] | None = None
    part_b: StrictBool | None = None
    medical_expenses: Amount | None = None
    transfers: list[TransferIn] | None = Field(default=None, max_length=MAX_ITEMS)
    exemptions: list[ExemptionIn] | None = Field(default=None, max_length=MAX_ITEMS)
    share: ShareIn | None = None
    proof: Literal["self_attested", "document"]

    @model_validator(mode="after")
    def _something(self) -> Self:
        problems: list[_Problem] = []
        if not self.model_fields_set - {"proof"} or all(
            getattr(self, name) is None for name in type(self).model_fields if name != "proof"
        ):
            problems.append(("nothing_answered", (), "Answer at least one question"))
        if self.level_of_care is not None:
            problems += level_problems(self.level_of_care)
        for i, t in enumerate(self.transfers or []):
            problems += returned_problems(i, t)
        _refused(type(self).__name__, problems)
        return self


class LtssAnswersOut(_Model):
    """What a decision reads and what is still open: ``null`` is unanswered. ``transfers`` are
    the assets given away on record; ``share_answered`` is whether the patient share's questions
    were answered. ``spouse``: how the spouse on it counts, if there is one."""

    application_id: uuid.UUID
    applicant: uuid.UUID
    spouse: Literal["at_home", "applying"] | None
    people: list[PersonRefOut]
    setting: CareSetting
    level_of_care: LevelOfCare | None
    level_verified: bool
    part_a: Literal["premium_free", "bought", "none"] | None
    part_b: bool | None
    medical_expenses: str | None
    transfers: list[TransferOut] | None
    share_answered: bool
