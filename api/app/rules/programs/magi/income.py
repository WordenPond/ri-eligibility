"""MAGI household income for one applicant (42 CFR 435.603(d), (e), (h)).

Builds on ``magi.household``: the income of every member of the applicant's household, as
current monthly amounts (435.603(h)(1); Rhode Island also uses current monthly income for
current beneficiaries, SPA 13-0020 page S10), counted under 435.603(e), with the exclusions of
435.603(d)(2) and the State's (d)(3) election. The result is compared with the poverty
guideline for the household's family size; the 5% disregard of 435.603(d)(4) is recorded
here and applied by the coverage-group rules, because it may only be used for the group with
the highest income standard.
"""

from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation, ParameterValue
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import (
    FamilyGraph,
    HouseholdFacts,
    Options,
    Ref,
    magi_household,
)

CITE = Citation(
    source="42 CFR 435.603(d), (e), (h)",
    url="https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-C/part-435/subpart-G/section-435.603",
)
CENT = Decimal("0.01")
# HHS publishes its tables for households of 1 to 8; the keys of federal.fpl.by_size_annual.
TABLE_SIZES = 8


class IncomeKind(StrEnum):
    """Kinds of income as MAGI distinguishes them; ``magi.income.treatment`` says which count."""

    WAGES = "wages"
    TIPS = "tips"
    SELF_EMPLOYMENT_NET = "self_employment_net"
    SOCIAL_SECURITY = "social_security"
    SSI = "ssi"
    UNEMPLOYMENT = "unemployment"
    WORKERS_COMPENSATION = "workers_compensation"
    PENSION_TAXABLE = "pension_taxable"
    RETIREMENT_DISTRIBUTION_TAXABLE = "retirement_distribution_taxable"
    VETERANS_BENEFITS = "veterans_benefits"
    CHILD_SUPPORT_RECEIVED = "child_support_received"
    ALIMONY_PRE_2019 = "alimony_pre_2019"
    ALIMONY_POST_2018 = "alimony_post_2018"
    INTEREST = "interest"
    DIVIDENDS = "dividends"
    CAPITAL_GAINS = "capital_gains"
    RENTAL_NET = "rental_net"
    FOREIGN_EARNED = "foreign_earned"
    TANF = "tanf"
    IN_KIND = "in_kind"
    GIFT = "gift"
    LUMP_SUM = "lump_sum"
    SCHOLARSHIP_FOR_EDUCATION = "scholarship_for_education"
    SCHOLARSHIP_FOR_LIVING = "scholarship_for_living"
    AMERICAN_INDIAN_ALASKA_NATIVE_PROTECTED = "american_indian_alaska_native_protected"
    CASH_SUPPORT_FROM_CLAIMANT = "cash_support_from_claimant"
    OTHER_TAXABLE = "other_taxable"
    OTHER_UNTAXED = "other_untaxed"


class PayFrequency(StrEnum):
    """How often income reported for a period other than a month is paid (#94)."""

    HOURLY = "hourly"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"


