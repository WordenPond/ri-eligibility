"""The family of a medically needy child, pregnant person, parent or caretaker relative: whose
income counts by the AFDC method, and how many people the limit is for. (The SSI method has its
own answers: ``ssi_view``.)

**Who is counted for size** is the State's financial unit under the AFDC method (State plan
RI-19-0002, Non-MAGI Methodologies D.2; RI DHS Manual 0334.10.15): the applicant, their spouse and
the dependent children of either, at home; for a dependent child also their parents, a
stepparent, and their dependent brothers, sisters, stepbrothers and stepsisters; a dependent child
a caretaker relative looks after; and the children a pregnant member expects (0346.10, 0346.15).

**Whose money counts** is narrower: "the state does not include income and resources from anyone
other than the individual's spouse, and for individuals under age 21 ..., the individual's parent"
(State plan C.1; 42 CFR 435.602(a)), and a parent's only for someone who would have been a
dependent child under AFDC (C.1.b). The manual counted everyone in the unit, brothers, sisters
and stepparents included. The State plan is the later text and favors the applicant.
"""

from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.params import ParameterValue
from app.rules import InputUse, RuleContext
from app.rules.programs.magi.household import FamilyGraph, HouseholdFacts, Options, Ref


class StepRelationship(BaseModel):
    """``parent`` is the stepparent of ``child``. The household also lists them as parent and
    child, where natural, adopted and step are not told apart."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    parent: Ref
    child: Ref


class FamilyFacts(BaseModel):
    """The people around the applicant. Expected tax filing, which ``household`` can also hold,
    plays no part. ``cares_for``: children the applicant, or their spouse at home, looks after as
    a relative who isn't their parent. ``gets_ssi``: who gets SSI, whose money never counts by the
    AFDC method (45 CFR 233.20(a)(1)(ii)); they stay in its size, as the manual makes no exception.

    Only the SSI method uses the rest. ``also_applying``: others at home who apply as medically
    needy too. ``magi_eligible``: people at home found eligible for MAGI Medicaid."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    household: HouseholdFacts
    step_relationships: list[StepRelationship] = Field(default_factory=list)
    cares_for: list[Ref] = Field(default_factory=list)
    gets_ssi: list[Ref] = Field(default_factory=list)
    also_applying: list[Ref] = Field(default_factory=list)
    magi_eligible: list[Ref] = Field(default_factory=list)

    @model_validator(mode="after")
    def _known(self) -> Self:
        known = {p.id for p in self.household.people}
        named = {*self.cares_for, *self.gets_ssi, *self.also_applying, *self.magi_eligible}
        if unknown := sorted(named - known):
            raise ValueError(f"not among the people: {', '.join(unknown)}")
        parents = {(r.a, r.b) for r in self.household.relationships if r.kind == "parent"}
        if any((s.parent, s.child) not in parents for s in self.step_relationships):
            raise ValueError("a stepparent is also listed as a parent in the household")
        me = self.household.applicant
        if me in {*self.also_applying, *self.magi_eligible, *self.cares_for}:
            raise ValueError("the applicant is not one of the others at home")
        graph = relationships(self)
        if len(graph.spouse_at_home(me)) > 1 or len(own_parents(self, graph)) > 2:
            raise ValueError("at most one spouse and two parents, stepparents aside")
        return self


def relationships(facts: FamilyFacts) -> FamilyGraph:
    return FamilyGraph(facts.household, Options(19, 19, "one"))  # its tax options aren't used


def own_parents(facts: FamilyFacts, graph: FamilyGraph) -> set[str]:
    """The applicant's natural or adoptive parents at home."""
    me = facts.household.applicant
    step = {(s.parent, s.child) for s in facts.step_relationships}
    parents = graph.parents.get(me, set())
    return {p for p in parents if graph.together(me, p) and (p, me) not in step}


@dataclass(frozen=True)
class FamilyUnit:
    """``members`` make the size; the money of ``counted`` counts. ``children`` are the
    members who are dependent children. ``cares``: the applicant is a parent or caretaker
    relative of a dependent child at home, or their spouse at home is (42 CFR 435.110(b))."""

    members: frozenset[str]
    counted: frozenset[str]
    children: frozenset[str]
    cares: bool
    size: int


def derive_unit(facts: FamilyFacts, ages: ParameterValue) -> FamilyUnit | list[str]:
    """The unit, or the people whose age is needed first."""
    graph = relationships(facts)
    me = facts.household.applicant
    needed: set[str] = set()

    def dependent(p: str) -> bool:
        person = graph.people[p]
        if person.age is None:
            needed.add(p)
            return False
        student = person.full_time_student
        limit = "dependent_student_under" if student else "dependent_child_under"
        return person.age < ages.number(limit)

    def children_of(parents: set[str]) -> set[str]:
        found = {c for p in parents for c in graph.children(p) if graph.together(me, c)}
        return {c for c in found if c != me and dependent(c)}

    couple = {me} | graph.spouse_at_home(me)
    looked_after = {c for c in facts.cares_for if graph.together(me, c) and dependent(c)}
    own = children_of(couple) | looked_after
    members, counted = couple | own, set(couple)
    if dependent(me):
        parents = {p for p in graph.parents.get(me, set()) if graph.together(me, p)}
        counted |= own_parents(facts, graph)
        parents |= {s for p in parents for s in graph.spouse_at_home(p)}
        siblings = {s for s in graph.all_siblings(me) if graph.together(me, s) and dependent(s)}
        members |= parents | siblings | children_of(parents)
    if needed:
        return sorted(needed)
    return FamilyUnit(
        members=frozenset(members),
        counted=frozenset(counted - set(facts.gets_ssi)),
        children=frozenset(m for m in members if dependent(m)),
        cares=bool(own),
        size=sum(1 + graph.people[m].expected_children for m in members),
    )


def family_unit(ctx: RuleContext, facts: FamilyFacts) -> tuple[FamilyUnit | None, list[InputUse]]:
    """The unit, and what the explanation shows of it: missing until every age is known."""
    used = ctx.input("household_facts", facts.model_dump(mode="json"), facts.household.source)
    found = derive_unit(facts, ctx.parameter("magi.coverage.ages"))
    if isinstance(found, list):
        return None, [
            ctx.derive("family_size", lambda _: None, used),
            ctx.derive("facts_needed", lambda _: [f"age of {p}" for p in found], used),
        ]
    return found, [
        ctx.derive("household_members", lambda _: sorted(found.members), used),
        ctx.derive("family_size", lambda _: found.size, used),
        ctx.derive("money_counted_of", lambda _: sorted(found.counted), used),
    ]
