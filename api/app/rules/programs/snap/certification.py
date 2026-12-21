"""SNAP certification periods, reporting and expedited service (7 CFR 273.2(i), 273.10(f),
273.12(a)(5); 218-RICR-20-00-1 sections 1.3.9, 1.8, 1.13, 1.24).

``snap.certification`` assigns the household's reporting type and certification period: the
Elderly Simplified Application Project (ESAP, 36 months, change reporting) for households with
no earned income whose adults are all elderly or disabled; 24 months of change reporting with a
migrant or seasonal farmworker; and otherwise 12 months of simplified reporting with an interim
report in the sixth month and a duty to report income over the gross income limit.

``snap.expedited_service`` screens an application for expedited service: benefits within seven
days for households with almost no income and cash, or whose income and cash fall short of their
housing costs.
"""

from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.snap.financial import SnapFinancialFacts, by_size, snap_net_income


def add_months(month: date, n: int) -> date:
    """The first day of the month ``n`` months after ``month``."""
    index = month.year * 12 + month.month - 1 + n
    return date(index // 12, index % 12 + 1, 1)


def adults_elderly_or_disabled(
    members: Iterable[tuple[int | None, bool]],
    adult_from: Decimal | int,
    elderly_from: Decimal | int,
) -> bool | None:
    """Whether every adult among ``members`` is elderly or disabled, as the Elderly Simplified
    Application Project asks (RICR 1.24.2). Each is an age and whether they are disabled. None
    while an age that decides it is unknown."""
    verdicts: list[bool | None] = []
    for age, disabled in members:
        if disabled:
            verdicts.append(True)
        elif age is None:
            verdicts.append(None)
        elif age >= adult_from:
            verdicts.append(age >= elderly_from)
    if False in verdicts:
        return False
    return None if None in verdicts else True


class SnapCertificationFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    financial: SnapFinancialFacts
    migrant_farmworker: bool = False  # a member is a migrant or seasonal farmworker
    # Cash on hand, checking and savings, savings certificates and lump sums (273.2(i)(1)).
    liquid_resources: Decimal | None = Field(default=None, ge=0)
    # Destitute migrant or seasonal farmworker household; None when nobody has asked.
    destitute_migrant: bool | None = False
    # Not entitled to the month of application, because the household caused the delay (#132).
    starts_next_month: bool = False
    # The last day of the certification period that this application renews, when it was filed
    # by then: the new period starts the day after (7 CFR 273.14; RICR 1.7(B), #45). None for a
    # first application, or one filed after the period ended (RICR 1.7(A)(2)).
    renews_until: date | None = None


@rule(
    id="snap.certification",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.2(h)(2)(ii), 273.10(f), 273.12(a)(5); 218-RICR-20-00-1 sections "
        "1.3.8(C)(1)(d), 1.8, 1.13, 1.24",
        url="https://rules.sos.ri.gov/regulations/part/218-20-00-1",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.APPLICATION_DATE,
)
def snap_certification(ctx: RuleContext, facts: SnapCertificationFacts) -> Criterion:
    """SNAP certification period and reporting

    A household with no earned income whose adults are all 60 or older or disabled joins the
    Elderly Simplified Application Project: certified for 36 months, reporting changes within
    ten days, with no interim report. A household with a migrant or seasonal farmworker is
    certified for 24 months and reports changes. Every other household is a simplified reporter
    certified for 12 months: it files an interim report in the sixth month and otherwise
    reports only income over the gross income limit for its size.

    The period starts with the month of application, or with the next month when the household
    is not entitled to the month of application because it caused the delay: it starts with the
    first month the household is eligible to take part in. A recertification, applied for before
    the household's certification period ends, starts the month after that period.
    """
    income = ctx.apply(snap_net_income, facts.financial)
    earned_used = income.find("earned_income")
    if earned_used is None:
        return ctx.all_of("SNAP certification", income)
    members_used, roles_used = income.find("snap_household_members"), income.find("member_roles")
    size_used = income.find("snap_household_size")
    assert members_used and roles_used and size_used  # noqa: S101 (set with the income)
    periods = ctx.parameter("snap.certification.periods")
    elderly_from = ctx.parameter("snap.household.ages").number("elderly_from")
    adult_from = periods.number("adult_from")
    people = {p.id: p for p in facts.financial.household.people}
    roles: dict[str, str] = dict(roles_used.value)
    disabled = set(facts.financial.disabled)
    taking_part = [(people[p].age, p in disabled) for p in people if roles.get(p) == "member"]

    migrant = ctx.input("migrant_farmworker", facts.migrant_farmworker, facts.financial.source)
    esap = ctx.all_of(
        "Elderly Simplified Application Project",
        ctx.compare(earned_used, "==", Decimal(0), label="No earned income"),
        ctx.is_true(
            ctx.derive(
                "adults_elderly_or_disabled",
                lambda _: adults_elderly_or_disabled(taking_part, adult_from, elderly_from),
                members_used,
            ),
            label="All adults are 60 or older or disabled",
        ),
    )
    if esap.outcome is Outcome.UNKNOWN:
        return ctx.all_of("SNAP certification", income, esap)
    start = ctx.date(RelevantDate.APPLICATION_DATE).replace(day=1)
    later = None
    if facts.renews_until is not None:  # a recertification (273.14(a); RICR 1.7(B))
        later = ctx.input(
            "recertifies_period_ending", facts.renews_until, EvidenceSource.CASEWORKER
        )
        start = facts.renews_until + timedelta(days=1)
    elif facts.starts_next_month:  # the first month it may take part in (273.10(f))
        later = ctx.input("starts_next_month", True, EvidenceSource.CASEWORKER)
        start = add_months(start, 1)
    if esap.outcome is not Outcome.FAIL:
        kind, months, interim = "esap", periods.number("esap_months"), None
    elif facts.migrant_farmworker:
        kind, months, interim = "migrant", periods.number("migrant_months"), None
    else:
        kind, months = "simplified", periods.number("simplified_months")
        interim = add_months(start, int(periods.number("interim_report_month")) - 1)
    simplified = kind == "simplified"
    limit = (
        by_size(ctx.parameter("snap.income_limit.gross_130"), int(size_used.value))
        if simplified
        else None
    )
    values = {
        "certification_type": kind,
        "reporting": "simplified" if simplified else "change",
        "certification_months": int(months),
        "certification_start": start,
        "certification_end": add_months(start, int(months)) - timedelta(days=1),
        "interim_report_month": interim,
        "report_income_over": limit,
    }
    used = (earned_used, migrant, *([later] if later else []))
    derived = [ctx.derive(k, lambda *_, v=v: v, *used) for k, v in values.items() if v is not None]
    # The ESAP test is shown either way; the period is what the rule establishes.
    return ctx.all_of(
        "SNAP certification",
        income,
        ctx.any_of("Reporting type", esap, ctx.establish("Certification period", *derived)),
    )


@rule(
    id="snap.expedited_service",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.2(i); 218-RICR-20-00-1 section 1.3.9",
        url="https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.2",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.APPLICATION_DATE,
)
def snap_expedited_service(ctx: RuleContext, facts: SnapCertificationFacts) -> Criterion:
    """SNAP expedited service

    A household gets benefits within seven days of applying if its monthly gross income is
    under $150 and its cash and accounts are $100 or less; if it is a destitute migrant or
    seasonal farmworker household with $100 or less; or if its gross income and cash together
    are less than its rent or mortgage and utilities (with the utility allowance when it is
    entitled to one).
    """
    income = ctx.apply(snap_net_income, facts.financial)
    gross_used = income.find("gross_income")
    if gross_used is None:
        return ctx.all_of("SNAP expedited service", income)
    shelter_used = income.find("shelter_costs")
    assert shelter_used is not None  # noqa: S101 (set with the gross income)
    limits = ctx.parameter("snap.expedited.limits")
    source = facts.financial.source
    liquid = ctx.input("liquid_resources", facts.liquid_resources, source)
    little_cash = ctx.compare(
        liquid, "<=", limits.number("liquid_resources_up_to"), label="Cash of $100 or less"
    )
    entitled = ctx.any_of(
        "Entitled to expedited service",
        ctx.all_of(
            "Gross income under $150 and cash of $100 or less",
            ctx.compare(gross_used, "<", limits.number("gross_income_under"), label="Under $150"),
            little_cash,
        ),
        ctx.all_of(
            "Destitute migrant or seasonal farmworkers with cash of $100 or less",
            ctx.is_true(ctx.input("destitute_migrant", facts.destitute_migrant, source)),
            little_cash,
        ),
        ctx.compare(
            ctx.derive("income_and_cash", lambda g, c: g + c, gross_used, liquid),
            "<",
            shelter_used,
            label="Income and cash less than rent and utilities",
        ),
    )
    decided = entitled.outcome is not Outcome.UNKNOWN
    expedited = entitled.outcome is not Outcome.FAIL
    applied = ctx.date(RelevantDate.APPLICATION_DATE)
    due = applied + timedelta(days=int(ctx.parameter("snap.expedited.days").number()))
    values = [ctx.derive("expedited", lambda: expedited if decided else None)]
    if decided and expedited:
        values.append(ctx.derive("benefits_due_by", lambda: due))
    screened = ctx.any_of(
        "Screened for expedited service",
        entitled,
        ctx.is_true(
            ctx.derive("normal_processing", lambda: not expedited if decided else None),
            label="Normal processing",
        ),
    )
    return ctx.all_of(
        "SNAP expedited service", income, screened, ctx.establish("Screening", *values)
    )
