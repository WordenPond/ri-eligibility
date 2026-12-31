"""A month's countable income of a medically needy family by the AFDC method of July 16, 1996.

Rhode Island's State plan applies "the financial methodologies of either the SSI program or the
AFDC program in effect as of July 16, 1996 (whichever is most closely related)" to children,
pregnant people and caretaker relatives, and answers No to using MAGI-like methods (RI-19-0002,
Non-MAGI Methodologies A.2, E.1). Federal law names the AFDC method or MAGI for these groups
(42 CFR 435.831(b)(1)), or a method no one loses by (435.601(d)). The State's regulation uses the
SSI method: ``family.medically_needy`` works out both.

The 1996 AFDC State plan isn't published. Its method is taken from the last manual that states it,
RI DHS Manual sections 0326 to 0348 (to 01/2002), which 0334.05 puts in this order: leave out
excluded income; take the work expense from each worker's earnings; then the cost of care; then
the child support disregard. A dependent child's earnings don't count at all (0330.30).
"""

from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.family.unit import FamilyFacts, family_unit
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeItem, IncomeKind, as_reported

ZERO = Decimal(0)
PLAN = (
    "https://www.medicaid.gov/sites/default/files/State-resource-center/"
    "Medicaid-State-Plan-Amendments/Downloads/RI/RI-19-002.pdf"
)


class DependentCare(BaseModel):
    """What is paid a month for the care of a child, or an adult who can't care for themselves,
    so that someone can work. Care given by someone in the same home doesn't count (0330.30)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    monthly_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    provider_lives_with_them: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


# Kinds the SSI method counts by whether the payment is based on need.
NEEDS_BASIS = frozenset({IncomeKind.VETERANS_BENEFITS, IncomeKind.OTHER_UNTAXED})


class FamilyIncomeItem(IncomeItem):
    """``based_on_need``: for a veterans' benefit or other untaxed payment, such as a VA pension
    (based on need) or compensation (not)."""

    based_on_need: bool | None = None

    @model_validator(mode="after")
    def _basis_said(self) -> Self:
        if (self.kind in NEEDS_BASIS) != (self.based_on_need is not None):
            raise ValueError("based_on_need goes with the kinds it decides, and only with them")
        return self


class MonthMoney(BaseModel):
    """One month's income, and what the family pays for care in it. ``support_paid``: the
    court-ordered support the applicant's spouse or parents pay for a child living elsewhere,
    which only the SSI method leaves out."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    income: list[FamilyIncomeItem] = Field(default_factory=list)
    dependent_care: list[DependentCare] = Field(default_factory=list)
    support_paid: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)

    @model_validator(mode="after")
    def _settled(self) -> Self:
        if any(i.kind is IncomeKind.IN_KIND for i in self.income):
            raise ValueError("goods or services instead of money can't be counted yet")
        cared_for = [c.person for c in self.dependent_care]
        if len(set(cared_for)) != len(cared_for):
            raise ValueError("one cost of care for each person")
        return self


class FamilyIncomeFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    family: FamilyFacts
    month: MonthMoney

    @model_validator(mode="after")
    def _known_people(self) -> Self:
        known = {p.id for p in self.family.household.people}
        named = {i.person for i in self.month.income}
        named |= {c.person for c in self.month.dependent_care}
        if unknown := sorted(named - known):
            raise ValueError(f"not among the people: {', '.join(unknown)}")
        on_ssi = {i.person for i in self.month.income if i.kind is IncomeKind.SSI}
        if on_ssi - set(self.family.gets_ssi):
            raise ValueError("someone with SSI is listed in gets_ssi")
        return self


@rule(
    id="family.countable_income",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.601, 435.602, 435.831(b)(1); RI SPA RI-19-0002, Non-MAGI "
        "Methodologies A.2, C, D.2, E.1; RI DHS Manual sections 0330.20 to 0330.35, 0334",
        url=PLAN,
    ),
    effective=date(2026, 1, 1),
    relevant_date=RelevantDate.APPLICATION_DATE,
)
def family_countable_income(ctx: RuleContext, facts: FamilyIncomeFacts) -> Criterion:
    """Family income by the AFDC method

    A month's income of a child, pregnant person, parent or caretaker relative who may be
    medically needy, counted as the former cash assistance program (AFDC) did in July 1996. Only
    the applicant's own income counts, with their spouse's and, for a dependent child, their
    parents'. A dependent child's earnings don't count. A work expense is taken from the earnings
    of each person who works, then what the family pays for care so that someone can work, up to
    a limit for each person cared for, then part of any child support.
    """
    unit, shown = family_unit(ctx, facts.family)
    if unit is None:
        missing = ctx.derive("countable_income", lambda _: None, shown[0])
        return ctx.establish("Family income", *shown, missing)
    treatment = ctx.parameter("family.income.treatment")
    amounts = ctx.parameter("family.income.disregards")
    youngest = ctx.parameter("family.income.youngest_child_age").number()

    earned: dict[str, Decimal] = {}
    unearned = support = ZERO
    used: list[InputUse] = [shown[1]]
    for n, item in enumerate(facts.month.income):
        if item.person not in unit.counted:
            continue
        said, monthly = as_reported(ctx, item)
        used.append(
            ctx.input(
                f"income[{n}]",
                said,
                item.source,
                verification=item.verification,
                verify=item.verification is not None,
            )
        )
        how = treatment.text(item.kind.value)
        if how == "excluded" or not item.received_this_month:
            continue
        if how == "earned":
            if item.person not in unit.children:
                earned[item.person] = earned.get(item.person, ZERO) + monthly
        elif how == "child_support":
            support += monthly
        else:
            unearned += monthly

    people = {p.id: p for p in facts.family.household.people}
    care = ZERO
    for n, cost in enumerate(facts.month.dependent_care):
        used.append(ctx.input(f"dependent_care[{n}]", cost.model_dump(mode="json"), cost.source))
        if cost.provider_lives_with_them or cost.person not in unit.members:
            continue
        age = people[cost.person].age
        young = age is not None and age < youngest
        limit = amounts.number("dependent_care_youngest" if young else "dependent_care")
        care += min(cost.monthly_amount, limit)

    work = amounts.number("work_expense")
    after_work = sum((max(e - work, ZERO) for e in earned.values()), ZERO)
    care = care if any(earned.values()) else ZERO  # an earned income disregard (0330.30)
    support_out = min(support, amounts.number("child_support"))
    total = max(after_work + unearned + support - care - support_out, ZERO)
    return ctx.establish(
        "Family income",
        *shown,
        ctx.derive("earned_after_work_expense", lambda *_: after_work, *used),
        ctx.derive("other_income", lambda *_: unearned + support, *used),
        ctx.derive("dependent_care_deducted", lambda *_: care, *used),
        ctx.derive("child_support_disregarded", lambda *_: support_out, *used),
        ctx.derive("countable_income", lambda *_: total, *used),
    )
