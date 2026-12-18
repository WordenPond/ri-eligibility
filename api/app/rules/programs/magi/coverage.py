"""Rhode Island MAGI coverage groups (210-RICR-30-00-1 section 1.6; 42 CFR 435.603(d)(4)).

Tests the applicant against each MACC group: what defines it (age, pregnancy, caring for a
dependent child, Medicare) and its income threshold. The 5% disregard is added only for the
group with the highest income standard the person could qualify under. A person who
qualifies in more than one group is placed in a mandatory group before an optional one,
because the adult group is for people "not otherwise eligible for and enrolled for mandatory
coverage" (435.119(b)(4)).
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, InputUse, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import FamilyGraph, Options
from app.rules.programs.magi.income import HouseholdIncomeFacts, magi_household_income
from app.rules.programs.magi.tax_household import magi_tax_household_income

RICR = "https://rules.sos.ri.gov/regulations/part/210-30-00-1"

# Placement order: the mandatory groups (435.118 children, 435.116 pregnant women, 435.110
# parents and caretaker relatives) before the optional ones; the adult group last (435.119(b)(4)).
GROUPS = ("child", "pregnant", "parent_caretaker_1931", "other_parent_caretaker", "expansion_adult")
LABELS = {
    "child": "Children under 19",
    "pregnant": "Pregnant people",
    "parent_caretaker_1931": "Section 1931 parents and caretaker relatives",
    "other_parent_caretaker": "Other parents and caretaker relatives",
    "expansion_adult": "ACA expansion adults",
}
NO_GROUP = "MAGI-NO-GROUP"
INCOME_OVER = "MAGI-INCOME-OVER"


class CoverageFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    income: HouseholdIncomeFacts
    medicare: bool | None = None  # entitled to or enrolled for Medicare Part A or B
    # Not a parent, but an adult living with a dependent child who has assumed primary
    # responsibility for them (210-RICR-30-00-5.3 "caretaker relative").
    caretaker_relative: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def _cares_for_dependent_child(
    graph: FamilyGraph, person: str, under: Decimal, student_under: Decimal
) -> bool | None:
    """Whether ``person`` is a parent of a dependent child living with them; ``None`` when a
    child's age is unknown and no other child decides it."""
    answers: list[bool | None] = []
    for child in sorted(graph.children(person)):
        if not graph.together(person, child):
            continue
        kid = graph.people[child]
        limit = student_under if kid.full_time_student else under
        answers.append(None if kid.age is None else kid.age < limit)
    if True in answers:
        return True
    return None if None in answers else False


