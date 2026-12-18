"""The MAGI household of one person (42 CFR 435.603(f)) and its family size (435.603(b)).

Each applicant has their own household, built from what people *expect* for the current tax
year: who will file, who will claim whom, who is married to or the parent of whom, and who
lives together. One family can therefore produce a different household for each member.

``derive_household`` is the plain logic, paragraph by paragraph; the ``magi.household`` rule
records its inputs, the state options it used and the result in the explanation trace.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, RuleError, rule

Ref = Annotated[str, StringConstraints(min_length=1, max_length=64)]
PregnancyCount = Literal["one", "two", "one_plus_expected"]
CITE = Citation(
    source="42 CFR 435.603(b), (f)",
    url="https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-C/part-435/subpart-G/section-435.603",
)


class Person(BaseModel):
    """What the household rules need to know about one person, for the current tax year."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Ref
    age: int | None = Field(default=None, ge=0, le=130)
    full_time_student: bool = False
    expected_children: int = Field(default=0, ge=0, le=8)  # more than 0 while pregnant
    expects_to_file: bool | None = None
    files_jointly_with: Ref | None = None
    expects_to_be_claimed_by: Ref | None = None
    claimed_by_non_custodial_parent: bool = False  # 435.603(f)(2)(iii), custody per (A)/(B)
    dependency_established: bool = True  # 435.603(f)(5), per 435.956(f)


class Relationship(BaseModel):
    """``parent``: ``a`` is the parent of ``b`` (natural, adopted or step). Others are mutual."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["spouse", "parent", "sibling"]
    a: Ref
    b: Ref


class HouseholdFacts(BaseModel):
    """The facts about everyone relevant to ``applicant``'s household."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    people: list[Person] = Field(min_length=1)
    relationships: list[Relationship] = Field(default_factory=list)
    living_together: list[list[Ref]] = Field(default_factory=list)  # groups who share a home
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [p.id for p in self.people]
        if len(set(ids)) != len(ids):
            raise ValueError("each person appears once")
        known = set(ids)
        refs = [self.applicant]
        refs += [
            r for p in self.people for r in (p.files_jointly_with, p.expects_to_be_claimed_by) if r
        ]
        refs += [r for rel in self.relationships for r in (rel.a, rel.b)]
        refs += [r for group in self.living_together for r in group]
        unknown = sorted(set(refs) - known)
        if unknown:
            raise ValueError(f"not among the people: {', '.join(unknown)}")
        if any(rel.a == rel.b for rel in self.relationships):
            raise ValueError("a relationship needs two different people")
        grouped = [r for group in self.living_together for r in group]
        if len(set(grouped)) != len(grouped):
            raise ValueError("a person lives in one home")
        for p in self.people:
            if p.expects_to_be_claimed_by == p.id or p.files_jointly_with == p.id:
                raise ValueError(f"{p.id} cannot claim or file jointly with themselves")
        return self


@dataclass(frozen=True)
class Options:
    """The State plan elections the household rules depend on."""

    child_age_limit: int  # 435.603(f)(3)(iv): 19
    student_age_limit: int  # 19, or 21 for full-time students if the State elected (B)
    pregnant_in_others: PregnancyCount  # 435.603(b), for other members' family size


@dataclass(frozen=True)
class Household:
    members: tuple[str, ...]
    family_size: int
    basis: str  # the paragraph that decided it


@dataclass(frozen=True)
class Missing:
    facts: tuple[str, ...]


