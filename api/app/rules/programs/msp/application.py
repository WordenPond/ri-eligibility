"""A Medicare Savings Program application as reported (#231): each income made a month's income
by the SSI method (``app.rules.programs.abd.reported``), then decided by ``msp.coverage_month``.
"""

from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, SsiPersonFacts
from app.rules.programs.abd.period import period_end
from app.rules.programs.abd.reported import application_problem, month_income, receives_ssi
from app.rules.programs.abd.resources import SsiResource
from app.rules.programs.abd.verification import AssetData, IncomeData, check_assets, check_income
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.immigration import StatusFacts
from app.rules.programs.medicaid.death import DeathFacts, living
from app.rules.programs.medicaid.renewal import RenewalFacts, renewing, without_renewal
from app.rules.programs.medicaid.status import having_status
from app.rules.programs.msp.coverage import RICR, MspFacts, MspMonthFacts, msp_coverage_month
from app.rules.programs.snap.reported import ReportedIncome

CONCLUSIONS = ("msp_group", "eligible_groups", "undecided_groups")
LABEL = "Medicare Savings Program application"


class MspPerson(BaseModel):
    """Someone applying, or the spouse at home whose income is deemed. ``part_a`` and the
    answers after it matter only for whoever is decided."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    age: int | None = Field(default=None, ge=0, le=130)
    blind: bool = False
    disabled: bool = False
    part_a: bool | None = None
    part_b_immunosuppressive: bool = False
    may_buy_part_a_after_work: bool | None = None
    lis_application_date: date | None = None
    objected_to_msp_application: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class MspApplicationFacts(BaseModel):
    """``applicant``: who is decided, one of ``applying`` (both spouses may apply).
    ``spouse_at_home``: the applicant's spouse, living with them, who isn't applying."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    applying: list[Ref] = Field(min_length=1, max_length=2)
    spouse_at_home: Ref | None = None
    people: list[MspPerson] = Field(min_length=1, max_length=2)
    income: list[ReportedIncome] = Field(default_factory=list)
    resources: list[SsiResource] = Field(default_factory=list)
    # False for an Extra Help lead that reports no income or resources (#215): they are still to
    # be asked, never taken as none.
    income_and_resources_reported: bool = True
    # What an asset verification system found (#43): see abd.resource_compatibility.
    asset_data: AssetData | None = None
    # What wage data and SSA found (#43): see abd.income_compatibility.
    income_data: IncomeData | None = None
    # The renewal of each person whose month renews a period (#45): see medicaid.renewal_response.
    renewal: dict[Ref, RenewalFacts] | None = None
    # Each applying person's citizenship or immigration status (#43): see medicaid.status. None:
    # decided before it was read, and it decides nothing.
    immigration: dict[Ref, StatusFacts] | None = None
    # A person's death on record (#52): see medicaid.alive. None, or nobody in it: decides nothing.
    death: dict[Ref, DeathFacts] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if problem := application_problem(
            self.applicant,
            self.applying,
            self.spouse_at_home,
            [p.person for p in self.people],
            self.income,
        ):
            raise ValueError(problem)
        return self


