"""SNAP income, deductions and the income and resource tests (7 CFR 273.8, 273.9, 273.10(e);
218-RICR-20-00-1 sections 1.5, 1.15(E)).

``snap.net_income`` counts the household's gross income (all members' income, ineligible
members' as 273.11(c) says, less exclusions) and subtracts the deductions in the order of
273.10(e)(1)(i). Each income amount and each step is rounded to whole dollars, half up
(273.10(e)(1)(ii)(A); RICR 1.15(C)(1)). Shelter and medical costs keep their cents until the
deduction is rounded: RICR 1.15(C)(2)(a) ("not rounded until totaled") is the election in
273.10(e)(1)(ii) to round only the final shelter and medical deductions.

``snap.income_and_resource_tests`` applies the tests of RICR 1.15(E): the 130% gross test and
the resource limit unless the household is categorically eligible or has an elderly or
disabled member, Rhode Island's 185% / 200% ceilings for categorical eligibility through a
TANF-funded service, and the 100% net test for everyone not wholly categorically eligible,
except one- and two-person households eligible through a TANF-funded service (RICR
1.15(A)(6)(a)).
"""

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation, ParameterValue
from app.rules import Criterion, InputUse, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeKind
from app.rules.programs.snap.household import SnapHouseholdFacts, snap_household

GROSS_OVER = "SNAP-GROSS-OVER"
NET_OVER = "SNAP-NET-OVER"
RESOURCES_OVER = "SNAP-RESOURCES-OVER"
Money = Decimal
ZERO = Decimal(0)


def dollars(amount: Decimal) -> Decimal:
    """Whole dollars: 1-49 cents down, 50-99 cents up (273.10(e)(1)(ii)(A))."""
    return amount.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def by_size(table: ParameterValue, size: int) -> Decimal:
    """A limit from a table listed by household size, plus the amount for each member over the
    largest size listed."""
    assert isinstance(table.value, dict)  # noqa: S101 (checked by the parameter file)
    largest = max(int(k) for k in table.value if k.isdigit())
    extra = max(size - largest, 0)
    return table.number(str(min(size, largest))) + table.number("each_additional") * extra


def shares_counted(roles: dict[str, str]) -> int:
    """Of the equal shares an ineligible member's income or bills are divided into, one for each
    person in the household, how many count for the rest of it: all but the shares of the
    members 273.11(c)(2) covers, whichever of them earned or paid the money."""
    return sum(1 for role in roles.values() if role not in ("excluded_prorate", "nonmember"))


class SnapIncomeItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    kind: IncomeKind
    monthly_amount: Money = Field(ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None
    fact_id: uuid.UUID | None = None  # the evidence it was worked out from


class SnapExpenses(BaseModel):
    """Monthly expenses the household pays (7 CFR 273.9(c)(17), (d))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    child_support_paid: Money = Field(default=ZERO, ge=0)  # legally obligated, to non-members
    dependent_care: Money = Field(default=ZERO, ge=0)
    # Out-of-pocket medical costs of the elderly or disabled members, excluding special diets.
    medical: Money = Field(default=ZERO, ge=0)
    rent_or_mortgage: Money = Field(default=ZERO, ge=0)  # with property taxes and insurance
    heating_or_cooling_billed: bool = False  # billed separately from rent or mortgage
    energy_assistance_received: bool = False  # LIHEAP over $20 in the month or past 12
    # Actual utilities when no utility allowance applies; never internet (7 U.S.C. 2014(e)(6)(E)).
    other_utilities: Money = Field(default=ZERO, ge=0)
    telephone: bool = False  # basic service for one telephone
    homeless: bool = False  # all members homeless and not in free shelter all month
    homeless_shelter_costs: bool = False  # the homeless household pays for shelter or utilities


def shelter_costs(
    expenses: SnapExpenses, amounts: ParameterValue, *, keeps_deductions: bool
) -> Decimal:
    """A month of shelter: the rent or mortgage, and the utilities or the allowance that stands in
    for them. ``keeps_deductions``: an elderly or disabled member's deductions apply, so energy
    assistance brings the allowance too (RICR 1.5.7(C)(2)(c))."""
    assisted = keeps_deductions and expenses.energy_assistance_received
    if expenses.heating_or_cooling_billed or assisted:
        return expenses.rent_or_mortgage + amounts.number("standard_utility_allowance")
    telephone = amounts.number("telephone_allowance") if expenses.telephone else ZERO
    return expenses.rent_or_mortgage + expenses.other_utilities + telephone


class SnapFinancialFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    household: SnapHouseholdFacts
    # Members who are disabled as 7 CFR 271.2 defines it; age 60 or over counts separately.
    disabled: list[Ref] = Field(default_factory=list)
    income: list[SnapIncomeItem] = Field(default_factory=list)
    expenses: SnapExpenses = SnapExpenses()
    countable_resources: Money | None = Field(default=None, ge=0)
    # all_assistance: every member receives RI Works (TANF), SSI or GPA (273.2(j)(2)(i));
    # tanf_service: the household is authorized a TANF-funded service (RI BBCE).
    categorical: Literal["none", "all_assistance", "tanf_service"] = "none"
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="snap.net_income",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.9, 273.10(e)(1), 273.11(c); 218-RICR-20-00-1 sections 1.5.2, "
        "1.5.3, 1.5.7",
        url="https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_net_income(ctx: RuleContext, facts: SnapFinancialFacts) -> Criterion:
    """SNAP gross and net income

    Adds up the household's monthly income, counting all of a disqualified member's income
    or all but their share as the rules require, and leaving out excluded income and child
    support the household pays. From that gross income it subtracts the earned income
    deduction (20%), the standard deduction, medical costs of elderly or disabled members over
    $35, dependent care, and shelter costs above half the remaining income (capped unless a
    member is elderly or disabled). A homeless household that pays anything for shelter gets
    the homeless shelter deduction instead, if that is more. The household keeps the deductions
    an elderly or disabled member brings while that member is disqualified.
    """
    household = ctx.apply(snap_household, facts.household)
    members_used = household.find("snap_household_members")
    # Unknown members, or nobody who can take part: there is no household to budget for.
    if members_used is None or household.outcome is Outcome.FAIL:
        return ctx.all_of("SNAP net income", household)
    roles_used, size_used = household.find("member_roles"), household.find("snap_household_size")
    assert roles_used is not None and size_used is not None  # noqa: S101 (set with the members)
    members: list[str] = list(members_used.value)
    roles: dict[str, str] = dict(roles_used.value)
    size = int(size_used.value)
    treatment = ctx.parameter("snap.income_treatment")
    shares = ctx.parameter("snap.deduction.shares")
    amounts = ctx.parameter("snap.deduction.amounts")
    ages = ctx.parameter("snap.household.ages")
    people = {p.id: p for p in facts.household.people}
    eligible = [p for p in members if roles[p] == "member"]
    counted_shares = shares_counted(roles)
    elderly_from = ages.number("elderly_from")

    def elderly_or_disabled_member(p: str) -> bool:  # 7 CFR 271.2
        age = people[p].age
        return p in facts.disabled or (age is not None and age >= elderly_from)

    elderly_or_disabled = any(elderly_or_disabled_member(p) for p in eligible)
    # The deductions such a member brings go on applying to the others while they are
    # disqualified (273.11(c)(1)(i); RICR 1.5.6(A)(1)(b)(1)(AA)).
    keeps_deductions = elderly_or_disabled or any(
        elderly_or_disabled_member(p) for p in members if roles[p] == "excluded_full"
    )

    # An RI Works grant is the family's, whoever it is paid to: not an income of their own.
    own_income = {
        i.person
        for i in facts.income
        if i.kind is not IncomeKind.TANF
        and i.monthly_amount > 0
        and treatment.text(i.kind.value) in ("earned", "unearned")
    }

    items: list[InputUse] = []
    earned = unearned = ZERO
    for n, item in enumerate(facts.income):
        if item.person not in members:
            continue
        items.append(
            ctx.input(
                f"income[{n}]",
                {
                    "person": item.person,
                    "kind": item.kind.value,
                    "monthly_amount": item.monthly_amount,
                },
                item.source,
                verification=item.verification,
                verify=item.verification is not None,
                fact_id=item.fact_id,
            )
        )
        how = treatment.text(item.kind.value)
        amount = dollars(item.monthly_amount)  # each entry (RICR 1.15(C)(1))
        if roles[item.person] == "excluded_prorate":  # 273.11(c)(2): all but their share
            # A grant is divided only if they have income too (RICR 1.5.6(A)(1)(a)(2)(BB)).
            whole = item.kind is IncomeKind.TANF and item.person not in own_income
            amount = amount * (len(members) if whole else counted_shares) / len(members)
        if how == "earned":
            earned += amount
        elif how == "unearned":
            unearned += amount
    expenses = facts.expenses
    expenses_used = ctx.input("expenses", expenses.model_dump(mode="json"), facts.source)
    support = ctx.parameter("snap.child_support_paid").text()
    excluded = expenses.child_support_paid if support == "exclusion" else ZERO
    gross = dollars(max(earned + unearned - excluded, ZERO))
    earned_deduction = dollars(earned * shares.number("earned_income"))
    standard = by_size(ctx.parameter("snap.deduction.standard"), max(size, 1))
    medical = ZERO
    if keeps_deductions and expenses.medical > amounts.number("medical_threshold"):
        actual = expenses.medical - amounts.number("medical_threshold")
        use_actual = expenses.medical > amounts.number("actual_medical_over")
        medical = dollars(actual if use_actual else amounts.number("standard_medical"))
    adjusted = max(
        gross - earned_deduction - standard - medical - dollars(expenses.dependent_care),
        ZERO,
    )

    shelter = shelter_costs(expenses, amounts, keeps_deductions=keeps_deductions)
    if expenses.homeless and not expenses.homeless_shelter_costs:
        shelter = ZERO  # in free shelter, nothing is deducted
    excess = max(shelter - adjusted * shares.number("shelter_income"), ZERO)
    if not keeps_deductions:
        excess = min(excess, amounts.number("excess_shelter_cap"))
    shelter_deduction = dollars(excess)
    # A homeless household that pays for shelter gets the homeless amount as a deduction of its
    # own, unless the excess shelter deduction of its actual costs is larger (7 U.S.C.
    # 2014(e)(6)(D); 7 CFR 273.9(d)(6)(i), 273.10(e)(1)(i)(G)). RICR 1.5.7(A)(6)(e)(1)(AA)
    # calls the amount an estimate of shelter costs instead, which brings less (C1, #152).
    homeless_deduction = ZERO
    if expenses.homeless and expenses.homeless_shelter_costs:
        estimate = dollars(amounts.number("homeless_shelter_estimate"))
        if estimate > shelter_deduction:
            homeless_deduction, shelter_deduction = estimate, ZERO
        # As shelter costs the estimate still counts where it brings more: expedited service
        # compares them with income and cash (RICR 1.3.9(A)(1), 1.5.7(A)(6)(e)(1)(AA)).
        shelter = max(shelter, amounts.number("homeless_shelter_estimate"))
    net = max(adjusted - shelter_deduction - homeless_deduction, ZERO)

    sources = (members_used, expenses_used, *items)
    values: dict[str, Any] = {
        "gross_income": gross,
        "earned_income": dollars(earned),
        "earned_income_deduction": earned_deduction,
        "standard_deduction": standard,
        "medical_deduction": medical,
        "dependent_care_deduction": dollars(expenses.dependent_care),
        "shelter_costs": dollars(shelter),
        "excess_shelter_deduction": shelter_deduction,
        "homeless_shelter_deduction": homeless_deduction,
        "net_income": net,
        "elderly_or_disabled_household": elderly_or_disabled,
    }
    derived = [ctx.derive(k, lambda *_, v=v: v, *sources) for k, v in values.items()]
    return ctx.all_of("SNAP net income", household, ctx.establish("Income", *derived))


@rule(
    id="snap.income_and_resource_tests",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.2(j)(2), 273.8(b), 273.9(a), 273.10(e)(2)(i); 218-RICR-20-00-1 "
        "sections 1.5.1, 1.5.5(B), 1.15(A), (E)",
        url="https://rules.sos.ri.gov/regulations/part/218-20-00-1",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        GROSS_OVER: "Gross income is over the limit for the household size",
        NET_OVER: "Net income is over the limit for the household size",
        RESOURCES_OVER: "Countable resources are over the limit",
    },
)
def snap_income_and_resource_tests(ctx: RuleContext, facts: SnapFinancialFacts) -> Criterion:
    """SNAP income and resource tests

    A household where everyone receives RI Works, SSI or GPA meets the tests outright. A
    household authorized a TANF-funded service is categorically eligible when its gross income
    is within 185% of the poverty line (200% with an elderly or disabled member); it then has
    no gross income or resource test. Other households must have gross income within 130% of
    the poverty line, unless a member is elderly or disabled, and resources within the limit.
    Every household that is not categorically eligible must have net income within 100% of the
    poverty line. A household that is, through a TANF-funded service, has no net income test:
    what it gets is worked out as usual, and one of three or more that would get nothing is
    denied then.
    """
    income = ctx.apply(snap_net_income, facts)
    gross_used = income.find("gross_income")
    if gross_used is None:
        return ctx.all_of("SNAP income and resource tests", income)
    net_used, ed_used = income.find("net_income"), income.find("elderly_or_disabled_household")
    size_used = income.find("snap_household_size")
    assert net_used is not None and ed_used is not None and size_used is not None  # noqa: S101
    size = int(size_used.value)
    ed = bool(ed_used.value)
    kind = ctx.input("categorical", facts.categorical, facts.source)
    if facts.categorical == "all_assistance":  # 273.2(j)(2)(i): deemed to meet all three
        deemed = ctx.is_true(
            ctx.derive("all_receive_assistance", lambda k: k == "all_assistance", kind),
            label="Everyone receives RI Works, SSI or GPA",
        )
        return ctx.all_of("SNAP income and resource tests", income, deemed)

    def limit(parameter: str, name: str) -> InputUse:
        value = by_size(ctx.parameter(parameter), size)
        return ctx.derive(name, lambda _: value, size_used)

    net_test = ctx.compare(
        net_used,
        "<=",
        limit("snap.income_limit.net_100", "net_limit"),
        label="Net income at or below 100% of poverty",
        reason_fail=NET_OVER,
    )
    within: Criterion | None = None
    if facts.categorical == "tanf_service":
        ceiling = "snap.income_limit.bbce_200" if ed else "snap.income_limit.bbce_185"
        within = ctx.compare(
            gross_used,
            "<=",
            limit(ceiling, "categorical_limit"),
            label="Gross income within the categorical eligibility limit",
        )
        if within.outcome is not Outcome.FAIL:
            # No categorically eligible household has to meet the net income test (273.9(a),
            # 273.2(j)(2)(xi)). RICR 1.15(E)(1) applies it to those of three or more, which
            # brings less (C10, #152). Whether they get anything is the benefit's question.
            return ctx.all_of("SNAP income and resource tests", income, within)
    normal: list[Criterion] = []
    if not ed:
        normal.append(
            ctx.compare(
                gross_used,
                "<=",
                limit("snap.income_limit.gross_130", "gross_limit"),
                label="Gross income at or below 130% of poverty",
                reason_fail=GROSS_OVER,
            )
        )
    resources = ctx.input("countable_resources", facts.countable_resources, facts.source)
    cap = ctx.parameter("snap.resource_limit").number("elderly_or_disabled" if ed else "general")
    normal.append(
        ctx.compare(
            resources, "<=", cap, label="Resources within the limit", reason_fail=RESOURCES_OVER
        )
    )
    # Over the ceiling, the failed ceiling test stays in the trace beside the normal tests.
    return ctx.all_of(
        "SNAP income and resource tests",
        income,
        ctx.any_of(
            "Categorically eligible, or within the gross income and resource limits",
            within,
            ctx.all_of("Gross income and resource limits", *normal),
        )
        if within is not None
        else ctx.all_of("Gross income and resource limits", *normal),
        net_test,
    )
