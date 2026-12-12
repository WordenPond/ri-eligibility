"""The SNAP allotment (7 CFR 273.10(a)(1)(ii), (e)(2); 218-RICR-20-00-1 section 1.15.1).

``snap.allotment`` builds on ``snap.income_and_resource_tests``. The monthly allotment is the
maximum allotment for the household's size less 30% of net income, rounded up to the dollar
as Rhode Island does (RICR 1.15.1(D)(3)). One- and two-person households get at least the
minimum benefit, except in an initial month. A household of three or more entitled to nothing
is denied (RI's choice under 273.10(e)(2)(iii)).

In the initial month, the month of application, the allotment is prorated from the day of
application over a standard 30-day month and rounded down. Under $10 nothing is issued for that
month. After the 15th, Rhode Island issues the initial and first full month together.
"""

import math
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict

from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.snap.financial import (
    SnapFinancialFacts,
    by_size,
    snap_income_and_resource_tests,
)

NO_BENEFIT = "SNAP-NO-BENEFIT"


class SnapBenefitFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    financial: SnapFinancialFacts
    # The household is applying (or reapplying after a break) and this is its first month.
    initial_month: bool = False


def prorated(allotment: Decimal, applied: date, month_days: int) -> Decimal:
    """The initial month's share: allotment x (31 - day of application) / 30, the 31st counting
    as the 30th, rounded down (273.10(a)(1)(ii)(A), (C))."""
    day = min(applied.day, month_days)
    share = allotment * (month_days + 1 - day) / month_days
    return share.quantize(Decimal(1), rounding=ROUND_DOWN)


@rule(
    id="snap.allotment",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.10(a)(1)(ii), (e)(2); 218-RICR-20-00-1 sections 1.5.1(A)(7), 1.15.1",
        url="https://rules.sos.ri.gov/regulations/part/218-20-00-1",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={NO_BENEFIT: "A household of three or more is entitled to no benefit"},
)
def snap_allotment(ctx: RuleContext, facts: SnapBenefitFacts) -> Criterion:
    """SNAP allotment

    The household's monthly benefit is the maximum allotment for its size less 30% of its net
    income, the 30% rounded up to the dollar. Households of one or two get at least the
    minimum benefit; a household of three or more that would get nothing is denied. In the
    month of application the benefit is prorated from the day of application over a 30-day
    month and rounded down, with nothing issued under $10; when the application comes after
    the 15th, the first full month is issued with it.
    """
    tests = ctx.apply(snap_income_and_resource_tests, facts.financial)
    if tests.outcome in (Outcome.FAIL, Outcome.UNKNOWN):
        return ctx.all_of("SNAP allotment", tests)
    net_used, size_used = tests.find("net_income"), tests.find("snap_household_size")
    assert net_used is not None and size_used is not None  # noqa: S101 (set once tests decide)
    size = int(size_used.value)
    shares = ctx.parameter("snap.allotment.shares")
    counts = ctx.parameter("snap.allotment.counts")
    table = ctx.parameter("snap.allotment.maximum")
    maximum = by_size(table, size)
    expected = Decimal(math.ceil(net_used.value * shares.number("net_income")))
    computed = max(maximum - expected, Decimal(0))
    minimum = (by_size(table, 1) * shares.number("minimum_benefit")).quantize(
        Decimal(1), rounding=ROUND_HALF_UP
    )
    small = size <= counts.number("minimum_benefit_up_to_size")
    monthly = max(computed, minimum) if small else computed

    initial = ctx.input("initial_month", facts.initial_month, facts.financial.source)
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    values: dict[str, Decimal | bool] = {
        "maximum_allotment": maximum,
        "expected_contribution": expected,
        "minimum_benefit": minimum,
        "monthly_allotment": monthly,
    }
    if facts.initial_month:
        applied = ctx.date(RelevantDate.APPLICATION_DATE)
        in_month = (applied.year, applied.month) == (month.year, month.month)
        days = int(counts.number("standard_month_days"))
        # The minimum benefit does not apply in an initial month (273.10(e)(2)(ii)(C)).
        issued = prorated(computed, applied, days) if in_month else computed
        if issued < ctx.parameter("snap.allotment.minimum_initial_issuance").number():
            issued = Decimal(0)
        values["initial_month_allotment"] = issued
        values["issued_with_next_month"] = in_month and applied.day > counts.number(
            "combine_after_day"
        )
    derived = [
        ctx.derive(k, lambda *_, v=v: v, net_used, size_used, initial) for k, v in values.items()
    ]
    entitled = ctx.compare(
        ctx.derive("monthly_allotment_amount", lambda _: monthly, net_used),
        ">",
        Decimal(0),
        label="Entitled to a benefit",
        reason_fail=NO_BENEFIT,
    )
    return ctx.all_of("SNAP allotment", tests, ctx.establish("Allotment", *derived), entitled)
