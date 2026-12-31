"""Community medically needy coverage for children, pregnant people, parents and caretaker
relatives (#227; Social Security Act 1902(a)(10)(C); 42 CFR 435.301, 435.831; 210-RICR-40-05-2).

They are in Rhode Island's State plan as medically needy (RI-26-0001, Medically Needy Options for
Coverage) and in 210-RICR-40-05-2 section 2.1(A)(2) to (4), when their income is over the MAGI
limits. The budget period, the spend-down and the bills that meet it are those of
``abd.medically_needy``. What differs:

**Income, by two methods; the smaller spend-down counts** (decision of 2026-12-31). The sources
differ:

- The State's regulation: "All MN beneficiaries are subject to the SSI method" (210-RICR-40-00-3
  section 3.2.8(A)(3)(a)(1)), with the household rules of 210-RICR-40-05-1 section 1.11.
- The State plan: the AFDC method of July 1996, or SSI's where that is the program most closely
  related, and no MAGI-like method (RI-19-0002, Non-MAGI Methodologies A.2, E.1).
- Federal law names the AFDC method or MAGI for these groups (42 CFR 435.831(b)(1)), and lets a
  State use a less restrictive one if nobody loses by it (435.601(d)(3)).

The SSI method leaves out about half of wages; the AFDC method counts a larger family, which is
better for some who live on benefits. Taking the better of the two keeps to the federal test.

**The standard** is a share of the poverty level (2.3(A)), for the size of family each method
counts; the parameter gives the State plan's differing figure. Someone in more than one group has
the highest.

**No resource test:** the resource standard of the "MACC Group MN" is "Not Applicable" (210-RICR-
40-00-3 section 3.2.8(A)(5)). The State plan has one ($4,000 for one, $6,000 for two), and
210-RICR-40-05-1 section 1.11.7 still speaks of a child's. The first favors the applicant (decision
of 2026-12-31).

Bills of anyone in the family may be used, applying or not; coverage is for the applicant only
(RI DHS Manual 0336.05.10).

A child is under 19, as in the regulation's MAGI group; the State plan's group is under 18, with
"reasonable classifications" under 21 it doesn't name here. A pregnant person found eligible stays
eligible to the end of the postpartum period whatever their income becomes (42 CFR 435.170), which
this rule doesn't decide. The income of a noncitizen's sponsor isn't asked for or counted.
"""

from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.params import Citation
from app.rules import Criterion, InputUse, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import countable_income
from app.rules.programs.abd.spend_down import PERIOD_MONTHS, MedicalExpense, meet_spend_down
from app.rules.programs.family.income import (
    FamilyIncomeFacts,
    MonthMoney,
    family_countable_income,
)
from app.rules.programs.family.ssi_view import group_size, income_facts, student_exclusion
from app.rules.programs.family.unit import FamilyFacts, derive_unit
from app.rules.programs.magi.income import FamilySize, IncomeKind, poverty_guideline
from app.rules.programs.snap.certification import add_months

NOT_MET = "MN-FAMILY-SPENDDOWN-NOT-MET"
NO_GROUP = "MN-FAMILY-NO-GROUP"
ZERO = Decimal(0)


