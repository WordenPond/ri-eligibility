"""Income eligibility for Medicaid long-term services and supports (210-RICR-50-00-1 section 1.9;
210-RICR-50-00-2).

Income is counted by the SSI method, the applicant's own: a community spouse's income is not
deemed (Social Security Act 1924(b)(1)). Two ways in:

- **Special income** (1902(a)(10)(A)(ii)(V); 42 CFR 435.236): countable income at or below 300%
  of the SSI rate for one person, in an institution or at home.
- **Medically needy** in a health institution (50-00-2 section 2.5): countable income above that,
  less the medically needy income limit, at or below the projected private-pay cost of the
  level of care. What is left over is a spend-down, met by allowable medical expenses incurred
  or projected in the month (2.5(B)(3), 2.6). 50-00-1 section 1.9(B)(5) says "below" the cost
  and 50-00-2 section 2.5(A) "at or below"; "at or below" is used because it favors the person.

Someone at home with income over 300% of the SSI rate is assessed for community medically
needy coverage instead (#39).
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, countable_income
from app.rules.programs.ltss.transfers import INSTITUTIONS, CareSetting

INCOME_OVER = "LTSS-INCOME-OVER"
ZERO = Decimal(0)


class LtssIncomeFacts(BaseModel):
    """The applicant's own income in the month, and ``medical_expenses``: allowable medical
    expenses incurred or projected in the month that are not covered by a third party, for a
    spend-down (50-00-2 section 2.6)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    setting: CareSetting
    income: SsiIncomeFacts
    medical_expenses: Decimal | None = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _own_income(self) -> "LtssIncomeFacts":
        if len(self.income.people) != 1 or self.income.deemors:
            raise ValueError("LTSS counts the applicant's own income, without deeming")
        return self


def medically_needy_limit(ctx: RuleContext, size: int) -> Decimal:
    """The medically needy income limit for a family of ``size`` (210-RICR-40-00-3 3.2.8(A)(8))."""
    table = ctx.parameter("abd.income.medically_needy_limit")
    if size <= 10:
        return table.number(f"size_{size}")
    return table.number("size_10") + table.number("each_additional") * (size - 10)


@rule(
    id="ltss.income",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(a)(10)(A)(ii)(V); 42 CFR 435.236, 435.831; "
        "210-RICR-50-00-1 section 1.9; 210-RICR-50-00-2 sections 2.5 to 2.7",
        url="https://rules.sos.ri.gov/regulations/part/210-50-00-2",
    ),
    effective=date(2026, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={INCOME_OVER: "Income is over the limit for long-term services and supports"},
)
def ltss_income(ctx: RuleContext, facts: LtssIncomeFacts) -> Criterion:
    """Income for long-term services and supports

    Countable income, counted as SSI counts it, at or below three times the SSI rate for one
    person qualifies, at home or in an institution. In a nursing facility or another health
    institution, higher income still qualifies when, less the medically needy income limit, it
    is no more than the private-pay cost of that care; any income left over has to be spent on
    medical expenses first.
    """
    income = ctx.apply(countable_income, facts.income)
    total = income.find("countable_income")
    assert total is not None  # noqa: S101 (always established, maybe as missing)
    fbr = ctx.parameter("abd.income.federal_benefit_rate").number("individual")
    multiple = ctx.parameter("ltss.special_income_limit_fbr").number()
    cap = ctx.derive("special_income_limit", lambda: fbr * multiple)
    special = ctx.compare(
        total,
        "<=",
        cap,
        label=f"Income at or below {(multiple * 100).normalize():f}% of the SSI rate",
        reason_fail=INCOME_OVER,
    )
    if facts.setting not in INSTITUTIONS:
        return ctx.all_of("Income for long-term services and supports", income, special)
    cost = ctx.parameter("ltss.private_pay_cost").number(facts.setting.value)
    mnil = medically_needy_limit(ctx, 1)
    said = facts.medical_expenses
    expenses: InputUse | Decimal | None = (
        None if said is None else ctx.input("medical_expenses", said, facts.source)
    )
    spend_down = ctx.derive("spend_down", lambda t: max(t - mnil - cost, ZERO), total)
    if expenses is None:  # not said yet: it matters only to someone with income left to spend
        expenses = (
            ZERO
            if spend_down.value == ZERO
            else ctx.input("medical_expenses", None, facts.source)
        )
    needy = ctx.compare(
        spend_down,
        "<=",
        expenses,
        label="Income less the medically needy limit and the private-pay cost of care, if any, "
        "met by medical expenses",
        reason_fail=INCOME_OVER,
    )
    either = ctx.any_of(
        "Special income or medically needy", special, needy, reason_fail=INCOME_OVER
    )
    return ctx.all_of("Income for long-term services and supports", income, either)
