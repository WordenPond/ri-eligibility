"""The application contract for Medicaid long-term services and supports (#231):
docs/architecture/ltss-application.md. The same as the other SSI-method applications, with the
setting of care, the State's assessment of the level of care, Medicare, medical expenses,
transfers of assets and the months before the application asked for. Only the applicant
applies; a spouse on it is the community spouse.
"""

from collections.abc import Iterator
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from app.models.financial import SHELTER_EXPENSE_TYPES, ExpenseType
from app.models.status import FacilityType
from app.rules.programs.ltss.eligibility import LevelOfCare
from app.rules.programs.ltss.transfers import CareSetting, TransferExemption
from app.schemas.msp_application import ApplyingPersonIn, SsiApplicationIn
from app.schemas.snap_application import (
    MAX_ITEMS,
    Amount,
    IsoDate,
    Name,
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
    return within six months, and whether a spouse or dependent lived there at admission. Its
    costs are the applicant's home expenses."""

    return_certified: StrictBool
    someone_at_home: StrictBool


class ShareIn(_Model):
    """What the patient share needs. ``living``: where someone at home lives; ``double_room`` in
    assisted living. ``dependent_family``: a child, parent or sibling under 19 at home whom the
    applicant or spouse claim as a tax dependent. ``facility``: for care in an institution."""

    living: Literal["own", "anothers", "assisted_living"] | None = None
    double_room: StrictBool | None = None
    ssi_1619b: StrictBool
    dependent_family: StrictBool
    facility: FacilityIn | None = None
    expenses: list[ShareExpenseIn] = Field(max_length=MAX_ITEMS)
    spousal_allowance_ordered: Amount | None = None
    special: SpecialIn | None = None
    home: HomeIn | None = None


class LtssApplicationIn(SsiApplicationIn[ApplyingPersonIn]):
    """``medical_expenses``: allowable medical expenses a month not paid by anyone else, for a
    spend-down (0 if none). ``retroactive_from``: the first day of the first month before the
    month of application the applicant asks to cover, if any. ``share``: what the patient share
    needs; without it, the share is left open."""

    setting: CareSetting
    level_of_care: LevelOfCareIn | None
    medicare: LtssMedicareIn
    medical_expenses: Amount
    transfers: list[TransferIn] = Field(max_length=MAX_ITEMS)
    retroactive_from: IsoDate | None = None
    share: ShareIn | None = None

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
        yield from self._share()
        asked = self.retroactive_from
        if asked is not None and asked.day != 1:
            yield "first_day", ("retroactive_from",), "Must be the first day of a month"
        elif asked is not None and asked >= self.application_date.replace(day=1):
            message = "A month before the month of application"
            yield "answers_conflict", ("retroactive_from",), message

    def _share(self) -> Iterator[_Problem]:
        share = self.share
        if share is None:
            return
        home_care = self.setting is CareSetting.HOME_AND_COMMUNITY
        if (share.living is None) == home_care:
            message = "Where someone receiving care at home lives, and only them"
            yield "answers_conflict", ("share", "living"), message
        if share.double_room is not None and share.living != "assisted_living":
            message = "Only assisted living has a double room"
            yield "answers_conflict", ("share", "double_room"), message
        if share.facility is not None and home_care:
            yield "answers_conflict", ("share", "facility"), "Only care in an institution"
        if share.facility is not None and share.facility.admitted_on > self.application_date:
            message = "Admitted after the application date"
            yield "date_after_application", ("share", "facility", "admitted_on"), message
        if share.home is not None and (home_care or self.spouse is not None):
            message = "Only for a single person in an institution"
            yield "answers_conflict", ("share", "home"), message
        if share.spousal_allowance_ordered is not None and self.spouse is None:
            message = "Only with a spouse on the application"
            yield "answers_conflict", ("share", "spousal_allowance_ordered"), message
        people = self.by_ref()
        for i, e in enumerate(share.expenses):
            at: tuple[int | str, ...] = ("share", "expenses", i)
            if e.person not in people:
                yield "unknown_ref", (*at, "person"), "Not one of the people on it"
            health = e.type is ExpenseType.HEALTH_INSURANCE_PREMIUM
            if not (e.type in SHELTER_EXPENSE_TYPES or (health and e.person == self.applicant)):
                message = "A cost of a home, or the applicant's health insurance"
                yield "answers_conflict", (*at, "type"), message