@rule(
    id="msp.application",
    version=1,
    program=Program.MSP,
    citation=Citation(
        source="20 CFR 416.1111(a), 416.1123(a); Social Security Act 1905(p); 210-RICR-40-05-1 "
        "section 1.7.2",
        url=RICR,
    ),
    effective=date(2026, 6, 19),  # as msp.coverage_month
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={},
)
def msp_application(ctx: RuleContext, facts: MspApplicationFacts) -> Criterion:
    """Medicare Savings Program application

    Turns each income the application reports into a month's income by the SSI method, then
    decides which Medicare Savings Program covers the month. Income counts in the month it is
    received. Without the pay dates, a month is taken to have the fewest payments it can: four
    weekly payments, two biweekly or semimonthly ones. A payment that comes every quarter, half
    year or year is spread over the months between. Business expenses are taken off
    self-employment income.

    When an asset verification system was asked about everyone whose resources count, and the
    decision waits for the deposit accounts reported, the two are compared
    (``abd.resource_compatibility``).

    An application SSA sent as an Extra Help lead without income or resources, because the
    person stopped at question 3 or didn't give SSA what it asked for, isn't decided until they
    are reported.

    A month that renews a period, which what is on record leaves undecided, asks for a renewal
    form (``medicaid.renewal_response``).

    The person also has to be a citizen, a national or a non-citizen with an eligible status
    (``magi.immigration_status``). They are covered while they have time to prove it, and a
    citizen on Medicare, SSI or disability benefits never has to.

    Nobody is eligible for a month after a confirmed death (``medicaid.alive``).
    """
    renewal = (facts.renewal or {}).get(facts.applicant)
    death = (facts.death or {}).get(facts.applicant)
    decided = having_status(ctx, LABEL, _msp(ctx, facts), facts.immigration, facts.applicant)
    return living(ctx, LABEL, renewing(ctx, LABEL, decided, renewal), death)


def _msp(ctx: RuleContext, facts: MspApplicationFacts) -> Criterion:
    counted = [*facts.applying, *([facts.spouse_at_home] if facts.spouse_at_home else [])]
    if facts.income_data is not None:
        return check_income(
            ctx,
            without_renewal(ctx, msp_application),
            facts,
            counted,
            LABEL,
            "msp_group",
        )
    if facts.asset_data is not None:
        return check_assets(
            ctx,
            without_renewal(ctx, msp_application),
            facts,
            counted,
            LABEL,
            "msp_group",
        )
    by_person = {p.person: p for p in facts.people}
    who = by_person[facts.applicant]
    if not facts.income_and_resources_reported:
        # An Extra Help lead without its figures (#215): nothing is decided on none.
        figures = ctx.input("income_and_resources_reported", None, who.source)
        return ctx.all_of(
            LABEL,
            ctx.is_true(figures, label="The income and resources are reported"),
        )
    used, items = month_income(ctx, facts.income)
    coverage = MspFacts(
        applicant=facts.applicant,
        income=SsiIncomeFacts(
            people=facts.applying,
            income=items,
            person_facts=[
                SsiPersonFacts(person=p.person, age=p.age, blind=p.blind, disabled=p.disabled)
                for p in facts.people
                if p.person in facts.applying
            ],
            ineligible_spouse=facts.spouse_at_home,
        ),
        resources=facts.resources,
        part_a=who.part_a,
        part_b_immunosuppressive=who.part_b_immunosuppressive,
        may_buy_part_a_after_work=who.may_buy_part_a_after_work,
        spouse_not_applying_at_home=facts.spouse_at_home is not None,
        receives_ssi=receives_ssi(facts.income, facts.applicant),
        source=who.source,
    )
    decided = ctx.apply(
        msp_coverage_month,
        MspMonthFacts(
            coverage=coverage,
            lis_application_date=who.lis_application_date,
            objected_to_msp_application=who.objected_to_msp_application,
        ),
    )
    # What was concluded, at the top where a determination shows it.
    for name in CONCLUSIONS:
        if (found := decided.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    group = decided.find("msp_group")
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    # QI ends with the calendar year of the application (210-RICR-40-05-1 1.7.2(A)(3)(b)).
    qi = group is not None and group.value == "qi"
    lead = who.lis_application_date
    counts = lead is not None and not who.objected_to_msp_application and lead < ctx.on
    period_end(
        ctx,
        "msp.renewal_months",
        filed=lead if counts else None,
        until=date(month.year + 1, 1, 1) if qi else None,
    )
    if not used:
        return ctx.all_of(LABEL, decided)
    return ctx.all_of(
        LABEL,
        ctx.establish("A month's income", *used),
        decided,
    )
