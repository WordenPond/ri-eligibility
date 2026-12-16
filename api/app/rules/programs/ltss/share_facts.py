"""What an application for long-term services and supports says that the patient share needs
(#231), and how it becomes the input of ``ltss.patient_share`` for a month of service.

Income is the month's income by the SSI method (``abd.reported``), gross, counted as
``GrossIncomeKind.INCOME``: the exclusions of 210-RICR-50-00-8 section 8.5(B)(5), (8) and (9)
(a veteran's reduced pension, SSI kept for a short stay, a State supplement) need facts an
application doesn't hold yet, so none is taken. A month of care cut short is the month of
admission, counted from the day of admission. The months of a stay are counted from the month
of admission, the first being 1.
"""

import calendar
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.rules.programs.abd.income import SsiIncomeItem
from app.rules.programs.ltss.patient_share import (
    CommunitySpouse,
    Exemption,
    GrossIncome,
    GrossIncomeKind,
    HcbsHousehold,
    HomeMaintenance,
    PatientShareFacts,
    SpecialNeeds,
    Timing,
)
from app.rules.programs.ltss.transfers import INSTITUTIONS, CareSetting
from app.rules.programs.magi.retroactive import months_before

ZERO = Decimal(0)
UNDER = 19  # 210-RICR-50-00-8 section 8.3(A)
Money = Decimal


class HomeKept(BaseModel):
    """A single person's home while they are in an institution (8.8(A)): its monthly costs, a
    physician's certificate of a likely return within six months, and whether a spouse or a
    dependent lived there at admission."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    monthly_costs: Money = Field(ge=0, max_digits=12, decimal_places=2)
    return_certified: bool
    someone_at_home: bool


class ShareFacts(BaseModel):
    """The answers the patient share needs. ``hcbs_household`` and ``double_room``: where
    someone at home lives. ``ssi_1619b``: working with SSI 1619(b) status. ``dependent_family``:
    a child, parent or sibling under 19 at home claimed as a tax dependent, whom an application
    can't record yet, so the share stays open. ``spouse_shelter_costs`` and
    ``spouse_pays_utilities``: of the community spouse's home; ``ordered_allowance``: an
    allowance for them a court or a hearing ordered. ``health_coverage_costs``: premiums,
    deductibles and co-payments a month. ``admitted_on``: admission to the institution;
    ``determined_on``: the day eligibility is determined (care at home)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    hcbs_household: HcbsHousehold = HcbsHousehold.OWN
    double_room: bool = False
    ssi_1619b: bool
    dependent_family: bool
    spouse_shelter_costs: Money = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    spouse_pays_utilities: bool = False
    ordered_allowance: Money | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    health_coverage_costs: Money = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    special: SpecialNeeds | None = None
    home: HomeKept | None = None
    admitted_on: date | None = None
    determined_on: date | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def open_because(share: ShareFacts, setting: CareSetting) -> str | None:
    """Why the share can't be worked out from these answers, if it can't."""
    if share.dependent_family:
        return "dependent family members, whom an application can't record yet"
    if setting in INSTITUTIONS and share.admitted_on is None:
        return "the day of admission"
    return None


def share_input(
    share: ShareFacts,
    *,
    setting: CareSetting,
    month: date,
    application_date: date,
    age: int | None,
    income: list[SsiIncomeItem],
    spouse_income: list[SsiIncomeItem] | None,
    medical_expenses: Money,
    carried: Money,
) -> PatientShareFacts:
    """The input of ``ltss.patient_share`` for the month of service ``month``. ``spouse_income``
    is ``None`` without a community spouse."""
    exemption = (
        Exemption.UNDER_19
        if age is not None and age < UNDER
        else (Exemption.SSI_1619B if share.ssi_1619b else None)
    )
    days = calendar.monthrange(month.year, month.month)[1]
    admitted = share.admitted_on
    cut_short = admitted is not None and admitted.replace(day=1) == month and admitted.day > 1
    home = share.home
    return PatientShareFacts(
        setting=setting,
        hcbs_household=share.hcbs_household,
        double_room=share.double_room,
        exemption=exemption,
        income=[
            GrossIncome(kind=GrossIncomeKind.INCOME, monthly_amount=i.monthly_amount)
            for i in income
        ],
        community_spouse=None
        if spouse_income is None
        else CommunitySpouse(
            gross_income=sum((i.monthly_amount for i in spouse_income), ZERO),
            shelter_costs=share.spouse_shelter_costs,
            pays_utilities=share.spouse_pays_utilities,
            ordered_allowance=share.ordered_allowance,
            source=share.source,
        ),
        health_coverage_costs=share.health_coverage_costs,
        medical_expenses=medical_expenses,
        medical_carried_over=carried,
        home=None
        if home is None or admitted is None
        else HomeMaintenance(
            monthly_costs=home.monthly_costs,
            return_certified=home.return_certified,
            someone_at_home=home.someone_at_home,
            month_of_stay=max(months_before(admitted, month) + 1, 1),
            source=share.source,
        ),
        special=share.special,
        timing=Timing(
            application_month=application_date,
            determined_on=share.determined_on,
            admitted_on=admitted,
            days_of_care=days - admitted.day + 1 if cut_short and admitted else None,
            source=share.source,
        ),
        source=share.source,
    )
