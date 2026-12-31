"""The same family as the SSI method sees it (210-RICR-40-05-1 section 1.11; 210-RICR-40-00-3
section 3.2.8(A)(3)(a)(1): "All MN beneficiaries are subject to the SSI method").

**Whose income counts** (1.11.3, 1.11.5): the applicant's; part of that of a spouse at home; and,
for a child under 18, part of that of a natural or adoptive parent at home. Nobody's who gets SSI
(20 CFR 416.1160, 416.1161(a)(2)). ``abd.countable_income`` does the counting.

**The group the limit is for** (1.11.2): the applicant, a spouse at home, and each dependent child
under 19 at home who doesn't get SSI, isn't applying (a parent and child who both apply are two
groups, 1.11.2(A)(4)) and isn't eligible for MAGI Medicaid. A child who applies is a group of one.
The regulation doesn't say whether the children a pregnant person expects are in it. They are
counted, as they are for the MAGI limit that is her limit here; it favors the applicant.
"""

from decimal import ROUND_DOWN, Decimal

from app.params import ParameterValue
from app.rules import RuleContext
from app.rules.programs.abd.income import (
    IneligibleChild,
    SsiIncomeFacts,
    SsiIncomeItem,
    SsiPersonFacts,
)
from app.rules.programs.family.income import FamilyIncomeItem, MonthMoney
from app.rules.programs.family.unit import FamilyFacts, own_parents, relationships
from app.rules.programs.magi.income import IncomeKind, as_reported

CENT = Decimal("0.01")
ZERO = Decimal(0)


def _young(facts: FamilyFacts, ages: ParameterValue) -> set[str]:
    limit = ages.number("child_under")
    return {p.id for p in facts.household.people if p.age is not None and p.age < limit}


def group_size(facts: FamilyFacts, ages: ParameterValue) -> int:
    graph, me = relationships(facts), facts.household.applicant
    spouse = graph.spouse_at_home(me)
    parents = {me} | spouse
    children = {c for p in parents for c in graph.children(p)} | set(facts.cares_for)
    children = {c for c in children & _young(facts, ages) if graph.together(me, c)}
    children -= {*facts.gets_ssi, *facts.also_applying}
    others = (spouse | children) - set(facts.magi_eligible)
    return 1 + len(others) + graph.people[me].expected_children


def _childs_income(
    ctx: RuleContext, child: str, monthly: list[tuple[FamilyIncomeItem, Decimal]], *, student: bool
) -> Decimal:
    """The income of a child who isn't applying, which lowers the allowance for them (20 CFR
    416.1161(c), 416.1163(b)(2)): less a student's exclusion, and nothing based on need."""
    treatment = ctx.parameter("abd.income.treatment")
    earned = other = ZERO
    for item, amount in monthly:
        how = treatment.text(item.kind.value)
        if item.person != child or how in ("excluded", "based_on_need") or item.based_on_need:
            continue
        if how == "earned":
            earned += amount
        elif item.received_this_month:
            other += amount
    if student:
        most = ctx.parameter("abd.income.student_exclusion").number("monthly")
        earned = max(earned - most, ZERO)
    return earned + other


def student_exclusion(ctx: RuleContext, facts: SsiIncomeFacts) -> Decimal:
    """What the month takes of the student exclusion's yearly amount (20 CFR 416.1112(c)(3)), by the
    figures of the application date. What earlier months of the year took isn't known: none."""
    about = facts.person_facts[0]
    if not about.regularly_attending_school:
        return ZERO
    treatment = ctx.parameter("abd.income.treatment")
    most = ctx.parameter("abd.income.student_exclusion")
    mine = [i for i in facts.income if i.person == about.person]
    earned = [i.monthly_amount for i in mine if treatment.text(i.kind.value) == "earned"]
    left = most.number("yearly") - about.student_exclusion_used_this_year
    return min(sum(earned, ZERO), most.number("monthly"), left)


def income_facts(
    ctx: RuleContext,
    facts: FamilyFacts,
    month: MonthMoney,
    ages: ParameterValue,
    student_exclusion_used: Decimal,
) -> SsiIncomeFacts:
    """The month as ``abd.countable_income`` takes it. Amounts made monthly are rounded down to
    the cent, which favors the applicant."""
    graph, me = relationships(facts), facts.household.applicant
    person = graph.people[me]
    assert person.age is not None  # noqa: S101 (the caller asks for ages first)
    on_ssi = set(facts.gets_ssi)
    monthly = [
        (item, as_reported(ctx, item)[1].quantize(CENT, rounding=ROUND_DOWN))
        for item in month.income
    ]

    spouse = graph.spouse_at_home(me) - on_ssi
    applying = spouse & set(facts.also_applying)
    deeming_spouse = spouse - applying
    minor = person.age < ages.number("dependent_child_under")  # 1.11.5(D): under 18
    single = not graph.spouses.get(me)  # a married person is no child: 20 CFR 416.1856
    parents = own_parents(facts, graph) - on_ssi if minor and single else set()
    around = {c for p in {me} | spouse for c in graph.children(p)}
    sharing = 1
    if parents:
        around = graph.all_siblings(me) | {c for p in parents for c in graph.children(p)}
    at_home = {c for c in around & _young(facts, ages) if c != me and graph.together(me, c)}
    if parents:
        sharing += len(at_home & set(facts.also_applying))
        at_home -= set(facts.also_applying)
    deemors = deeming_spouse | parents

    payers = {me, *applying, *deemors}
    on_ri_works = {i.person for i in month.income if i.kind is IncomeKind.TANF}
    return SsiIncomeFacts(
        people=[me, *sorted(applying)],
        income=[
            SsiIncomeItem(
                person=item.person,
                kind=item.kind,
                monthly_amount=amount,
                received_this_month=item.received_this_month,
                based_on_need=item.based_on_need,
                source=item.source,
                verification=item.verification,
            )
            for item, amount in monthly
            if item.person in payers
        ],
        person_facts=[
            SsiPersonFacts(
                person=me,
                age=person.age,
                regularly_attending_school=person.full_time_student,
                child=single and (minor or person.full_time_student),
                student_exclusion_used_this_year=student_exclusion_used,
            )
        ],
        ineligible_spouse=next(iter(deeming_spouse), None),
        ineligible_parents=sorted(parents),
        ineligible_children=[
            IneligibleChild(
                person=c,
                own_income=_childs_income(
                    ctx, c, monthly, student=graph.people[c].full_time_student
                ),
                ssi_or_ri_works=c in on_ssi or c in on_ri_works,
            )
            for c in sorted(at_home)
        ]
        if deemors
        else [],
        deemor_support_paid=month.support_paid if deemors else ZERO,
        children_sharing_deemed_income=sharing,
    )