@rule(
    id="magi.coverage_group",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="210-RICR-30-00-1 section 1.6 (from 06/07/2018; before then Medicaid Code of "
        "Administrative Rules section 1301); 42 CFR 435.110, 435.116, 435.118, 435.119, "
        "435.603(d)(4)",
        url=RICR,
    ),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        NO_GROUP: "Not in any MAGI coverage group: not a child, pregnant, caring for a "
        "dependent child, or an adult 19 to 64 without Medicare",
        INCOME_OVER: "Household income is over the limit of every MAGI coverage group the "
        "person is in",
    },
)
def magi_coverage_group(ctx: RuleContext, facts: CoverageFacts) -> Criterion:
    """MAGI coverage group

    Finds the Rhode Island MAGI coverage groups the applicant belongs to (children under 19,
    pregnant people, parents and caretaker relatives, and adults 19 to 64 without Medicare) and
    compares household income with each group's limit. The 5% disregard is added only to the
    group with the highest limit the applicant could qualify under. Someone who qualifies in
    more than one group is placed in a children's, pregnancy or parent group before the adult
    group. Children are granted 12 months of continuous eligibility.
    """
    income = ctx.apply(magi_household_income, facts.income)
    total = income.find("household_income")
    if total is None or total.missing:
        return ctx.all_of("MAGI coverage group", income)
    annual = income.find("annual_fpl")
    assert annual is not None  # noqa: S101 (established with the income)
    ages = ctx.parameter("magi.coverage.ages")
    standards = ctx.parameter("magi.coverage.income_standard_fpl_ratio")
    disregard = ctx.parameter("magi.income_disregard_pct_fpl").number()

    household = facts.income.household
    me = next(p for p in household.people if p.id == household.applicant)
    graph = FamilyGraph(household, Options(19, 19, "one"))  # relationships only
    under, student = ages.number("dependent_child_under"), ages.number("dependent_student_under")
    # 435.110(b): a parent or caretaker relative, or their spouse living with them.
    carers = [
        me.id,
        *sorted(s for s in graph.spouses.get(me.id, set()) if graph.together(me.id, s)),
    ]
    answers = [_cares_for_dependent_child(graph, p, under, student) for p in carers]
    parent: bool | None = (
        True if facts.caretaker_relative or True in answers else None if None in answers else False
    )

    age = ctx.input("applicant_age", me.age, household.source)
    pregnant = ctx.input("applicant_pregnant", me.expected_children > 0, household.source)
    cares = ctx.input("cares_for_dependent_child", parent, facts.source)
    medicare = ctx.input("medicare", facts.medicare, facts.source)
    no_medicare = ctx.derive("no_medicare", lambda m: not m, medicare)
    not_pregnant = ctx.derive("not_pregnant", lambda p: not p, pregnant)
    fits = {
        "child": ctx.compare(age, "<", ages.number("child_under"), label="Under 19"),
        "pregnant": ctx.is_true(pregnant, label="Pregnant"),
        "parent_caretaker_1931": ctx.is_true(cares, label="Parent or caretaker relative"),
        "other_parent_caretaker": ctx.is_true(cares, label="Parent or caretaker relative"),
        "expansion_adult": ctx.all_of(
            "Adult 19 to 64, not pregnant, without Medicare",
            ctx.compare(age, ">=", ages.number("adult_from"), label="19 or older"),
            ctx.compare(age, "<", ages.number("adult_under"), label="Under 65"),
            ctx.is_true(not_pregnant, label="Not pregnant"),
            ctx.is_true(no_medicare, label="Not entitled to or enrolled for Medicare"),
        ),
    }
    possible = [g for g in GROUPS if fits[g].outcome is not Outcome.FAIL]
    highest = max((standards.number(g) for g in possible), default=None)
    groups: dict[str, Criterion] = {}
    tests: dict[str, Criterion] = {}
    for g in GROUPS:
        ratio = standards.number(g) + (disregard if standards.number(g) == highest else 0)
        limit = ctx.derive(f"{g}_income_limit", lambda a, r=ratio: a * r / 12, annual)
        test = ctx.compare(
            total, "<=", limit, label=f"Income at or below {(ratio * 100).normalize():f}% FPL"
        )
        groups[g], tests[g] = ctx.all_of(LABELS[g], fits[g], test), test
    # 435.603(i): financially ineligible in every group the person could be in, so try the
    # income of their tax family (26 CFR 1.36B-1(e)); below 100% FPL, it decides instead.
    fallback = None
    if possible and all(tests[g].outcome is Outcome.FAIL for g in possible):
        fallback = ctx.apply(magi_tax_household_income, facts.income)
        if fallback.outcome is not Outcome.FAIL:
            groups = {g: ctx.all_of(LABELS[g], fits[g], fallback) for g in GROUPS}
    reason = NO_GROUP if not possible else INCOME_OVER
    decided = ctx.any_of("In a MAGI coverage group", *groups.values(), reason_fail=reason)
    if decided.outcome is Outcome.FAIL:
        considered = () if fallback is None else (fallback,)
        return ctx.all_of("MAGI coverage group", income, decided, *considered)

    # Placed in the first group that qualifies, unless an earlier group is still undecided.
    first = next(g for g in GROUPS if groups[g].outcome is not Outcome.FAIL)  # one did not fail
    placed = None if groups[first].outcome is Outcome.UNKNOWN else first
    eligible = [
        g for g in GROUPS if groups[g].outcome in (Outcome.PASS, Outcome.PENDING_VERIFICATION)
    ]
    sources = (total, annual)  # the characteristics are in the explanation above
    values: list[InputUse] = [
        ctx.derive("coverage_group", lambda *_: placed, *sources),
        ctx.derive("eligible_groups", lambda *_: eligible, *sources),
    ]
    if placed is not None:
        standard = standards.number(placed)
        over = fallback is None and Decimal(total.value) * 12 > Decimal(annual.value) * standard
        values.append(ctx.derive("disregard_applied", lambda *_: over, *sources))
    values.append(ctx.derive("tax_family_fallback", lambda *_: fallback is not None, *sources))
    if placed == "child":
        months = ctx.parameter("magi.coverage.child_continuous_eligibility_months").number()
        values.append(ctx.derive("continuous_eligibility_months", lambda *_: int(months), *sources))
    return ctx.all_of("MAGI coverage group", income, decided, ctx.establish("Placement", *values))