class FamilyGraph:
    def __init__(self, facts: HouseholdFacts, options: Options) -> None:
        self.options = options
        self.people = {p.id: p for p in facts.people}
        self.home = {r: i for i, group in enumerate(facts.living_together) for r in group}
        self.spouses: dict[str, set[str]] = {}
        self.parents: dict[str, set[str]] = {}
        self.siblings: dict[str, set[str]] = {}
        for rel in facts.relationships:
            if rel.kind == "parent":
                self.parents.setdefault(rel.b, set()).add(rel.a)
            else:
                book = self.spouses if rel.kind == "spouse" else self.siblings
                book.setdefault(rel.a, set()).add(rel.b)
                book.setdefault(rel.b, set()).add(rel.a)
        self.missing: set[str] = set()

    def together(self, a: str, b: str) -> bool:
        return a in self.home and self.home.get(a) == self.home.get(b)

    def children(self, p: str) -> set[str]:
        return {c for c, ps in self.parents.items() if p in ps}

    def all_siblings(self, p: str) -> set[str]:
        """Natural, adopted, half or step siblings: recorded ones and anyone sharing a parent."""
        shared = {c for parent in self.parents.get(p, set()) for c in self.children(parent)}
        return (self.siblings.get(p, set()) | shared) - {p}

    def joint(self, a: str, b: str) -> bool:
        return self.people[a].files_jointly_with == b or self.people[b].files_jointly_with == a

    def under_limit(self, p: str) -> bool | None:
        person = self.people[p]
        if person.age is None:
            self.missing.add(f"age of {p}")
            return None
        limit = (
            self.options.student_age_limit
            if person.full_time_student
            else self.options.child_age_limit
        )
        return person.age < limit

    def claimant(self, p: str) -> str | None:
        """Who is expected to claim ``p``, if the claim can be established (435.603(f)(5))."""
        person = self.people[p]
        return person.expects_to_be_claimed_by if person.dependency_established else None

    # 435.603(f)(3): someone who neither files nor is claimed, or an (f)(2) exception.
    def non_filer(self, p: str) -> set[str]:
        members = {p} | self.spouse_at_home(p)
        for child in self.children(p):
            if self.together(p, child) and self.under_limit(child):
                members.add(child)
        if self.under_limit(p):
            members |= {q for q in self.parents.get(p, set()) if self.together(p, q)}
            for sibling in self.all_siblings(p):
                if self.together(p, sibling) and self.under_limit(sibling):
                    members.add(sibling)
        return members

    # 435.603(f)(1): a taxpayer not claimed by anyone, with the dependents they expect to claim.
    # On a joint return both spouses claim them, whichever of the two is named.
    def taxpayer(self, p: str) -> set[str]:
        filers = {p} | {s for s in self.people if s != p and self.joint(p, s)}
        members = {p}
        for q in self.people:
            claimer = self.people[q].expects_to_be_claimed_by
            if claimer not in filers or q in filers:
                continue
            # (f)(5): a claim that cannot be established counts only as (f)(3) would.
            if self.claimant(q) == claimer or q in self.non_filer(claimer):
                members.add(q)
        return members

    def exception(self, p: str, claimant: str) -> str | None:
        """Which (f)(2) exception sends ``p`` to the non-filer rules, if any."""
        is_spouse = claimant in self.spouses.get(p, set())
        is_child = claimant in self.parents.get(p, set())
        if not (is_spouse or is_child):
            return "435.603(f)(2)(i)"
        if not is_child:
            return None
        young = self.under_limit(p)
        if not young:
            return None
        # (ii): living with both parents, who will not file jointly with each other.
        home_parents = {q for q in self.parents.get(p, set()) if self.together(p, q)}
        if claimant in home_parents and any(
            not self.joint(claimant, other) for other in home_parents - {claimant}
        ):
            return "435.603(f)(2)(ii)"
        if self.people[p].claimed_by_non_custodial_parent:
            return "435.603(f)(2)(iii)"
        return None

    def household(self, p: str) -> tuple[set[str], str] | None:
        claimant = self.claimant(p)
        if claimant is not None:
            exception = self.exception(p, claimant)
            if exception:
                members, basis = self.non_filer(p), f"{exception}, so 435.603(f)(3)"
            else:
                # The claiming taxpayer's household, (f)(4) spouse included.
                own = self.taxpayer(claimant) | self.spouse_at_home(claimant)
                members, basis = own | {p}, "435.603(f)(2)"
        else:
            files = self.people[p].expects_to_file
            if files is None:
                self.missing.add(f"whether {p} expects to file taxes")
                return None
            members, basis = (
                (self.taxpayer(p), "435.603(f)(1)")
                if files
                else (self.non_filer(p), "435.603(f)(3)")
            )
        # 435.603(f)(4): a married couple living together are always in each other's household.
        return members | self.spouse_at_home(p), basis

    def spouse_at_home(self, p: str) -> set[str]:
        return {s for s in self.spouses.get(p, set()) if self.together(p, s)}

    def family_size(self, p: str, members: Iterable[str]) -> Decimal:
        size = Decimal(0)
        for q in members:
            expected = self.people[q].expected_children
            if not expected:
                size += 1
            elif q == p or self.options.pregnant_in_others == "one_plus_expected":
                size += 1 + expected
            else:
                size += 2 if self.options.pregnant_in_others == "two" else 1
        return size


def derive_household(facts: HouseholdFacts, options: Options) -> Household | Missing:
    graph = FamilyGraph(facts, options)
    found = graph.household(facts.applicant)
    if graph.missing or found is None:
        return Missing(tuple(sorted(graph.missing)))
    members, basis = found
    size = graph.family_size(facts.applicant, members)
    return Household(tuple(sorted(members)), int(size), basis)


@rule(
    id="magi.household",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=CITE,
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def magi_household(ctx: RuleContext, facts: HouseholdFacts) -> Criterion:
    """MAGI household and family size

    Builds the applicant's own household from expected tax filing, expected tax dependents,
    marriage, parents and children, siblings and who lives together, following 42 CFR
    435.603(f). Family size counts a pregnant woman as herself plus the children she expects;
    for other members of her household, the State's election applies (435.603(b)).
    """
    limits = ctx.parameter("magi.household.child_age_limit")
    counting = ctx.parameter("magi.household.pregnant_woman_in_others_household").text()
    if counting not in ("one", "two", "one_plus_expected"):
        raise RuleError(f"magi.household: unknown pregnancy counting {counting}")
    options = Options(
        child_age_limit=int(limits.number("under")),
        student_age_limit=int(limits.number("full_time_student_under")),
        pregnant_in_others=cast(PregnancyCount, counting),
    )
    used = ctx.input("household_facts", facts.model_dump(mode="json"), facts.source)
    result = derive_household(facts, options)
    if isinstance(result, Missing):
        missing = ctx.derive("facts_needed", lambda _: list(result.facts), used)
        household = ctx.derive("household_members", lambda _: None, used)
        return ctx.establish(
            "MAGI household", household, ctx.derive("family_size", lambda _: None, used), missing
        )
    return ctx.establish(
        "MAGI household",
        ctx.derive("household_members", lambda _: list(result.members), used),
        ctx.derive("family_size", lambda _: result.family_size, used),
        ctx.derive("household_basis", lambda _: result.basis, used),
    )
