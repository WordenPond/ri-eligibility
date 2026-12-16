"""A Medicare Savings Program application as reported (#231): the income as an amount and how
often it comes, turned into a month's income by the SSI method, then decided by
``msp.coverage_month``.

The SSI method counts income in the month it is received (20 CFR 416.1111(a), 416.1123(a)).
Evidence keeps an amount and how often it comes, not the pay dates, so a month is taken to have
the fewest payments it can (``abd.income.paydays``): four weekly, two biweekly. That favors the
applicant, and the State should confirm it (#233). Payments that come less often than monthly
are spread over the months between them. Cents are rounded down.

Income that can't be turned into a month's income this way is refused, not guessed at: pay by
the day, a one-time payment, a lump sum, rent received (its expenses aren't on record) and foster
care payments (#231, #233).
"""

from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.models.financial import Frequency, IncomeType
from app.params import Citation, ParameterValue
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, SsiIncomeItem, SsiPersonFacts
from app.rules.programs.abd.resources import SsiResource
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeKind
from app.rules.programs.msp.coverage import RICR, MspFacts, MspMonthFacts, msp_coverage_month
from app.rules.programs.snap.reported import ReportedIncome

CENT = Decimal("0.01")
KINDS = {
    IncomeType.WAGES: IncomeKind.WAGES,
    IncomeType.TIPS: IncomeKind.TIPS,
    IncomeType.SELF_EMPLOYMENT: IncomeKind.SELF_EMPLOYMENT_NET,
    IncomeType.SOCIAL_SECURITY: IncomeKind.SOCIAL_SECURITY,
    IncomeType.SSI: IncomeKind.SSI,
    IncomeType.UNEMPLOYMENT: IncomeKind.UNEMPLOYMENT,
    IncomeType.WORKERS_COMPENSATION: IncomeKind.WORKERS_COMPENSATION,
    IncomeType.PENSION: IncomeKind.PENSION_TAXABLE,
    IncomeType.RETIREMENT_DISTRIBUTION: IncomeKind.RETIREMENT_DISTRIBUTION_TAXABLE,
    IncomeType.VETERANS_BENEFITS: IncomeKind.VETERANS_BENEFITS,
    IncomeType.CHILD_SUPPORT_RECEIVED: IncomeKind.CHILD_SUPPORT_RECEIVED,
    # The SSI method counts alimony the same whenever the divorce was (416.1121(b)).
    IncomeType.ALIMONY_RECEIVED: IncomeKind.ALIMONY_POST_2018,
    IncomeType.INTEREST: IncomeKind.INTEREST,
    IncomeType.DIVIDENDS: IncomeKind.DIVIDENDS,
    IncomeType.CAPITAL_GAINS: IncomeKind.CAPITAL_GAINS,
    IncomeType.TANF: IncomeKind.TANF,
    IncomeType.IN_KIND: IncomeKind.IN_KIND,
    # Whether it is based on need decides how it counts, so the decision asks.
    IncomeType.OTHER: IncomeKind.OTHER_UNTAXED,
}
NOT_TAKEN = {
    IncomeType.RENTAL: "rent received, whose expenses aren't on record",
    IncomeType.LUMP_SUM: "a lump sum, which counts in the month it is received",
    IncomeType.FOSTER_CARE: "a foster care payment",
}
SPREAD = (Frequency.QUARTERLY, Frequency.SEMIANNUALLY, Frequency.ANNUALLY)
CONCLUSIONS = ("msp_group", "eligible_groups", "undecided_groups")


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

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.applicant not in self.applying:
            raise ValueError("the applicant must be applying")
        if self.spouse_at_home is not None and (
            len(self.applying) > 1 or self.spouse_at_home in self.applying
        ):
            raise ValueError("a spouse whose income is deemed isn't applying")
        everyone = {*self.applying, *([self.spouse_at_home] if self.spouse_at_home else [])}
        if {p.person for p in self.people} != everyone or len(self.people) != len(everyone):
            raise ValueError("people are exactly those applying and the spouse at home")
        for item in self.income:
            if item.person not in everyone:
                raise ValueError("income of someone neither applying nor the spouse at home")
            if item.type in NOT_TAKEN:
                raise ValueError(f"not taken yet: {NOT_TAKEN[item.type]}")
            if item.frequency in (Frequency.DAILY, Frequency.ONE_TIME):
                raise ValueError("pay by the day or once can't be made a month's income yet")
            if (item.frequency is Frequency.HOURLY) != (item.hours_per_week is not None):
                raise ValueError("hourly pay, and only that, has hours a week")
        return self


def monthly(item: ReportedIncome, paydays: ParameterValue) -> Decimal:
    """A month's income from one reported stream (``abd.income.paydays``), cents rounded down."""
    amount = item.amount - (item.business_expenses or Decimal(0))
    if item.frequency is Frequency.HOURLY:
        assert item.hours_per_week is not None  # noqa: S101 (validated)
        month = amount * item.hours_per_week * paydays.number("weekly")
    elif item.frequency in SPREAD:
        month = amount / paydays.number(item.frequency.value)
    else:
        month = amount * paydays.number(item.frequency.value)
    return max(month, Decimal(0)).quantize(CENT, rounding=ROUND_FLOOR)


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
    """
    paydays = ctx.parameter("abd.income.paydays")
    used: list[InputUse] = []
    items = []
    for n, item in enumerate(facts.income, 1):
        reported = ctx.input(
            f"income_{n}_{item.type.value}",
            item.amount,
            item.source,
            verification=item.verification,
            fact_id=item.fact_id,
        )
        month = ctx.derive(f"income_{n}_monthly", lambda _, i=item: monthly(i, paydays), reported)
        used.append(month)
        items.append(
            SsiIncomeItem(
                person=item.person,
                kind=KINDS[item.type],
                monthly_amount=month.value,
                source=item.source,
                verification=item.verification,
            )
        )
    by_person = {p.person: p for p in facts.people}
    who = by_person[facts.applicant]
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
        receives_ssi=any(
            i.person == facts.applicant and i.type is IncomeType.SSI and i.amount
            for i in facts.income
        ),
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
    if not used:
        return ctx.all_of("Medicare Savings Program application", decided)
    return ctx.all_of(
        "Medicare Savings Program application",
        ctx.establish("A month's income", *used),
        decided,
    )
