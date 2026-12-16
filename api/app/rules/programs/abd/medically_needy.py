"""Community medically needy coverage for elders and adults with disabilities: the six-month
spend-down (Social Security Act 1902(a)(10)(C); 42 CFR 435.831; 210-RICR-40-05-2).

Income is counted by the SSI method (2.3(A)(1)a). The budget period is six months from the first
day of the month of application (2.2(A)(1)). The spend-down is the six months' countable income
less six times the medically needy income limit for the family (2.3(A)); at or below it there is
nothing to spend down, even when a month is over (2.3(A)(2)).

Medical expenses the person, or family they're responsible for, has to pay and no third party
pays are deducted (435.831(d); 2.5(A)):

- incurred in the budget period, paid or unpaid;
- in the first period, incurred in the three months before it, paid or unpaid (435.831(f)(3));
- incurred earlier and still unpaid, or paid during the period (2.5(A)(2); 435.831(f)(5),
  (f)(6), (g)(3));
- never a part already used for an earlier spend-down, unless that period was denied (2.5(B)).

A renewal starts a new six-month period from the month of renewal (2.4), without the three
months before it. Costs in a health institution other than an acute hospital may be projected
to the end of the period at the Medicaid rate (435.831(g)(1), elected in 2.5(B)(2)(e)); they are
deducted last.

They are deducted by kind (435.831(h)(1); 2.5(B)(2)): health insurance costs, services the
State recognizes but its plan doesn't cover, plan services over the plan's limits, plan
services, then institutional costs; within each kind the oldest first. Coverage begins on the
day the expense that meets the spend-down was incurred, not the billing date (2.2(A)(3);
435.831(i)(3)), or on the first day of the period for an expense from before it, and lasts to
the end of the period. What was used for the spend-down is the person's to pay (435.831(i)(5);
2.6(A)(2)).

Resources are tested as of the first month, against the medically needy limit.

Rhode Island's budget period begins in the month of application (2.2(A)(1)), so it never
includes retroactive months (435.831(a)(2) is an option it doesn't take); bills from them count
as above. Not elected, and not modelled: projecting other predictable expenses (435.831(g)(2)).
Medically needy coverage for children, pregnant people and parents (2.1(A), counted by MAGI)
needs research first (#227).
"""

import calendar
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, InputUse, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, countable_income
from app.rules.programs.abd.resources import (
    ResourceStandard,
    SsiResourceFacts,
    countable_resources,
)
from app.rules.programs.ltss.income import medically_needy_limit
from app.rules.programs.snap.certification import add_months

NOT_MET = "MN-SPENDDOWN-NOT-MET"
ZERO = Decimal(0)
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


class MedicallyNeedyFacts(BaseModel):
    """The six-month budget period of an application, or of a renewal (``renewal``).

    ``income``: the income of the month, the same anticipated for each of the six months, or
    one entry for each of the six months in order. ``family_size``: the people the limit is
    for, by default those whose income is counted. ``resources``: as of the first month, with
    the medically needy standard."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    income: list[SsiIncomeFacts] = Field(min_length=1, max_length=6)
    family_size: int | None = Field(default=None, ge=1)
    renewal: bool = False
    resources: SsiResourceFacts
    expenses: list[MedicalExpense] = Field(default_factory=list)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _six_months(self) -> "MedicallyNeedyFacts":
        if len(self.income) not in (1, 6):
            raise ValueError("income for one month, or for each of the six")
        if self.resources.standard is not ResourceStandard.MEDICALLY_NEEDY:
            raise ValueError("resources are tested against the medically needy standard")
        return self


def _last_day(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


@rule(
    id="abd.medically_needy",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(a)(10)(C), 1902(a)(17); 42 CFR 435.301, 435.811, "
        "435.831; 210-RICR-40-05-2 sections 2.2 to 2.6",
        url="https://rules.sos.ri.gov/regulations/part/210-40-05-2",
    ),
    effective=date(2026, 1, 1),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={NOT_MET: "Medical expenses do not yet meet the spend-down"},
)
def medically_needy(ctx: RuleContext, facts: MedicallyNeedyFacts) -> Criterion:
    """Medically needy spend-down

    An elder or adult with a disability whose income is too high for Medicaid can still be
    covered by spending the difference on medical care. Over the six months from the month of
    application, income counted as SSI counts it, less six times the medically needy income
    limit, is the spend-down. Health insurance costs and medical bills the person owes or paid,
    from the six months, the three months before, or unpaid from earlier, are deducted, oldest
    first within each kind. Coverage begins on the day of the bill that meets the spend-down
    and lasts to the end of the six months. Resources must be within the medically needy limit.
    """
    begins = RelevantDate.RENEWAL_DATE if facts.renewal else RelevantDate.APPLICATION_DATE
    start = ctx.date(begins).replace(day=1)
    end = _last_day(add_months(start, 5))
    months = 6
    monthly = facts.income * months if len(facts.income) == 1 else facts.income
    applied = [ctx.apply(countable_income, m) for m in monthly]
    totals = [c.find("countable_income") for c in applied]
    found = [t for t in totals if t is not None]
    assert len(found) == months  # noqa: S101 (always established, maybe as missing)
    income = ctx.derive("period_income", lambda *v: sum(v, ZERO), *found)
    size = facts.family_size or len(facts.income[0].people)
    family = ctx.input("family_size", size, facts.source)
    mnil = medically_needy_limit(ctx, size)
    standard = ctx.derive("period_standard", lambda _: mnil * months, family)
    spend_down = ctx.derive("spend_down", lambda i, s: max(i - s, ZERO), income, standard)

    earliest = start if facts.renewal else add_months(start, -EARLIER_MONTHS)

    def counts(e: MedicalExpense) -> bool:
        if e.incurred_on > end:
            return False
        return e.incurred_on >= earliest or e.paid_on is None or e.paid_on >= start

    usable = [e for e in facts.expenses if counts(e)]
    usable.sort(key=lambda e: (ORDER.index(e.kind), e.incurred_on))
    amounts = [
        ctx.input(f"expense_{n}_{e.kind.value}", e.amount - e.used_before, e.source)
        for n, e in enumerate(usable, 1)
    ]
    expenses = ctx.derive("expenses_deducted", lambda *a: sum(a, ZERO), *amounts)
    met = ctx.compare(
        spend_down,
        "<=",
        expenses,
        label="Spend-down met by medical expenses",
        reason_fail=NOT_MET,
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
    resources = ctx.apply(countable_resources, facts.resources)
    coverage = [ctx.establish("Coverage", *steps)] if met.outcome is Outcome.PASS else []
    return ctx.all_of("Medically needy", *applied, resources, met, *coverage)
