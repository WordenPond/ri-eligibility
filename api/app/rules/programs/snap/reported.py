"""What a household reported, as the amounts the SNAP tests use (7 CFR 273.8, 273.9, 273.10;
218-RICR-20-00-1 sections 1.4.11, 1.5, 1.6.8).

Evidence says what was reported or proved: an amount and how often it comes, a bill and who
pays it, a thing owned and what it is worth. These rules turn each into a monthly income, a
deduction or a counted resource.

A detail they cannot do without and nobody has recorded is left missing, so the determination
asks for it. It is never replaced with an assumption.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.models.financial import ExpenseType, Frequency, IncomeType, ResourceType
from app.models.status import DisabilitySource
from app.params import Citation
from app.rules import (
    Criterion,
    InputUse,
    Outcome,
    Program,
    Recorded,
    RelevantDate,
    RuleContext,
    rule,
)
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeKind
from app.rules.programs.snap.financial import (
    ZERO,
    Money,
    SnapExpenses,
    dollars,
    shares_counted,
    shelter_costs,
)

IN_FORCE = date(2026, 10, 25)
RICR_URL = "https://rules.sos.ri.gov/regulations/part/218-20-00-1"
SOURCE = EvidenceSource.SELF_ATTESTED


def read(
    ctx: RuleContext, name: str, value: object, fact: Recorded, *, proof: bool = False
) -> InputUse:
    """Record an input that comes from ``fact``. ``proof``: the regulations want it verified
    before certification. Anything else is verified only when it is questionable, which is what
    contradicting another source makes it (RICR 1.6.2(A)(1))."""
    return ctx.input(
        name,
        value,
        fact.source,
        verification=fact.verification,
        verify=proof or fact.contradicted,
        fact_id=fact.fact_id,
    )


def monthly_factor(ctx: RuleContext, frequency: Frequency) -> Decimal | None:
    """How many payments make a month, or None when the frequency alone does not say."""
    factors = ctx.parameter("snap.income_conversion")
    assert isinstance(factors.value, dict)  # noqa: S101 (a keyed parameter file)
    key = Frequency.WEEKLY if frequency is Frequency.HOURLY else frequency
    return factors.number(key.value) if key.value in factors.value else None


# -- income -----------------------------------------------------------------------------------

# Reported kinds in the terms of ``snap.income_treatment``. Pensions and alimony count the same
# for SNAP whatever their tax treatment, so either kind of each would do.
INCOME_KINDS: dict[IncomeType, IncomeKind] = {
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
    IncomeType.ALIMONY_RECEIVED: IncomeKind.ALIMONY_POST_2018,
    IncomeType.INTEREST: IncomeKind.INTEREST,
    IncomeType.DIVIDENDS: IncomeKind.DIVIDENDS,
    IncomeType.CAPITAL_GAINS: IncomeKind.CAPITAL_GAINS,
    IncomeType.RENTAL: IncomeKind.RENTAL_NET,
    IncomeType.TANF: IncomeKind.TANF,
    IncomeType.IN_KIND: IncomeKind.IN_KIND,
    IncomeType.LUMP_SUM: IncomeKind.LUMP_SUM,
    # Unearned for someone who is a member (273.9(b)(2)(ii)); otherwise ``snap.monthly_income``
    # leaves it out.
    IncomeType.FOSTER_CARE: IncomeKind.OTHER_UNTAXED,
    IncomeType.OTHER: IncomeKind.OTHER_UNTAXED,
}
# Income from a business, counted after the costs of earning it (RICR 1.5.4(C), 1.6.8(D)(2)).
NET_OF_COSTS = frozenset({IncomeType.SELF_EMPLOYMENT, IncomeType.RENTAL})


# Wage data, which is unverified upon receipt (273.2(f)(9)(iv)): until someone verifies it
# independently, an income on record from one of these is a lead, and no report of the household.
LEADS = frozenset({EvidenceSource.SWICA, EvidenceSource.WORK_NUMBER})


class ReportedIncome(Recorded):
    """One stream of income before taxes. ``amount`` and ``business_expenses`` are for one
    period of ``frequency``; an hourly ``amount`` is the rate of pay."""

    person: Ref
    type: IncomeType
    amount: Money = Field(ge=0, max_digits=12, decimal_places=2)
    frequency: Frequency
    hours_per_week: Decimal | None = Field(default=None, ge=0)
    hours_record: Recorded | None = None  # where the hours are, if not with the pay
    business_expenses: Money | None = Field(default=None, ge=0)
    for_person: Ref | None = None  # whom a foster care or guardianship payment is for
    # Found in wage data and not verified yet (``LEADS``). The household didn't report it. Left
    # out of a snapshot unless it is so, so one made before is the same.
    lead: bool = Field(default=False, exclude_if=lambda found: not found)

    @model_validator(mode="after")
    def _paid_for(self) -> Self:
        if (self.type is IncomeType.FOSTER_CARE) != (self.for_person is not None):
            raise ValueError("a foster care payment, and only that, says whom it is for")
        return self


class SnapIncomeFacts(BaseModel):
    """One income, and what decides whether a child's earnings count."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    item: ReportedIncome
    age: int | None = Field(default=None, ge=0)
    under_parental_control: bool = False  # lives with a parent or an adult with parental control
    # Elementary or high school, or GED classes, however many hours (273.9(c)(7)).
    in_elementary_or_high_school: bool | None = None
    school_record: Recorded | None = None  # behind that answer
    # A foster care or guardianship payment: whether whom it is for is a member of the household.
    for_member: bool = False


