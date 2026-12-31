"""Medical expenses deducted from a medically needy spend-down, the same for everyone who may have
one (42 CFR 435.831(d) to (i); 210-RICR-40-05-2 sections 2.2(A)(3), 2.5; State plan RI-19-0002,
Handling of Excess Income). ``abd.medically_needy`` explains the order and what counts.
"""

import calendar
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.rules import Criterion, InputUse, Outcome, RuleContext
from app.rules.programs.snap.certification import add_months

ZERO = Decimal(0)
PERIOD_MONTHS = 6  # 210-RICR-40-05-2 2.2(A)(1); State plan RI-19-0002, community budget period
EARLIER_MONTHS = 3  # 435.831(f)(3): the three months before the budget period


class ExpenseKind(StrEnum):
    """Kinds of medical expense, in the order they are deducted (435.831(e), (h)(1))."""

    HEALTH_INSURANCE = "health_insurance"  # premiums, deductibles, coinsurance, co-payments
    NOT_IN_PLAN = "not_in_plan"  # recognized by State law, not covered by the plan
    OVER_PLAN_LIMITS = "over_plan_limits"  # plan services beyond amount, duration or scope
    IN_PLAN = "in_plan"  # services the plan covers
    INSTITUTIONAL = "institutional"  # a health institution other than an acute hospital


ORDER = list(ExpenseKind)


class MedicalExpense(BaseModel):
    """A medical expense: ``amount`` is what the person (or family they're responsible for)
    owes or paid, after anything a third party pays; ``incurred_on`` the day the liability
    arose (the day of service, not the bill); ``paid_on`` the day it was paid, if it is;
    ``used_before`` the part of it already used for an earlier spend-down whose period was not
    denied. ``projected``: institutional costs from ``incurred_on`` to the end of the period at
    the Medicaid rate (435.831(g)(1))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    incurred_on: date
    kind: ExpenseKind
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    paid_on: date | None = None
    projected: bool = False
    used_before: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _used_at_most_all(self) -> "MedicalExpense":
        if self.used_before > self.amount:
            raise ValueError("more used before than the expense")
        if self.projected and self.kind is not ExpenseKind.INSTITUTIONAL:
            raise ValueError("only institutional costs are projected")
        return self


def _last_day(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def meet_spend_down(
    ctx: RuleContext,
    spend_down: InputUse,
    expenses: list[MedicalExpense],
    start: date,
    *,
    renewal: bool,
    reason_fail: str,
) -> tuple[Criterion, list[Criterion]]:
    """Whether the expenses meet the spend-down of the budget period from ``start``, and, when
    they do, the days covered."""
    end = _last_day(add_months(start, PERIOD_MONTHS - 1))
    earliest = start if renewal else add_months(start, -EARLIER_MONTHS)

    def counts(e: MedicalExpense) -> bool:
        if e.incurred_on > end:
            return False
        return e.incurred_on >= earliest or e.paid_on is None or e.paid_on >= start

    usable = [e for e in expenses if counts(e)]
    usable.sort(key=lambda e: (ORDER.index(e.kind), e.incurred_on))
    amounts = [
        ctx.input(f"expense_{n}_{e.kind.value}", e.amount - e.used_before, e.source)
        for n, e in enumerate(usable, 1)
    ]
    deducted = ctx.derive("expenses_deducted", lambda *a: sum(a, ZERO), *amounts)
    met = ctx.compare(
        spend_down,
        "<=",
        deducted,
        label="Spend-down met by medical expenses",
        reason_fail=reason_fail,
    )

    def covered_from(owed: Decimal, *values: Decimal) -> date | None:
        running = ZERO
        if owed <= running:
            return start
        for expense, value in zip(usable, values, strict=True):
            running += value
            if running >= owed:
                return max(expense.incurred_on, start)
        return None

    def last_share(owed: Decimal, *values: Decimal) -> Decimal:
        running = ZERO
        for value in values:
            if running + value >= owed:
                return owed - running
            running += value
        return ZERO

    steps: list[InputUse] = [
        ctx.derive("covered_from", covered_from, spend_down, *amounts),
        ctx.derive("covered_through", lambda _: end, spend_down),
        ctx.derive("owed_on_last_expense", last_share, spend_down, *amounts),
    ]
    return met, [ctx.establish("Coverage", *steps)] if met.outcome is Outcome.PASS else []