class FamilyMedicallyNeedyFacts(BaseModel):
    """The six-month budget period of an application. For a renewal (``renewal``), the application
    date is the day the renewal is asked for: the new period starts in its month.

    ``months``: the money of one month, the same anticipated for each of the six, or of each of
    the six in order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    family: FamilyFacts
    months: list[MonthMoney] = Field(min_length=1, max_length=PERIOD_MONTHS)
    renewal: bool = False
    expenses: list[MedicalExpense] = Field(default_factory=list)

    @model_validator(mode="after")
    def _six_months(self) -> Self:
        if len(self.months) not in (1, PERIOD_MONTHS):
            raise ValueError("money for one month, or for each of the six")
        lump = any(i.kind is IncomeKind.LUMP_SUM for m in self.months for i in m.income)
        if lump and len(self.months) == 1:
            raise ValueError("a lump sum needs each of the six months, with the one it came in")
        return self


def _total(ctx: RuleContext, name: str, applied: list[Criterion]) -> InputUse:
    found = [t for a in applied if (t := a.find("countable_income")) is not None]
    assert len(found) == PERIOD_MONTHS  # noqa: S101 (always established)
    return ctx.derive(name, lambda *v: sum(v, ZERO), *found)


@rule(
    id="family.medically_needy",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(a)(10)(C), 1902(a)(17); 42 CFR 435.301, 435.601(d), "
        "435.831; 210-RICR-40-05-2 sections 2.1 to 2.6; 210-RICR-40-00-3 section 3.2.8(A)(3), "
        "(5); 210-RICR-40-05-1 section 1.11; RI SPA RI-19-0002 and RI-26-0001",
        url="https://rules.sos.ri.gov/regulations/part/210-40-05-2",
    ),
    effective=date(2026, 1, 1),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={
        NOT_MET: "Medical expenses do not yet meet the family's spend-down",
        NO_GROUP: "Not a child, pregnant, or a parent or caretaker relative of a dependent child",
    },
)
def family_medically_needy(ctx: RuleContext, facts: FamilyMedicallyNeedyFacts) -> Criterion:
    """Medically needy spend-down for children, pregnant people and parents

    A child, a pregnant person, or a parent or caretaker relative whose income is too high for
    Medicaid can still be covered by spending the difference on medical care. Over the six months
    from the month of application, the family's income, less six times the limit for their group,
    is the spend-down. It is worked out by the SSI method and by the method of the former cash
    assistance program (AFDC), and the smaller one counts. Health insurance costs and medical bills
    the family owes or paid are deducted as for elders and adults with disabilities. Coverage
    begins on the day of the bill that meets the spend-down and lasts to the end of the six months.
    What the family owns makes no difference.
    """
    start = ctx.date(RelevantDate.APPLICATION_DATE).replace(day=1)
    monthly = facts.months * PERIOD_MONTHS if len(facts.months) == 1 else facts.months
    by_afdc = [
        ctx.apply(family_countable_income, FamilyIncomeFacts(family=facts.family, month=m))
        for m in monthly
    ]
    household = facts.family.household
    me = next(p for p in household.people if p.id == household.applicant)
    ages = ctx.parameter("magi.coverage.ages")
    unit = derive_unit(facts.family, ages)
    if isinstance(unit, list):  # an age is needed, as the income step says
        return ctx.all_of("Medically needy family", *by_afdc)

    age = ctx.input("applicant_age", me.age, household.source)
    pregnant = ctx.input("applicant_pregnant", me.expected_children > 0, household.source)
    cares = ctx.input("cares_for_dependent_child", unit.cares, household.source)
    fits = {
        "child": ctx.compare(age, "<", ages.number("child_under"), label="Under 19"),
        "pregnant": ctx.is_true(pregnant, label="Pregnant"),
        "parent_caretaker": ctx.is_true(cares, label="Parent or caretaker relative"),
    }
    in_group = ctx.any_of("In a medically needy family group", *fits.values(), reason_fail=NO_GROUP)
    groups = [g for g, fit in fits.items() if fit.outcome is Outcome.PASS]
    if not groups:
        return ctx.all_of("Medically needy family", *by_afdc, in_group)

    by_ssi: list[Criterion] = []
    used, year = ZERO, start.year
    for n, money in enumerate(monthly):
        month = add_months(start, n)
        if month.year != year:
            used, year = ZERO, month.year
        seen = income_facts(ctx, facts.family, money, ages, used)
        used += student_exclusion(ctx, seen)
        by_ssi.append(ctx.apply_in_month(month, countable_income, seen))

    ratios = ctx.parameter("family.medically_needy.income_standard_fpl_ratio")
    group = max(groups, key=ratios.number)
    ratio = ratios.number(group)
    guidelines: list[Criterion] = []
    spend_downs: dict[str, InputUse] = {}
    sizes = {"ssi": group_size(facts.family, ages), "afdc": unit.size}
    for method, applied in (("ssi", by_ssi), ("afdc", by_afdc)):
        guideline = ctx.apply(poverty_guideline, FamilySize(family_size=sizes[method]))
        annual = guideline.find("annual_fpl")
        assert annual is not None  # noqa: S101 (always established)
        income = _total(ctx, f"period_income_{method}", applied)
        standard = ctx.derive(
            f"period_standard_{method}", lambda a: a * ratio * PERIOD_MONTHS / 12, annual
        )
        spend_downs[method] = ctx.derive(
            f"spend_down_{method}", lambda i, s: max(i - s, ZERO), income, standard
        )
        guidelines.append(guideline)
    both = tuple(spend_downs.values())
    spend_down = ctx.derive("spend_down", min, *both)
    placed = ctx.establish(
        "Group and method",
        ctx.derive("medically_needy_group", lambda *_: group, age, pregnant, cares),
        *both,
        ctx.derive("method", lambda ssi, afdc: "ssi" if ssi <= afdc else "afdc", *both),
    )
    met, coverage = meet_spend_down(
        ctx, spend_down, facts.expenses, start, renewal=facts.renewal, reason_fail=NOT_MET
    )
    return ctx.all_of(
        "Medically needy family",
        *by_ssi,
        *by_afdc,
        in_group,
        *guidelines,
        placed,
        met,
        *coverage,
    )