@rule(
    id="snap.monthly_income",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.1(b)(4), 273.2(f)(4)(iv), 273.9(b), (c)(7), (15), 273.10(c)(2); "
        "218-RICR-20-00-1 sections 1.2.6(A)(1)(b), 1.5.2(A)(2)(a)(14), 1.5.3(A)(14), (24), "
        "1.5.4, 1.6.8(C), 1.15(C)(1)",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_monthly_income(ctx: RuleContext, facts: SnapIncomeFacts) -> Criterion:
    """SNAP monthly income

    Turns one reported income into a monthly amount, rounded to the dollar. Weekly pay counts
    4.3333 times and biweekly pay 2.1666 times; an hourly wage is first multiplied by the
    weekly hours. Income from a business or a rental counts after the costs of earning it, and
    never below zero. Self-employment income for a year is spread over 12 months.

    Income of an excluded kind counts as nothing, however often it comes: a lump sum, for
    example, is a resource. So do the earnings of a child under 18 who goes to elementary or
    high school, or to GED classes, however many hours, and is under parental control; if
    another source contradicts whether the child is, that is settled first. A foster care or
    guardianship payment counts only if the person it is for is a member of the household,
    which a foster child or adult is only if the household asks for it. Income that comes less
    often than monthly, or only once, needs a monthly amount from the household. Counted income
    has to be verified.
    """
    item = facts.item
    how = ctx.parameter("snap.income_treatment").text(INCOME_KINDS[item.type].value)
    ctx.input("person", item.person, item.source)

    def reported(*, counted: bool) -> InputUse:
        value = {"type": item.type.value, "amount": item.amount, "frequency": item.frequency.value}
        return read(ctx, "income", value, item, proof=counted and item.amount > 0)

    def excluded(label: str, *why: InputUse) -> Criterion:
        nothing = ctx.derive("monthly_income", lambda *_: ZERO, *why)
        return ctx.establish(label, nothing)

    if how == "excluded":
        return excluded("A kind of income SNAP excludes", reported(counted=False))
    if item.for_person is not None:
        ctx.input("for_person", item.for_person, item.source)
        member = ctx.input("for_member", facts.for_member, SOURCE)
        if not facts.for_member:
            label = "A foster care or guardianship payment for someone outside the household"
            return excluded(label, reported(counted=False), member)

    in_doubt: list[InputUse] = []
    if how == "earned" and facts.under_parental_control:
        limit = ctx.parameter("snap.child_earnings").number("excluded_under")
        age = ctx.input("age", facts.age, item.source)
        record = facts.school_record or Recorded()
        school = read(
            ctx, "in_elementary_or_high_school", facts.in_elementary_or_high_school, record
        )
        child = ctx.all_of(
            "Earnings of a child in school",
            ctx.compare(age, "<", limit, label="Under 18"),
            ctx.is_true(school, label="In elementary or high school, or GED classes"),
        )
        if child.would_fail:  # they count, but another source says that the child is in school
            in_doubt = [school]
        elif child.outcome is not Outcome.FAIL:  # when it is unknown, so is the monthly income
            unsettled = child.outcome is Outcome.UNKNOWN
            return excluded(child.label, reported(counted=unsettled), age, school)

    sources = [reported(counted=True), *in_doubt]
    amount = item.amount
    if item.type in NET_OF_COSTS:
        costs = read(ctx, "business_expenses", item.business_expenses, item)
        sources.append(costs)
        amount = max(amount - (item.business_expenses or ZERO), ZERO)
    if item.frequency is Frequency.HOURLY:
        shown_by = item.hours_record or item  # verified like the pay, wherever they are recorded
        proof = item.amount > 0
        hours = read(ctx, "hours_per_week", item.hours_per_week, shown_by, proof=proof)
        sources.append(hours)
        amount = amount * (item.hours_per_week or ZERO)

    factor = monthly_factor(ctx, item.frequency)
    if item.type is IncomeType.SELF_EMPLOYMENT and item.frequency is Frequency.ANNUALLY:
        months = ctx.parameter("snap.income_conversion").number("annual_income_months")
        monthly = amount / months
    elif factor is not None:
        monthly = amount * factor
    else:
        monthly = ZERO  # never used: the missing monthly amount leaves the value unknown
        sources.append(read(ctx, "monthly_amount", None, item))
    return ctx.establish(
        "Monthly income", ctx.derive("monthly_income", lambda *_: dollars(monthly), *sources)
    )


# -- expenses ---------------------------------------------------------------------------------


class ReportedExpense(Recorded):
    """One bill. ``amount`` is for one period of ``frequency``."""

    type: ExpenseType
    amount: Money = Field(ge=0, max_digits=12, decimal_places=2)
    frequency: Frequency
    paid_by: Ref
    for_person: Ref | None = None  # whose care or medical bill it is, when recorded


class SnapExpenseFacts(BaseModel):
    """One expense, and what about the household decides how much of it counts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    item: ReportedExpense
    people: int = Field(default=1, ge=1)  # who the household's bills are divided among
    shares_counted: int = Field(default=1, ge=0)  # of them, those whose share counts
    payer_share_left_out: bool = False  # an ineligible payer 273.11(c)(2) covers, with income
    # Whose medical bill it is: an elderly or disabled member's counts. None: not known.
    for_elderly_or_disabled: bool | None = None
    average_expenses: bool | None = None  # the household's choice (273.10(d)(3)); None: not asked
    utilities_attested: bool = False  # its word is enough for them (ESAP, RICR 1.24.5(B)(1))


# By what an expense is deducted as (``snap.expense_treatment``).
MUST_BE_PROVED = frozenset({"medical", "child_support", "heating_or_cooling"})
PRORATED = frozenset({"shelter", "utility", "electricity", "dependent_care", "child_support"})


@rule(
    id="snap.monthly_expense",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.2(f)(1)(iv), (xii), 273.9(d), 273.10(d), 273.11(c)(2)(iii); "
        "218-RICR-20-00-1 sections 1.5.6(A)(1)(a)(3), 1.5.7, 1.24.5(B)(1)",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_monthly_expense(ctx: RuleContext, facts: SnapExpenseFacts) -> Criterion:
    """SNAP monthly expense

    Turns one reported bill into the monthly amount that can be deducted. Weekly and biweekly
    bills are converted like income. A bill that comes less often than monthly is averaged over
    the months between bills if the household chooses that.

    Only the kinds SNAP lists can be deducted, and medical costs only for an elderly or
    disabled member. When an ineligible member with income of their own pays the rent, a
    utility, dependent care or child support, the bill is divided evenly among everyone in the
    household and the shares of the ineligible members are left out.

    Medical costs, child support paid and heating or cooling bills have to be verified. In the
    Elderly Simplified Application Project the household's word is enough for heating and
    cooling, unless something contradicts it.
    """
    item = facts.item
    treatment = ctx.parameter("snap.expense_treatment").text(item.type.value)
    ctx.input("person", item.paid_by, item.source)

    def reported() -> InputUse:
        value = {"type": item.type.value, "amount": item.amount, "frequency": item.frequency.value}
        attested = facts.utilities_attested and treatment == "heating_or_cooling"
        proof = item.amount > 0 and treatment in MUST_BE_PROVED and not attested
        return read(ctx, "expense", value, item, proof=proof)

    def not_deducted(label: str, *why: InputUse) -> Criterion:
        nothing = ctx.derive("monthly_expense", lambda *_: ZERO, *why)
        return ctx.establish(label, nothing)

    if treatment == "not_deductible":
        return not_deducted("Not an expense SNAP deducts", reported())
    sources = []
    if treatment == "medical":
        whose = read(ctx, "medical_expense_is_for", facts.for_elderly_or_disabled, item)
        if facts.for_elderly_or_disabled is False:
            return not_deducted("Not for an elderly or disabled member", whose)
        sources.append(whose)
    if treatment == "depends":
        sources.append(read(ctx, "utility_kind", None, item))
    sources.append(reported())

    factor = monthly_factor(ctx, item.frequency)
    intervals = ctx.parameter("snap.expense_averaging_months")
    assert isinstance(intervals.value, dict)  # noqa: S101 (a keyed parameter file)
    monthly = ZERO
    if factor is not None:
        monthly = item.amount * factor
    elif item.frequency.value in intervals.value and facts.average_expenses is not False:
        sources.append(read(ctx, "average_expenses", facts.average_expenses, item))
        monthly = item.amount / intervals.number(item.frequency.value)
    else:  # deducted only in the month it is billed, which the record does not say
        sources.append(read(ctx, "monthly_amount", None, item))
    if facts.payer_share_left_out and treatment in PRORATED:
        shares = {"people": facts.people, "shares_counted": facts.shares_counted}
        sources.append(ctx.input("divided_among", shares, item.source))
        monthly = monthly * facts.shares_counted / facts.people
    # Cents are kept until the deduction is worked out (RICR 1.15(C)(2)).
    amount = ctx.derive("monthly_expense", lambda *_: monthly.quantize(Decimal("0.01")), *sources)
    return ctx.establish("Monthly expense", amount)


class EnergyAssistance(Recorded):
    """Whether someone received more than $20 under LIHEAA or a similar program, at the current
    address, in the application month or the 12 months before (RICR 1.5.7(C)(2)(c)(1))."""

    received: bool


class HeatingOrCooling(Recorded):
    """Whether the household pays for heat or air conditioning apart from its rent, when the bill
    for it is on record as electricity (RICR 1.5.7(C)(2)(a), (f))."""

    billed: bool


class SnapExpensesFacts(BaseModel):
    """The household's bills and what about the household decides how they count.

    ``verified_only``: go on without a bill that still has to be verified (273.2(f)(3)(ii))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[ReportedExpense]
    roles: dict[Ref, str]  # each member's part in the household, from ``snap.household``
    with_own_income: list[Ref] = Field(default_factory=list)
    elderly_or_disabled: list[Ref] = Field(default_factory=list)
    average_expenses: bool | None = None
    heating_or_cooling: HeatingOrCooling | None = None  # None: nobody has asked
    energy_assistance: EnergyAssistance | None = None  # the same
    homeless: bool | None = None  # None: no home address is on record
    utilities_attested: bool = False  # as in ``SnapExpenseFacts``
    verified_only: bool = False


# What an expense is deducted as -> its total in ``SnapExpenses``.
TOTALS = {
    "shelter": "rent_or_mortgage",
    "utility": "other_utilities",
    "electricity": "other_utilities",
    "dependent_care": "dependent_care",
    "child_support": "child_support_paid",
    "medical": "medical",
}


@rule(
    id="snap.expenses",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.9(d), 273.10(d), 273.11(c)(2)(iii); 218-RICR-20-00-1 sections 1.5.7, "
        "1.24.5(B)(1)",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_expenses(ctx: RuleContext, facts: SnapExpensesFacts) -> Criterion:
    """SNAP deductible expenses

    Adds up the household's bills by kind. A heating or cooling bill, separate from the rent,
    brings the standard utility allowance in place of all utility bills, and the allowance is
    never divided. Electricity can run heat or air conditioning, so a household that pays for
    it and has no heating bill is asked. A household with an elderly or disabled member that
    received energy assistance gets the allowance without a bill, so one with such a member and
    no heating bill is asked about that too. A homeless household that pays for any of its
    shelter or utilities can take the homeless shelter deduction instead. So if it isn't known
    whether a household is homeless, that is asked when it has any such costs.

    When the household is decided on what has been verified, a bill that still has to be
    verified is left out, and so is an allowance that rests on one.
    """
    in_household = {p for p, role in facts.roles.items() if role != "nonmember"}
    # Medical costs of a member whose expenses count in full, whether or not they take part.
    whole = {p for p, role in facts.roles.items() if role in ("member", "excluded_full")}
    special = set(facts.elderly_or_disabled)
    treatment = ctx.parameter("snap.expense_treatment")

    def for_special(item: ReportedExpense) -> bool | None:
        if item.for_person is not None:
            return item.for_person in whole & special
        if not whole & special:
            return False
        return True if in_household <= special else None

    steps: list[Criterion] = []

    def counts(step: Criterion, if_not: str) -> bool:
        """Show ``step``, and say whether to count it."""
        left_out = facts.verified_only and step.outcome is Outcome.PENDING_VERIFICATION
        steps.append(ctx.until_verified(if_not, step) if left_out else step)
        return not left_out

    totals = dict.fromkeys(TOTALS.values(), ZERO)
    bills = {"heating_or_cooling": False, "telephone": False, "electricity": False}
    for item in facts.items:
        if item.paid_by not in in_household:
            continue  # only what the household pays (RICR 1.5.6(C)(4))
        prorated = facts.roles[item.paid_by] == "excluded_prorate"
        step = ctx.apply(
            snap_monthly_expense,
            SnapExpenseFacts(
                item=item,
                people=len(in_household),
                shares_counted=shares_counted(facts.roles),
                # With no income of their own, the whole bill counts (1.5.6(A)(1)(a)(3)(EE)).
                payer_share_left_out=prorated and item.paid_by in facts.with_own_income,
                for_elderly_or_disabled=for_special(item),
                average_expenses=facts.average_expenses,
                utilities_attested=facts.utilities_attested,
            ),
        )
        deducted = counts(step, "Not deducted until it is verified")
        found = step.find("monthly_expense")
        if not deducted or found is None or found.missing:
            continue
        kind = treatment.text(item.type.value)
        if kind in TOTALS:
            totals[TOTALS[kind]] += found.value
        if kind in bills:
            bills[kind] = bills[kind] or found.value > 0

    def allowed(
        name: str, label: str, answer: bool | None, fact: Recorded | None, *, proof: bool = True
    ) -> bool:
        """Ask what brings the allowance. Only a yes is verified (RICR 1.5.7(C)(2)(j))."""
        used = read(ctx, name, answer, fact or Recorded(), proof=proof and bool(answer))
        brings = counts(ctx.establish(label, used), "No allowance until it is verified")
        return brings and bool(answer)

    heat, help_received = facts.heating_or_cooling, False
    heated = bills["heating_or_cooling"]
    if not heated and bills["electricity"]:
        billed = heat.billed if heat else None
        heated = allowed(
            "heating_or_cooling_billed",
            "Heat or air conditioning",
            billed,
            heat,
            proof=not facts.utilities_attested,
        )
    if not heated and whole & special:
        energy = facts.energy_assistance
        received = energy.received if energy else None
        help_received = allowed("energy_assistance_received", "Energy assistance", received, energy)
    values = totals | {
        "heating_or_cooling_billed": heated,
        "telephone": bills["telephone"],
        "energy_assistance_received": help_received,
    }
    amounts = ctx.parameter("snap.deduction.amounts")
    shelter = shelter_costs(
        SnapExpenses.model_validate(values), amounts, keeps_deductions=bool(whole & special)
    )
    # Even with costs above the homeless amount, the deduction of them can be smaller (C1).
    if facts.homeless is None and shelter > ZERO:
        steps.append(ctx.establish("Homeless", read(ctx, "homeless", None, Recorded())))
    homeless = bool(facts.homeless)
    values |= {"homeless": homeless, "homeless_shelter_costs": homeless and shelter > ZERO}
    totalled = ctx.derive("deductible_expenses", lambda: values)
    return ctx.all_of("SNAP deductible expenses", *steps, ctx.establish("Totals", totalled))


# -- resources --------------------------------------------------------------------------------


class Owner(Recorded):
    """A person's recorded share of a resource and whether they can get at it."""

    person: Ref
    share: Decimal = Field(default=Decimal(1), gt=0, le=1)
    can_access: bool = True


class ResourceUse(StrEnum):
    """What a resource is used for (#183). Which go with which kind of resource, and how each
    counts, is the parameter snap.resource_use. ``NONE``: none of the uses its kind can have."""

    NONE = "none"
    LOT_FOR_HOME = "lot_for_home"
    PRODUCES_INCOME = "produces_income"
    ESSENTIAL_TO_WORK = "essential_to_work"
    INSTALLMENT_SALE = "installment_sale"
    VEHICLE_UPKEEP = "vehicle_upkeep"
    FOR_SALE = "for_sale"
    IN_PROBATE = "in_probate"
    VACATION_HOME = "vacation_home"
    FARM_VEHICLE_RECENT = "farm_vehicle_recent"
    WORK_TRAVEL = "work_travel"
    HOME = "home"
    TRANSPORTS_DISABLED = "transports_disabled"
    CARRIES_FUEL_OR_WATER = "carries_fuel_or_water"
    MINOR_COMMUTES = "minor_commutes"
    INACCESSIBLE_TRUST = "inaccessible_trust"
    RETIREMENT_PLAN = "retirement_plan"
    CANNOT_BE_CASHED = "cannot_be_cashed"
    FUNERAL_AGREEMENT = "funeral_agreement"
    IRREVOCABLE = "irrevocable"
    PERSONAL_EFFECTS = "personal_effects"
    WORK_EQUIPMENT = "work_equipment"
    NOT_ACCESSIBLE = "not_accessible"
    BUSINESS_LIEN = "business_lien"


# How something counts that is left out whatever it is worth (#183).
LEFT_OUT = frozenset({"excluded", "carries_disabled", "funeral_agreement"})


class ReportedResource(Recorded):
    """Something owned. ``value`` is what it would sell for; ``owed`` what is owed on it.
    ``use`` and ``licensed`` are None when nobody has said (#183)."""

    type: ResourceType
    value: Money = Field(ge=0, max_digits=12, decimal_places=2)
    owed: Money = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    owners: list[Owner] = Field(min_length=1)
    use: ResourceUse | None = None
    licensed: bool | None = None


class RiWorksCoverage(Recorded):
    """Whether the family's RI Works grant covers someone, whoever it is paid to. It still does
    while it is suspended, being recouped or too small to be paid (RICR 1.5.1(A)(4), (5))."""

    covered: bool


def grant_covers(ctx: RuleContext, person: Ref, answer: RiWorksCoverage | None) -> InputUse:
    """Whether the RI Works grant covers ``person``, when nobody has said (``answer`` is None) or
    another source contradicts what was said."""
    name = f"receives_tanf[{person}]"
    return read(ctx, name, answer.covered, answer) if answer else ctx.input(name, None, SOURCE)


class SnapResourceFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    items: list[ReportedResource]
    roles: dict[Ref, str]
    ages: dict[Ref, int | None] = Field(default_factory=dict)
    receives_assistance: list[Ref] = Field(default_factory=list)  # SSI or RI Works
    # Nobody has said whether the household's RI Works grant covers them, or another source
    # contradicts what was said (``coverage``).
    may_receive_assistance: list[Ref] = Field(default_factory=list)
    coverage: dict[Ref, RiWorksCoverage] = Field(default_factory=dict)
    elderly_or_disabled: bool = False
    disabled: list[Ref] = Field(default_factory=list)  # for vehicles that carry them (#183)


@rule(
    id="snap.countable_resources",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.2(f)(4)(iv), 273.8, 273.11(c); 218-RICR-20-00-1 sections 1.5.5, "
        "1.5.6(A)(1)(a)(1)",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_countable_resources(ctx: RuleContext, facts: SnapResourceFacts) -> Criterion:
    """SNAP countable resources

    Adds up what the household owns that counts: cash, bank accounts, certificates, stocks and
    bonds. The home, retirement accounts, life insurance, one vehicle for each adult (at most
    two) and a burial lot for each member do not count, nor does anything that belongs to a
    member who receives SSI or RI Works, not even toward the $100 of cash that decides
    expedited service. Everything an ineligible member owns counts.

    Another vehicle does not count if selling it would bring $1,500 or less, nor does land.
    Nor does a vehicle that is the home, or a licensed one that mostly earns money, is needed
    for travel for work, carries fuel or water for the home, or carries a disabled member (one
    for each). One more licensed vehicle for each adult, and one that a member under 18 drives
    to work, school or a job search, counts only for its value over $4,650. Any other counts for
    what is left after what is owed on it, or for its value over $4,650 if that is more.

    Other property, trusts, annuities, burial funds and anything else count unless their use
    leaves them out: land that earns what it is worth, is needed for work, is for sale or in
    probate, or is a lot for a home; an irrevocable trust that nobody in the household
    controls; an annuity in a retirement plan or that can't be cashed; an irrevocable burial
    fund or one funeral agreement for each member; personal effects, tools for work, or a deposit
    they can't get back.

    Something owned jointly counts in full unless the household has shown that only a share is
    theirs, or that they cannot get at it. What something is used for, or whether a vehicle is
    licensed, is asked only if the total could end up on either side of the limit. Who owns
    something is settled in the same case, if another source contradicts it.
    """
    treatment = ctx.parameter("snap.resource_treatment")
    allowed = ctx.parameter("snap.excluded_resources")
    vehicle = ctx.parameter("snap.vehicle_value")
    liquid_kinds = ctx.parameter("snap.expedited.liquid_resources")
    limit = ctx.parameter("snap.resource_limit").number(
        "elderly_or_disabled" if facts.elderly_or_disabled else "general"
    )
    members = {p for p, role in facts.roles.items() if role != "nonmember"}
    adults = sum(1 for p in members if (facts.ages.get(p) or 0) >= allowed.number("adult_from"))
    left_out = {
        "vehicle": min(
            adults * allowed.number("vehicles_per_adult"), allowed.number("vehicles_per_household")
        ),
        "burial_space": len(members) * allowed.number("burial_lots_per_member"),
    }

    def owners(item: ReportedResource, *, counting: bool) -> list[Owner]:
        """The household's owners. ``counting``: but the members whose resources are excluded."""
        return [
            o
            for o in item.owners
            if o.person in members and not (counting and o.person in facts.receives_assistance)
        ]

    def share(held: list[Owner]) -> Decimal:
        """How much of something the owners ``held`` can get at."""
        return min(sum((o.share for o in held if o.can_access), ZERO), Decimal(1))

    uses = ctx.parameter("snap.resource_use")
    per_adult = ctx.parameter("snap.vehicle_equity_exempt").number("per_adult")
    funerals = ctx.parameter("snap.funeral_agreements").number("per_member") * len(members)
    significant = vehicle.number("significant_return_over")
    by_use = {"depends", "vehicle"}  # the kinds whose use decides how they count

    def worth(item: ReportedResource, part: Decimal, *, equity_test: bool = True) -> Money:
        """What ``part`` of ``item`` counts for, if it counts. ``equity_test``: False for a
        vehicle that counts only for its value over the vehicle figure (RICR 1.5.5(M)(4))."""
        equity = max(item.value - item.owed, ZERO) * part
        how = treatment.text(item.type.value)
        # Nothing that would sell for no significant return counts: a vehicle (1.5.5(D)(1)(d)(5))
        # or land (1.5.5(H)(6)). Stocks and bonds are the exception, and they are liquid.
        if (how == "vehicle" or item.type is ResourceType.OTHER_REAL_PROPERTY) and (
            equity <= significant
        ):
            return ZERO
        if how != "vehicle":
            return equity
        over = max((item.value - vehicle.number("fair_market_value_over")) * part, ZERO)
        return max(over, equity) if equity_test else over

    def use_of(item: ReportedResource) -> str | None:
        """How ``item`` counts by its use, or None if nobody has said what it is used for."""
        key = f"{item.type.value}__{item.use.value}" if item.use else ""
        table = uses.value
        return uses.text(key) if isinstance(table, dict) and key in table else None

    # Unless shown to be less, the whole of a thing is theirs (RICR 1.5.5(J)(5)).
    holding = [owners(item, counting=True) for item in facts.items]
    shown = [all(o.accepted for o in held) for held in holding]
    # What another source contradicts may not be theirs at all.
    claimed_parts = [share([o for o in held if not o.contradicted]) for held in holding]
    whole_parts = [claimed_parts[n] if shown[n] else Decimal(1) for n in range(len(facts.items))]

    def count(least: bool) -> list[tuple[str, Money]]:
        """How each item counts, and for how much: at the least, with every open answer going
        the household's way, or at the most, with none of them doing so."""
        parts = claimed_parts if least else whole_parts
        states: list[str] = []
        for item in facts.items:
            how = treatment.text(item.type.value)
            found = use_of(item) if how in by_use else how
            if found is None:  # nobody has said: it may be left out, or count in full
                found = "excluded" if least else "counted"
            licensed = item.licensed if item.licensed is not None else least
            if found == "excluded_if_licensed":
                found = "excluded" if licensed else "counted"
                if found == "excluded" and item.use is ResourceUse.TRANSPORTS_DISABLED:
                    found = "carries_disabled"
            if how == "vehicle" and found == "counted":
                found = "vehicle_licensed" if licensed else "vehicle"
            states.append(found)
        values = [
            worth(item, parts[n], equity_test=states[n] != "equity_exempt")
            for n, item in enumerate(facts.items)
        ]
        largest = sorted(range(len(facts.items)), key=lambda n: (-values[n], n))
        # One vehicle for each physically disabled member it carries (1.5.5(D)(1)(d)(3)(BB)),
        # and one funeral agreement for each member (273.8(e)(2)). Any more count.
        for limited, allowed_number, otherwise in (
            ("carries_disabled", Decimal(len(facts.disabled)), "vehicle_licensed"),
            ("funeral_agreement", funerals, "counted"),
        ):
            over = [n for n in largest if states[n] == limited][int(allowed_number) :]
            for n in over:
                states[n] = otherwise
        # The vehicles and lots that would count for most are the ones left out. Something
        # reported as worth nothing can turn out to be worth more, and takes a place too.
        places = dict(left_out)
        for n in largest:
            item, kind = facts.items[n], treatment.text(facts.items[n].type.value)
            worth_more = item.contradicted and (share(holding[n]) > 0 or not shown[n])
            taken = states[n] in LEFT_OUT
            if (values[n] > 0 or worth_more) and places.get(kind, 0) > 0 and not taken:
                places[kind] -= 1
                states[n] = "excluded"

        # One more licensed vehicle for each adult counts only for its value over the vehicle
        # figure, whatever it is used for (1.5.5(M)(4)(a)(2)): the ones that gain most from it.
        def gain(n: int) -> Money:
            return values[n] - worth(facts.items[n], parts[n], equity_test=False)

        slots = adults * per_adult
        for n in sorted(range(len(facts.items)), key=lambda n: (-gain(n), n)):
            if states[n] == "vehicle_licensed" and slots > 0:
                slots -= 1
                states[n] = "equity_exempt"
                values[n] = worth(facts.items[n], parts[n], equity_test=False)
        return [(state, ZERO if state in LEFT_OUT else values[n]) for n, state in enumerate(states)]

    lows, highs = count(least=True), count(least=False)
    sources: list[InputUse] = []
    open_questions: list[InputUse] = []
    unsure: set[Ref] = set()
    least = most = liquid = ZERO
    for n, item in enumerate(facts.items):
        held = holding[n]
        if liquid_kinds.text(item.type.value) == "liquid":
            # What a member on SSI or RI Works owns is "exempt for SNAP purposes" (RICR
            # 1.5.5(D)(1)(a)(1)), and expedited service goes by 1.5.5 (RICR 1.3.9(A)(1),
            # (D)(4)). 273.2(i)(1)(i) names no exception, which brings less (C12, #152).
            liquid += worth(item, share(owners(item, counting=True)))
        low, (high_state, high) = lows[n][1], highs[n]
        worth_more = item.contradicted and (share(held) > 0 or not shown[n])
        counts = high_state not in LEFT_OUT and (high > 0 or worth_more)
        described = {
            "type": item.type.value,
            "value": item.value,
            "owed": item.owed,
            "counts_for": high if counts else ZERO,
            "owners": [o.person for o in held],
        }
        used = read(ctx, f"resource[{n}]", described, item, proof=counts)
        least += low  # what it counts for when every open answer goes the household's way
        how, found = treatment.text(item.type.value), use_of(item)
        licence_matters = how == "vehicle" and found in ("excluded_if_licensed", "counted")
        missing = found is None or (licence_matters and item.licensed is None)
        if how in by_use and missing and (worth(item, whole_parts[n]) > 0 or worth_more):
            # Even if this one is left out either way, its use can free a place for another.
            open_questions.append(read(ctx, f"resource_use[{n}]", None, item))
        elif how in by_use and item.use is not None:
            answered = {"use": item.use.value, "licensed": item.licensed}
            if counts:
                sources.append(read(ctx, f"resource_use[{n}]", answered, item))
        if not counts:
            continue
        sources.append(used)
        unsure |= {o.person for o in held if o.person in facts.may_receive_assistance}
        most += high
        claimed = worth(item, claimed_parts[n], equity_test=high_state != "equity_exempt")
        if claimed != high:
            doubtful = min(held, key=lambda o: (not o.contradicted, o.accepted))
            claim = {"share": doubtful.share, "can_access": doubtful.can_access}
            open_questions.append(
                read(ctx, f"resource_ownership[{n}]", claim, doubtful, proof=True)
            )

    if most <= limit or (least > limit and not unsure):
        open_questions = []  # the answers could not change which side of the limit it is
    else:
        open_questions += [grant_covers(ctx, p, facts.coverage.get(p)) for p in sorted(unsure)]
    total = most if most <= limit else least
    countable = ctx.derive("countable_resources", lambda *_: total, *sources, *open_questions)
    return ctx.establish(
        "Countable resources", countable, ctx.derive("liquid_resources", lambda: liquid)
    )


# -- disability -------------------------------------------------------------------------------


class DisabilityBenefit(StrEnum):
    """A benefit or finding that makes a person disabled for SNAP (7 CFR 271.2; RICR
    1.4.11(A)(2)-(9)). ``NONE``: asked, and the person receives none of them."""

    NONE = "none"
    SSI = "ssi"
    SOCIAL_SECURITY_DISABILITY = "social_security_disability"
    STATE_SUPPLEMENT = "state_supplement"
    DISABILITY_MEDICAID = "disability_medicaid"
    DISABILITY_GPA = "disability_gpa"
    GOVERNMENT_DISABILITY_RETIREMENT = "government_disability_retirement"
    VA_TOTAL_DISABILITY = "va_total_disability"
    VA_AID_AND_ATTENDANCE = "va_aid_and_attendance"
    VA_SURVIVOR_WITH_DISABILITY = "va_survivor_with_disability"
    RAILROAD_DISABILITY = "railroad_disability"


class ReportedDisability(Recorded):
    determined_by: DisabilitySource
    va_rating_percent: int | None = Field(default=None, ge=0, le=100)


class ReportedBenefit(Recorded):
    benefit: DisabilityBenefit


class SnapDisabilityFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    ssi: Recorded | None = None  # an SSI income on record
    other_income: Recorded | None = None  # of a kind that can be paid for a disability
    findings: list[ReportedDisability] = Field(default_factory=list)
    benefits: list[ReportedBenefit] = Field(default_factory=list)


@rule(
    id="snap.disability",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 271.2 (elderly or disabled member), 273.2(f)(1)(viii); 218-RICR-20-00-1 "
        "sections 1.4.11(A), 1.6.7(F)",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_disability(ctx: RuleContext, facts: SnapDisabilityFacts) -> Criterion:
    """SNAP disability

    A person is disabled for SNAP only through certain benefits or findings: SSI, Social
    Security disability, a total veterans' disability rating, and the others the regulation
    lists. These have to be verified. Someone who says they are disabled, or whose doctor says
    so, is asked which of these benefits they receive. So is someone 18 or older with Social
    Security, veterans' benefits or a pension, which can be paid for a disability. Anyone else
    nobody has reported as disabled is not.
    """
    ctx.input("person", facts.person, SOURCE)
    total = ctx.parameter("snap.total_disability_rating").number()
    proofs: list[tuple[str, object, Recorded]] = []
    if facts.ssi is not None:
        proofs.append(("receives_ssi", True, facts.ssi))
    for n, finding in enumerate(facts.findings):
        rating = finding.va_rating_percent
        if finding.determined_by is DisabilitySource.SSA or (
            rating is not None and rating >= total
        ):
            found = {"by": finding.determined_by.value, "rating": rating}
            proofs.append((f"disability_finding[{n}]", found, finding))
    for n, received in enumerate(facts.benefits):
        if received.benefit is not DisabilityBenefit.NONE:
            proofs.append((f"disability_benefit[{n}]", received.benefit.value, received))

    if proofs:  # a verified one, if there is any
        name, value, fact = min(proofs, key=lambda p: not p[2].accepted)
        proof = read(ctx, name, value, fact, proof=True)
        return _disabled(ctx, True, proof)
    unexplained = next(iter(facts.findings), facts.other_income)
    if unexplained is not None and not facts.benefits:
        return _disabled(ctx, True, read(ctx, "disability_benefit", None, unexplained))
    # They said that they receive none. Once that is verified, nothing else has to be settled.
    said: list[Recorded] = [*facts.benefits, *facts.findings]
    doubtful = [record for record in said if record.contradicted]
    shown = next((benefit for benefit in facts.benefits if benefit.accepted), None)
    answered = shown or next(iter(doubtful or facts.benefits), Recorded())
    reported = read(ctx, "reported_disabled", bool(facts.findings), answered)
    return _disabled(ctx, False, reported)


def _disabled(ctx: RuleContext, disabled: bool, why: InputUse) -> Criterion:
    answer = ctx.derive("disabled", lambda _: disabled, why)
    return ctx.establish("Disabled as SNAP defines it", answer)
