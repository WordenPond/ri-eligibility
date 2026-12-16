"""SNAP household composition (7 CFR 273.1; 273.11(c), (d); 218-RICR-20-00-1.2).

A SNAP household is the people in one home who customarily purchase food and prepare meals
together (273.1(a)), joined whatever they do by the mandatory combinations of 273.1(b)(1):
spouses, a person under 22 and their parent, and a child under 18 and the adult with parental
control. Boarders, foster individuals, roomers, live-in attendants, residents of the exempt
institutions and elderly people unable to prepare meals are handled as 273.1(b)(2)-(7) say.
Residents of any other institution are in nobody's household ((b)(7)(vi); RICR 1.2.8(A)).

Ineligible people stay in the household for budgeting but not in its size (273.11(c)); how much
of their income counts depends on why they are ineligible, and is recorded as each member's
role for the income rules. Ineligible students are not members at all (273.11(d)).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import Ref

CITE = Citation(
    source="7 CFR 273.1; 7 CFR 273.11(c), (d); 218-RICR-20-00-1 section 1.2",
    url="https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-A/section-273.1",
)
RESIDENCE = "SNAP-HH-RESIDENCE"
BOARDER = "SNAP-HH-BOARDER"
NO_ELIGIBLE = "SNAP-HH-NO-ELIGIBLE-MEMBER"


class Arrangement(StrEnum):
    NONE = "none"
    BOARDER = "boarder"  # pays for meals, or meals and lodging (273.1(b)(3)(ii))
    FOSTER = "foster"  # placed by a foster care program; treated as a boarder (b)(4)
    ROOMER = "roomer"  # pays for lodging only (b)(5)
    LIVE_IN_ATTENDANT = "live_in_attendant"  # (b)(6)
    COMMERCIAL_BOARDING_HOUSE = "commercial_boarding_house"  # (b)(3)(i): not eligible


# Who lives in the home on terms of their own, and so may be apart from the people there.
APART = frozenset(
    {
        Arrangement.BOARDER,
        Arrangement.FOSTER,
        Arrangement.ROOMER,
        Arrangement.LIVE_IN_ATTENDANT,
    }
)
# Who can take part only with the household providing the board, if it asks for that ((b)(3), (4)).
BOARDERS = frozenset({Arrangement.BOARDER, Arrangement.FOSTER})


class Institution(StrEnum):
    NONE = "none"
    INSTITUTION = "institution"  # provides over half of three meals a day: not eligible
    ELDERLY_HOUSING = "elderly_housing"  # (b)(7)(vi)(A)-(E): may participate, separately
    TREATMENT_CENTER = "treatment_center"
    DISABLED_GROUP_LIVING = "disabled_group_living"
    BATTERED_WOMEN_SHELTER = "battered_women_shelter"
    HOMELESS_SHELTER = "homeless_shelter"
    EXEMPT_FACILITY = "exempt_facility"  # one of those, without saying which


class Ineligibility(StrEnum):
    """Why a person cannot participate (273.1(b)(7)); 273.11 says how they are budgeted."""

    NONCITIZEN = "noncitizen"
    STUDENT = "student"
    WORK_REQUIREMENT = "work_requirement"
    WORKFARE = "workfare"
    INTENTIONAL_PROGRAM_VIOLATION = "intentional_program_violation"
    DRUG_FELONY = "drug_felony"
    FLEEING_FELON = "fleeing_felon"
    FELONY_NOT_IN_COMPLIANCE = "felony_not_in_compliance"  # 273.11(s)
    NO_SSN = "no_ssn"
    ABAWD_TIME_LIMIT = "abawd_time_limit"
    CHILD_SUPPORT = "child_support"
    OTHER_PROGRAM = "other_program"  # 273.11(k), at State option
    ELSEWHERE = "elsewhere"  # takes part in another household this month (273.3(a))


# 273.11(c)(1): everything counts. (c)(2): all but the person's pro rata share of income.
# 273.11(d): not a household member; nothing counts. (c)(3) noncitizens: a State option.
ROLES: dict[Ineligibility, str] = {
    Ineligibility.WORK_REQUIREMENT: "excluded_full",
    Ineligibility.WORKFARE: "excluded_full",
    Ineligibility.INTENTIONAL_PROGRAM_VIOLATION: "excluded_full",
    Ineligibility.DRUG_FELONY: "excluded_full",
    Ineligibility.FLEEING_FELON: "excluded_full",
    Ineligibility.FELONY_NOT_IN_COMPLIANCE: "excluded_full",
    Ineligibility.NO_SSN: "excluded_prorate",
    Ineligibility.ABAWD_TIME_LIMIT: "excluded_prorate",
    Ineligibility.CHILD_SUPPORT: "excluded_prorate",
    Ineligibility.OTHER_PROGRAM: "excluded_prorate",
    Ineligibility.STUDENT: "nonmember",
    # Nothing of theirs counts here while it counts in the household they take part in (#182).
    Ineligibility.ELSEWHERE: "nonmember",
}


class SnapPerson(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Ref
    age: int | None = Field(default=None, ge=0, le=130)
    arrangement: Arrangement | None = Arrangement.NONE  # None: nobody has asked
    # Boarders: whether they pay a reasonable amount for board (273.1(b)(3)(ii)(A), (B)).
    pays_reasonable_board: bool | None = None
    # Boarders and foster individuals: whether the household asks to include them. None: nobody
    # has asked it, so there is no such request yet.
    included_at_household_request: bool | None = None
    institution: Institution | None = Institution.NONE  # None: nobody has asked
    ineligibility: Ineligibility | None = None
    # 273.1(b)(2): 60 or older and unable to purchase and prepare meals because of a permanent
    # disability; separate household status asked for.
    unable_to_prepare_meals: bool = False
    separate_household_requested: bool = False


class SnapRelationship(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # parent: a is the natural, adoptive or step parent of b; parental_control: a has parental
    # control of b (b financially or otherwise dependent on a, 273.1(b)(1)(iii)).
    kind: Literal["spouse", "parent", "parental_control"]
    a: Ref
    b: Ref


class SnapHouseholdFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    people: list[SnapPerson] = Field(min_length=1)
    relationships: list[SnapRelationship] = Field(default_factory=list)
    living_together: list[list[Ref]] = Field(default_factory=list)  # one list per home
    purchase_and_prepare_together: list[list[Ref]] = Field(default_factory=list)
    # For an elderly or disabled person asking to be separate: the gross monthly income of the
    # others they live with, excluding their spouse's (273.1(b)(2); RICR 1.2.3).
    others_gross_monthly_income: Decimal | None = Field(default=None, ge=0)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [p.id for p in self.people]
        if len(set(ids)) != len(ids):
            raise ValueError("each person appears once")
        refs = {self.applicant}
        refs |= {r for rel in self.relationships for r in (rel.a, rel.b)}
        refs |= {r for g in (*self.living_together, *self.purchase_and_prepare_together) for r in g}
        unknown = sorted(refs - set(ids))
        if unknown:
            raise ValueError(f"not among the people: {', '.join(unknown)}")
        grouped = [r for g in self.living_together for r in g]
        if len(set(grouped)) != len(grouped):
            raise ValueError("a person lives in one home")
        if any(rel.a == rel.b for rel in self.relationships):
            raise ValueError("a relationship needs two different people")
        return self


class _Joiner:
    """Union-find over the people in one home."""

    def __init__(self, people: list[str]) -> None:
        self.root = {p: p for p in people}

    def find(self, p: str) -> str:
        while self.root[p] != p:
            self.root[p] = self.root[self.root[p]]
            p = self.root[p]
        return p

    def join(self, a: str, b: str) -> None:
        self.root[self.find(a)] = self.find(b)

    def group(self, p: str) -> set[str]:
        return {q for q in self.root if self.find(q) == self.find(p)}


@dataclass(frozen=True)
class Ages:
    with_parent_under: int  # 273.1(b)(1)(ii)
    parental_control_under: int  # 273.1(b)(1)(iii)
    elderly_from: int  # 273.1(b)(2)


Needed = tuple[str, str]  # (fact, the person it is about)


def derive_snap_household(
    facts: SnapHouseholdFacts, ages: Ages, separate_limit: Callable[[int], Decimal]
) -> tuple[set[str], set[str], list[str], list[Needed]]:
    """(household, the people in the applicant's home who may not participate apart from the
    household providing their board, notes, facts needed). ``separate_limit(n)`` is 165% of the
    monthly poverty line for n people."""
    people = {p.id: p for p in facts.people}
    listed = next((set(g) for g in facts.living_together if facts.applicant in g), set())
    away = {p for p in listed if people[p].institution is Institution.INSTITUTION}
    home = {facts.applicant} | listed - away
    joiner = _Joiner(sorted(home))
    notes = [f"{p}: in no household, as a resident of an institution" for p in sorted(away)]
    needed: list[Needed] = []
    children: set[str] = set()  # they go wherever the adult they must be with goes
    along: dict[str, set[str]] = {p: {p} for p in home}  # with each person, whom they bring

    def mandatory(a: str, b: str) -> None:
        if a in home and b in home:
            joiner.join(a, b)
            along[a].add(b)

    # 273.1(b)(1): required combinations, whatever the meal arrangements.
    for rel in facts.relationships:
        child = people[rel.b]
        if rel.kind == "spouse":
            mandatory(rel.a, rel.b)
            mandatory(rel.b, rel.a)
        elif rel.kind == "parent" or child.arrangement is not Arrangement.FOSTER:
            limit = ages.with_parent_under if rel.kind == "parent" else ages.parental_control_under
            if child.age is None and rel.a in home and rel.b in home:
                needed.append(("age", rel.b))
            elif child.age is not None and child.age < limit and rel.a in home and rel.b in home:
                mandatory(rel.a, rel.b)
                children.add(rel.b)
                if rel.kind == "parental_control" and child.arrangement is None:
                    needed.append(("arrangement", rel.b))  # a foster child would not be joined

    def brought_by(p: str) -> set[str]:
        """``p``, their spouse and their children, and whoever those bring in turn."""
        found, left = set(), [p]
        while left:
            q = left.pop()
            if q not in found:
                found.add(q)
                left.extend(along[q])
        return found

    def among_relatives(p: str) -> bool:
        """Whether ``p`` must be in one household with someone who lives there on no terms of
        their own: a parent, say. Nobody can board with, rent a room from or be the attendant
        of such a relative (RICR 1.2.6(A)(1)(c); 273.1(b)(5), (6))."""
        group = joiner.group(p)
        on_terms = [brought_by(q) for q in group if people[q].arrangement in APART]
        return not group <= set().union(*on_terms)

    def host(p: str) -> str | None:
        """Someone of the household that could ask to include ``p``, a boarder or foster
        individual: the applicant if they share their meals or nobody does, or else who does.
        Nobody who boards or is in foster care there as well can ask for that."""
        family = joiner.group(p)
        boarding = {q for q in home if people[q].arrangement in BOARDERS and not among_relatives(q)}
        own_home = {q for q in home - family if not joiner.group(q) & boarding}
        tables = [g for g in facts.purchase_and_prepare_together if family.intersection(g)]
        sharing = {q for g in tables for q in g} & own_home
        if facts.applicant in (sharing or own_home):
            return facts.applicant
        return min(sharing, default=None)

    def eats_apart(p: str) -> bool:
        person = people[p]
        terms = person.arrangement
        if terms in APART and among_relatives(p):
            notes.append(f"{p}: lives with relatives, so not a boarder, roomer or attendant")
            terms = Arrangement.NONE
        if terms in (Arrangement.ROOMER, Arrangement.LIVE_IN_ATTENDANT):
            return True  # (b)(5), (b)(6): may be separate households
        if person.institution not in (None, Institution.NONE):
            return True  # (b)(7)(vi)(A)-(E): separate from the others they live with
        if terms in BOARDERS:
            if person.included_at_household_request and (by := host(p)):
                included[p] = by
                return False
            # Someone in foster care is a boarder whatever is paid (b)(4).
            if terms is Arrangement.BOARDER and person.pays_reasonable_board is False:
                return False  # a member of the household providing the board
            if terms is Arrangement.BOARDER and person.pays_reasonable_board is None:
                needed.append(("pays_reasonable_board", p))
            boarders.add(p)
            return True
        if person.separate_household_requested and person.unable_to_prepare_meals:
            if person.age is None:
                needed.append(("age", p))
                return False
            if person.age < ages.elderly_from:
                return False
            if facts.others_gross_monthly_income is None:
                needed.append(("others_gross_monthly_income", p))
                return False
            others = len(home - joiner.group(p))  # not the person, spouse or young children
            if others and facts.others_gross_monthly_income > separate_limit(others):
                notes.append(
                    f"{p}: separate household not granted, others' income over 165% of poverty"
                )
                return False
            notes.append(f"{p}: separate household as an elderly person unable to prepare meals")
            return True
        return False

    boarders: set[str] = set()
    included: dict[str, str] = {}  # at whose request
    required = {p: joiner.group(p) for p in home}
    # Those apart take their spouse and children with them ((b)(2), (b)(3)(ii), (b)(4)): the
    # people already joined to them by the required combinations.
    apart = {q for p in sorted(home) if eats_apart(p) for q in joiner.group(p)}
    boarded = {q for p in boarders for q in joiner.group(p)}
    for group in facts.purchase_and_prepare_together:
        members = [p for p in group if p in home and p not in apart]
        for a, b in pairwise(members):
            joiner.join(a, b)
    for p, by in included.items():
        if p not in apart:  # whatever was said about whose meals they share
            joiner.join(p, by)
    household = joiner.group(facts.applicant)
    for p in household - {facts.applicant}:  # the rule asks where the applicant lives
        if people[p].institution is None:
            needed.append(("living_arrangement", p))
    # Sharing meals with people one need not be with can mean boarding with them, or renting a
    # room or working there as an attendant, and those are treated differently ((b)(3)-(6)).
    # Who must be together is settled first: it can take an age nobody has given yet.
    for group in facts.purchase_and_prepare_together if not needed else []:
        for p in household.intersection(group) - children:
            if people[p].arrangement is None and home.intersection(group) - required[p]:
                needed.append(("arrangement", p))
    return household, boarded, notes, sorted(set(needed))


@rule(
    id="snap.household",
    version=1,
    program=Program.SNAP,
    citation=CITE,
    effective=date(2019, 6, 14),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        RESIDENCE: "Lives in an institution that provides most meals, or a commercial boarding "
        "house",
        BOARDER: "A boarder or foster individual can take part only with the household "
        "providing the board",
        NO_ELIGIBLE: "Nobody in the household can take part",
    },
)
def snap_household(ctx: RuleContext, facts: SnapHouseholdFacts) -> Criterion:
    """SNAP household

    Works out who is in the applicant's SNAP household: the people in their home who buy and
    cook food together, plus anyone who must be included whatever they do (a spouse, a parent
    of someone under 22, an adult with parental control of a child under 18). Boarders,
    roomers, live-in attendants, residents of shelters and similar places, and an elderly
    person unable to prepare meals may be separate. A boarder or someone in foster care is in
    the household only if it asks to include them. Whether that is paid for makes a difference
    for a boarder, and none for someone in foster care. Nobody can be a boarder, roomer or
    attendant of a relative they must be in one household with. Someone who lives in an
    institution that provides most of their meals is in nobody's household. People who cannot
    take part stay in the household for counting income but not in its size.
    """
    raw = ctx.parameter("snap.household.ages")
    ages = Ages(
        int(raw.number("with_parent_under")),
        int(raw.number("parental_control_under")),
        int(raw.number("elderly_from")),
    )

    def separate_limit(size: int) -> Decimal:
        limits = ctx.parameter("snap.household.elderly_disabled_separate_income_limit")
        # The table runs to eight people, then adds a fixed amount for each one more.
        listed = limits.number(str(min(size, 8)))
        return listed + limits.number("each_additional") * max(size - 8, 0)

    me = next(p for p in facts.people if p.id == facts.applicant)
    used = ctx.input("household_facts", facts.model_dump(mode="json"), facts.source)
    boarding_house = me.arrangement is Arrangement.COMMERCIAL_BOARDING_HOUSE
    place = me.institution.value if me.institution else None
    living = ctx.input(f"living_arrangement[{me.id}]", place, facts.source)
    residence = ctx.derive(
        "eligible_residence",
        lambda _: not boarding_house and me.institution is not Institution.INSTITUTION,
        used if boarding_house else living,
    )
    lives = ctx.is_true(
        residence, label="Not in an institution or boarding house", reason_fail=RESIDENCE
    )
    if lives.outcome is Outcome.FAIL:
        return ctx.all_of("SNAP household", lives)
    members, boarded, notes, needed = derive_snap_household(facts, ages, separate_limit)
    if needed:
        missing = [ctx.input(f"{fact}[{person}]", None, facts.source) for fact, person in needed]
        return ctx.all_of("SNAP household", lives, ctx.establish("Household", *missing))
    independent = ctx.derive("not_a_boarder_alone", lambda _: facts.applicant not in boarded, used)
    board = ctx.is_true(independent, label="Not a boarder taking part alone", reason_fail=BOARDER)
    if facts.applicant in boarded:  # unless they live in a shelter, say: that is asked first
        return ctx.resting_on("SNAP household", [lives], lives, board)

    people = {p.id: p for p in facts.people}
    roles: dict[str, str] = {}
    for p in sorted(members):
        why = people[p].ineligibility
        if why is None:
            roles[p] = "member"
        elif why is Ineligibility.NONCITIZEN:
            share = ctx.parameter("snap.ineligible_noncitizen_income").text()
            roles[p] = "excluded_prorate" if share == "prorate" else "excluded_full"
        else:
            roles[p] = ROLES[why]
    counted = sorted(p for p, r in roles.items() if r != "nonmember")
    eligible = sorted(p for p, r in roles.items() if r == "member")
    values = [
        ctx.derive("snap_household_members", lambda _: counted, used),
        ctx.derive("member_roles", lambda _: roles, used),
        ctx.derive("household_notes", lambda _: notes, used),
    ]
    size = ctx.derive("snap_household_size", lambda _: len(eligible), used)
    someone = ctx.compare(size, ">", 0, label="Someone can take part", reason_fail=NO_ELIGIBLE)
    return ctx.all_of(
        "SNAP household", lives, board, ctx.establish("Household", *values, size), someone
    )
