"""The SNAP allotment (7 CFR 273.10(a)(1)(ii), (e)(2); 218-RICR-20-00-1 section 1.15.1).

``snap.allotment`` builds on ``snap.income_and_resource_tests``. The monthly allotment is the
maximum allotment for the household's size less 30% of net income, rounded up to the dollar
as Rhode Island does (RICR 1.15.1(D)(3)). One- and two-person households get at least the
minimum benefit, except in an initial month. A household of three or more entitled to nothing
is denied (RI's choice under 273.10(e)(2)(iii)).

In the initial month, the month of application, the allotment is prorated from the day of
application over a standard 30-day month and rounded down. Under $10 nothing is issued for that
month. After the 15th, Rhode Island issues the initial and first full month together.

When the household caused the application to wait past day 30, nothing is paid for the month of
application, and benefits start with the next month (7 CFR 273.2(h)(2)(ii); RICR 1.3.8(C)(1)(b),
(d)). See docs/architecture/snap-clock.md (#132).
"""

import math
import uuid
from datetime import date
from decimal import ROUND_DOWN, Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.snap.financial import (
    SnapFinancialFacts,
    by_size,
    snap_income_and_resource_tests,
)

NO_BENEFIT = "SNAP-NO-BENEFIT"


class LateOnDay30(BaseModel):
    """Something the household was asked for in writing, with an offer of help, that was due
    before day 30 and that it had not given by then (#132). Named by the fact and the person id,
    as the determination that asked for it listed it. ``given_on``: the day it came after all,
    if it did.

    Or the household's interview (#45): ``missed_on`` the interview it missed, ``asked_on`` the
    day it was told that rescheduling was its to do, ``due_on`` day 30, ``given_on`` the day it
    was interviewed after all (7 CFR 273.2(h)(1)(i)(D); 218-RICR-20-00-1 section
    1.3.8(B)(1)(d))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fact: str
    person: str | None
    fact_id: uuid.UUID | None = None
    asked_on: date
    due_on: date
    given_on: date | None = None
    missed_on: date | None = None


class SnapBenefitFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    financial: SnapFinancialFacts
    # The household is applying (or reapplying after a break) and this is its first month.
    initial_month: bool = False
    # Why the application could not be decided by day 30, if that was the household's doing.
    late_on_day_30: list[LateOnDay30] = Field(default_factory=list)
    # For the first month of a recertification's new period: what the household had not done
    # by the end of the period it renews, if that was its doing (#45).
    late_after_period: list[LateOnDay30] = Field(default_factory=list)
    # The day an application delayed by the agency's fault after the period ended is paid from,
    # instead of the day it was filed (#45).
    restored_from: date | None = None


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
        source="7 CFR 273.2(h)(2)(ii), 273.10(a)(1)(ii), (e)(2); 218-RICR-20-00-1 sections "
        "1.3.8(C)(1)(b), (d), 1.5.1(A)(7), 1.15.1",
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

    If the household caused the application to wait past day 30, nothing is paid for the month
    of application. That is so only if it was asked in writing for what was missing, offered
    help, and given at least 15 days, and still had not given it by day 30. Benefits then start
    with the next month, in full.

    A household that applied to be recertified in time, but by the end of its period had not
    done what it was asked to do, in the same way, is paid for the first month of its new
    period only from the day it did the last of it (7 CFR 273.14(e)(2); 218-RICR-20-00-1
    section 1.7(D)(3)(c)). That month is no initial month, so the minimum benefit applies and
    a small amount is still paid (section 1.7(A)(1)(b)(2)). A delay that was the agency's
    leaves the month whole (273.14(e)(1)).

    A household that applied after its period ended is prorated from the day it applied, unless
    the agency's fault delayed the application, such as when it was never given the notice of
    expiration: then it is paid from the day its new period should have begun (7 CFR
    273.14(e)(3); 218-RICR-20-00-1 section 1.7(D)(3)(d)).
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
    minimum = ctx.parameter("snap.allotment.minimum").number()  # published each year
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
    late = restored = None
    if facts.initial_month:
        applied = ctx.date(RelevantDate.APPLICATION_DATE)
        in_month = (applied.year, applied.month) == (month.year, month.month)
        days = int(counts.number("standard_month_days"))
        # The minimum benefit does not apply in an initial month (273.10(e)(2)(ii)(C)).
        start = applied
        if facts.restored_from is not None and facts.restored_from < applied:
            restored = ctx.input("restored_from", facts.restored_from, EvidenceSource.CASEWORKER)
            start = max(facts.restored_from, month)  # never before the month decided
        issued = prorated(computed, start, days) if in_month else computed
        if issued < ctx.parameter("snap.allotment.minimum_initial_issuance").number():
            issued = Decimal(0)
        lost = bool(facts.late_on_day_30)
        if lost:  # the household's delay: from the next month only (273.2(h)(2)(ii))
            listed = [n.model_dump(mode="json") for n in facts.late_on_day_30]
            late = ctx.input("late_on_day_30", listed, EvidenceSource.CASEWORKER)
            issued = Decimal(0)
        values["initial_month_allotment"] = issued
        values["issued_with_next_month"] = (
            not lost and in_month and applied.day > counts.number("combine_after_day")
        )
    elif facts.late_after_period:  # the household's delay at recertification (#45)
        listed = [n.model_dump(mode="json") for n in facts.late_after_period]
        late = ctx.input("late_after_period", listed, EvidenceSource.CASEWORKER)
        days = int(counts.number("standard_month_days"))
        done = max((n.given_on for n in facts.late_after_period if n.given_on), default=None)
        issued = monthly
        if done is not None and (done.year, done.month) == (month.year, month.month):
            issued = prorated(monthly, done, days)
        elif done is not None and done > month:
            issued = Decimal(0)  # done in a later month: nothing for this one
        values["initial_month_allotment"] = issued
    used = (net_used, size_used, initial, *(i for i in (late, restored) if i))
    derived = [ctx.derive(k, lambda *_, v=v: v, *used) for k, v in values.items()]
    entitled = ctx.compare(
        ctx.derive("monthly_allotment_amount", lambda _: monthly, net_used),
        ">",
        Decimal(0),
        label="Entitled to a benefit",
        reason_fail=NO_BENEFIT,
    )
    return ctx.all_of("SNAP allotment", tests, ctx.establish("Allotment", *derived), entitled)