class IncomeItem(BaseModel):
    """One person's income of one kind (gross; net for self-employment and rental income):
    either a current ``monthly_amount``, or an ``amount`` paid at a ``frequency`` that the rule
    makes monthly with ``magi.income.pay_periods_per_year`` (hourly: with ``hours_per_week``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    kind: IncomeKind
    monthly_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    frequency: PayFrequency | None = None
    hours_per_week: Decimal | None = Field(default=None, gt=0, le=168, decimal_places=2)
    received_this_month: bool = True  # a lump sum counts only in the month received
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None

    @model_validator(mode="after")
    def _one_way_of_saying_it(self) -> Self:
        if (self.monthly_amount is None) == (self.amount is None):
            raise ValueError("give either monthly_amount, or amount and frequency")
        if (self.amount is None) != (self.frequency is None):
            raise ValueError("an amount needs its frequency, and a frequency its amount")
        if (self.frequency is PayFrequency.HOURLY) != (self.hours_per_week is not None):
            raise ValueError("hours_per_week goes with hourly pay, and only with it")
        return self


def as_reported(ctx: RuleContext, item: IncomeItem) -> tuple[dict[str, Any], Decimal]:
    """The item as recorded in the explanation, and its current monthly amount (#94): the
    amount times the pay periods in a year, divided by the months in one; hourly pay is the
    rate times the hours a week, paid weekly. Not rounded: the comparison is exact."""
    said: dict[str, Any] = {"person": item.person, "kind": item.kind.value}
    if item.monthly_amount is not None:
        return {**said, "monthly_amount": item.monthly_amount}, item.monthly_amount
    assert item.amount is not None and item.frequency is not None  # noqa: S101 (validated)
    periods = ctx.parameter("magi.income.pay_periods_per_year")
    each, how = item.amount, item.frequency.value
    if item.frequency is PayFrequency.HOURLY:
        assert item.hours_per_week is not None  # noqa: S101 (validated)
        each, how = item.amount * item.hours_per_week, PayFrequency.WEEKLY.value
        said["hours_per_week"] = item.hours_per_week
    monthly = each * periods.number(how) / periods.number(PayFrequency.MONTHLY.value)
    said |= {"amount": item.amount, "frequency": item.frequency.value, "monthly_amount": monthly}
    return said, monthly


def _shown(monthly: Decimal) -> str:
    """A monthly amount for a note: to the cent when a conversion made it longer."""
    return f"{monthly.quantize(CENT) if monthly != monthly.quantize(CENT) else monthly}"


class TaxYear(BaseModel):
    """What decides whether a person is expected to be required to file for the tax year."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    required_to_file: bool | None = None  # when known directly; otherwise computed
    expected_annual_earned: Decimal | None = Field(default=None, ge=0)
    # Gross income for filing purposes: leave out untaxed income such as untaxed Social Security.
    expected_annual_unearned: Decimal | None = Field(default=None, ge=0)
    blind: bool = False


class HouseholdIncomeFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    household: HouseholdFacts
    income: list[IncomeItem] = Field(default_factory=list)
    tax_year: list[TaxYear] = Field(default_factory=list)

    @model_validator(mode="after")
    def _known_people(self) -> Self:
        known = {p.id for p in self.household.people}
        named = {i.person for i in self.income} | {t.person for t in self.tax_year}
        unknown = sorted(named - known)
        if unknown:
            raise ValueError(f"not among the people: {', '.join(unknown)}")
        listed = [t.person for t in self.tax_year]
        if len(set(listed)) != len(listed):
            raise ValueError("one tax-year entry per person")
        return self


def required_to_file(
    entry: TaxYear | None,
    *,
    dependent: bool,
    married: bool,
    age: int | None,
    amounts: ParameterValue,
    exemption: Decimal,
) -> bool | None:
    """Whether a single filer is expected to be required to file (IRS Publication 501, tables 1
    and 2). ``None`` when it cannot be told from the facts. ``exemption`` is the personal
    exemption, part of the gross income test for someone nobody claims (26 USC 6012(a)(1)(A));
    zero from 2018 (26 USC 151(d)(5))."""
    if entry is not None and entry.required_to_file is not None:
        return entry.required_to_file
    if (
        entry is None
        or entry.expected_annual_earned is None
        or entry.expected_annual_unearned is None
    ):
        return None
    if married:  # married filers have other thresholds: record required_to_file directly
        return None
    extra = amounts.number("aged_or_blind_addition") * (
        (age is not None and age >= 65) + entry.blind
    )
    earned, unearned = entry.expected_annual_earned, entry.expected_annual_unearned
    standard = amounts.number("single_standard_deduction")
    if not dependent:  # table 1: gross income at least the standard deduction (and exemption)
        return earned + unearned >= standard + exemption + extra
    minimum, addition = (
        amounts.number("dependent_minimum"),
        amounts.number("dependent_earned_addition"),
    )
    return (  # table 2: more than any of these
        unearned > minimum + extra
        or earned > standard + extra
        or earned + unearned > max(minimum, min(earned, standard - addition) + addition) + extra
    )


class FamilySize(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    family_size: int = Field(ge=1, le=30)


@rule(
    id="magi.poverty_guideline",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="210-RICR-30-00-5.6(B)(4): the most recently published FPL in effect in the month "
        "the applicant applies",
        url="https://rules.sos.ri.gov/regulations/part/210-30-00-5",
    ),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.APPLICATION_DATE,
)
def poverty_guideline(ctx: RuleContext, size: FamilySize) -> Criterion:
    """Monthly poverty guideline for the family size

    Rhode Island compares MAGI household income with the most recently published federal
    poverty guideline in effect when the applicant applies, so the guideline year follows the
    application date rather than the benefit month. Rhode Island uses the guideline for the 48
    contiguous states and DC. It is the figure for one person plus a step for each other
    person, except in a year whose guidelines don't add the same amount for each person (2016):
    then the published table by household size.
    """
    region = "contiguous"
    used = ctx.input("family_size", size.family_size, "derived")
    n = size.family_size
    table = ctx.parameter_if_any("federal.fpl.by_size_annual")
    if table is not None:
        over = max(n - TABLE_SIZES, 0)
        annual = table.number(f"{region}_{n - over}") + over * table.number(
            f"{region}_each_over_{TABLE_SIZES}"
        )
    else:
        first = ctx.parameter("federal.fpl.first_person_annual").number(region)
        additional = ctx.parameter("federal.fpl.additional_person_annual").number(region)
        annual = first + additional * (n - 1)
    return ctx.establish(
        "Poverty guideline",
        ctx.derive("annual_fpl", lambda _: annual, used),  # exact: comparisons use this
        ctx.derive("monthly_fpl", lambda _: (annual / 12).quantize(CENT), used),  # for display
    )


def _percent(part: Decimal, whole: Decimal) -> Decimal:
    return (part * 100 / whole).quantize(CENT, rounding=ROUND_DOWN)


@rule(
    id="magi.household_income",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=CITE,
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def magi_household_income(ctx: RuleContext, facts: HouseholdIncomeFacts) -> Criterion:
    """MAGI household income

    Adds up the current monthly MAGI-based income of everyone in the applicant's household.
    Income of a child living with a parent, or of a tax dependent who is not a spouse or
    child, is left out when that person is not expected to be required to file a tax return.
    Rhode Island also counts cash support given to such a dependent by the person claiming
    them. The total is compared with the poverty guideline for the family size; the 5% disregard
    is shown here and applied by the coverage-group rules.
    """
    household = ctx.apply(magi_household, facts.household)
    members_used, size_used = household.find("household_members"), household.find("family_size")
    treatment = ctx.parameter("magi.income.treatment")
    cash_support = ctx.parameter("magi.income.count_claimant_cash_support")
    filing = ctx.parameter("federal.irs.filing_requirement")
    exemption = ctx.parameter("federal.irs.personal_exemption").number()
    disregard_pct = ctx.parameter("magi.income_disregard_pct_fpl")
    if members_used is None or size_used is None or members_used.missing:
        return ctx.all_of("MAGI household income", household)
    members: list[str] = list(members_used.value)
    limits = ctx.parameter("magi.household.child_age_limit")
    graph = FamilyGraph(
        facts.household,
        Options(int(limits.number("under")), int(limits.number("full_time_student_under")), "one"),
    )
    people = graph.people
    tax_years = {t.person: t for t in facts.tax_year}
    items: list[InputUse] = []
    notes: list[str] = []
    counted: list[tuple[InputUse, Decimal]] = []
    needed: set[str] = set()
    for n, item in enumerate(facts.income):
        if item.person not in members:
            continue
        said, monthly = as_reported(ctx, item)
        used = ctx.input(
            f"income[{n}]",
            said,
            item.source,
            verification=item.verification,
            verify=item.verification is not None,
        )
        items.append(used)
        how = treatment.text(item.kind.value)
        label = f"{item.person} {item.kind.value} {_shown(monthly)}"
        claimant = graph.claimant(item.person)
        # A (f)(2)(i) dependent: claimed by someone who is not their spouse or parent.
        other_dependent = claimant is not None and not (
            claimant in graph.spouses.get(item.person, set())
            or claimant in graph.parents.get(item.person, set())
        )
        in_taxpayers_household = other_dependent and claimant in members
        if how == "excluded" or (how == "month_received" and not item.received_this_month):
            notes.append(f"{label}: not MAGI income (435.603(e))")
            continue
        # (d)(3): support from the claimant counts in the dependent's own household only.
        if how == "state_option" and not (
            cash_support.flag() and other_dependent and not in_taxpayers_household
        ):
            notes.append(f"{label}: not counted (435.603(d)(3))")
            continue
        # (d)(2): a child living with a parent, or a (f)(2)(i) dependent, counts only if they
        # are expected to be required to file. Spouses are never excluded this way.
        # "Included in the household of a parent": a parent in the household claims them, or
        # they are a child (under the age limit). An adult who takes in a parent is not.
        parents_here = [q for q in graph.parents.get(item.person, set()) if q in members]
        with_parent = bool(parents_here) and (
            claimant in parents_here or bool(graph.under_limit(item.person))
        )
        if (with_parent or in_taxpayers_household) and how != "state_option":
            person = people[item.person]
            files = required_to_file(
                tax_years.get(item.person),
                # Nobody is a dependent of someone who need not file and files only for a
                # refund, or does not file (Publication 501), so unclaimed means Table 1.
                dependent=claimant is not None,
                married=bool(graph.spouses.get(item.person)),
                age=person.age,
                amounts=filing,
                exemption=exemption,
            )
            if files is None:
                needed.add(f"whether {item.person} is expected to be required to file taxes")
                continue
            if not files:
                paragraph = "(d)(2)(i)" if with_parent else "(d)(2)(ii)"
                notes.append(f"{label}: not counted, not required to file (435.603{paragraph})")
                continue
        notes.append(f"{label}: counted")
        counted.append((used, monthly))
    needed |= graph.missing  # an age the household rule did not need, but (d)(2)(i) does
    sources = (members_used, size_used, *items)
    if needed:
        missing = ctx.derive("facts_needed", lambda *_: sorted(needed), *sources)
        total = ctx.derive("household_income", lambda *_: None, *sources)
        return ctx.all_of(
            "MAGI household income", household, ctx.establish("Income", total, missing)
        )
    income_total = sum((amount for _, amount in counted), Decimal(0))
    guideline = ctx.apply(poverty_guideline, FamilySize(family_size=int(size_used.value)))
    annual_used = guideline.find("annual_fpl")
    assert annual_used is not None  # noqa: S101 (always established)
    fpl = Decimal(annual_used.value) / 12  # exact, never rounded before comparing
    pct = disregard_pct.number()
    values: dict[str, Any] = {
        "household_income": income_total,
        "percent_fpl": _percent(income_total, fpl),
        "disregard_amount": (fpl * pct).quantize(CENT),
        "percent_fpl_after_disregard": _percent(max(income_total - fpl * pct, Decimal(0)), fpl),
        "income_explained": notes,
    }
    derived = [ctx.derive(name, lambda *_, v=v: v, *sources) for name, v in values.items()]
    return ctx.all_of(
        "MAGI household income", household, guideline, ctx.establish("Income", *derived)
    )
