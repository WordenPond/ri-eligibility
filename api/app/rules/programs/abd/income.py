"""Countable income under the SSI method, for an applicant or a couple who both apply (#38).

Medicaid for elders and adults with disabilities uses the financial method of SSI (42 CFR
435.601; 210-RICR-40-00-3 section 3.2). This rule counts monthly income as 20 CFR 416 subpart K
and 210-RICR-40-00-3 sections 3.3 and 3.4 do: earned and unearned income, with the exclusions in
their order, including those that depend on the person: a student's earnings, work expenses of
a disabled or blind person, a plan to achieve self-support, and a third of a child's child
support; and in-kind support and maintenance in the form of shelter. Deeming from an ineligible
spouse or parent is #199. Comparing the result with a group's income limit is for the coverage
rules.
"""

from collections import defaultdict
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeKind

CITE = Citation(
    source="20 CFR 416.1103, 416.1110-416.1124; 210-RICR-40-00-3 sections 3.3, 3.4",
    url="https://www.ecfr.gov/current/title-20/chapter-III/part-416/subpart-K",
)
CENT = Decimal("0.01")
ZERO = Decimal(0)


class SsiIncomeItem(BaseModel):
    """One person's monthly income of one kind: gross, and net for self-employment and rent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    kind: IncomeKind
    monthly_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    received_this_month: bool = True  # a lump sum counts only in the month received
    # Received only once in the calendar quarter from this source, or not expected (416.1112(c)(2),
    # 416.1124(c)(6)).
    infrequent_or_irregular: bool = False
    # For a kind that may or may not be based on need, such as a VA pension or compensation.
    based_on_need: bool | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None


class SsiPersonFacts(BaseModel):
    """What the exclusions that depend on the person need to know about them (#199).

    Expenses and amounts set aside are monthly and default to none claimed. ``age`` is needed
    only when an exclusion claimed depends on it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    age: int | None = Field(default=None, ge=0, le=130)
    blind: bool = False
    disabled: bool = False
    # Received SSI as a blind or disabled person for the month before turning 65.
    received_ssi_month_before_65: bool = False
    regularly_attending_school: bool = False
    # Earned income already left out by the student exclusion in earlier months of the year.
    student_exclusion_used_this_year: Decimal = Field(default=Decimal(0), ge=0)
    # Unmarried, not the head of a household, and under 18, or under 22 and a student
    # (210-RICR-40-00-3 section 3.1): a third of child support from an absent parent is excluded.
    child: bool = False
    impairment_related_work_expenses: Decimal = Field(default=Decimal(0), ge=0)
    blind_work_expenses: Decimal = Field(default=Decimal(0), ge=0)
    # Income set aside under a plan to achieve self-support approved by SSA (416.1180-.1182).
    pass_earned: Decimal = Field(default=Decimal(0), ge=0)
    pass_unearned: Decimal = Field(default=Decimal(0), ge=0)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class Household(StrEnum):
    """Where the applicant lives, for in-kind support and maintenance (20 CFR 416.1132)."""

    # Owns the home or has a life estate, is liable for rent, pays at least a pro rata share of
    # household operating expenses, lives in noninstitutional care, or lives only with a spouse
    # or parent whose income is deemed to them (416.1132(c), 416.1148(b)(1)).
    OWN = "own"
    ANOTHERS = "anothers"  # someone else's household, none of the above
    # Someone else in the household receives TANF, SSI, SNAP or another public income-maintenance
    # payment (416.1142(a), as amended from 2024-09-30): no ISM from inside the household.
    PUBLIC_ASSISTANCE = "public_assistance"


class ShelterFacts(BaseModel):
    """Shelter the applicant, or a couple who both apply, receive in the month (#199).

    Shelter is room, rent, mortgage, property taxes, heat, gas, electricity, water, sewer and
    garbage (416.1130(b)(1)); food isn't counted since 2024-09-30. ``required_rent`` is what the
    applicant must pay others in the household for their room; ``market_rent`` is its current
    market rental value, if shown to be lower than the presumed maximum value;
    ``paid_by_others`` is what someone else pays toward the applicant's shelter costs each month
    (someone outside the household, or, in the applicant's own household, anyone)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    household: Household
    receives_shelter_from_household: bool = False  # another's household: room given or rented
    all_meals_from_household: bool | None = None
    required_rent: Decimal = Field(default=Decimal(0), ge=0)
    market_rent: Decimal | None = Field(default=None, ge=0)
    paid_by_others: Decimal = Field(default=Decimal(0), ge=0)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None


class SsiIncomeFacts(BaseModel):
    """The applicant, or both spouses of a couple who both apply, and their income in the month.

    ``infrequent_*_this_quarter``: all earned or unearned income received infrequently or
    irregularly in the calendar quarter so far, this month included. Needed only when an item is
    marked so: the exclusion is all or nothing (210-RICR-40-00-3 section 3.4.2(A)(1)(b))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    people: list[Ref] = Field(min_length=1, max_length=2)
    income: list[SsiIncomeItem] = Field(default_factory=list)
    infrequent_earned_this_quarter: Decimal | None = Field(default=None, ge=0)
    infrequent_unearned_this_quarter: Decimal | None = Field(default=None, ge=0)
    person_facts: list[SsiPersonFacts] = Field(default_factory=list)
    shelter: ShelterFacts | None = None

    @model_validator(mode="after")
    def _known_people(self) -> "SsiIncomeFacts":
        if len(set(self.people)) != len(self.people):
            raise ValueError("a couple is two different people")
        about = [f.person for f in self.person_facts]
        if len(set(about)) != len(about):
            raise ValueError("one set of person facts per person")
        unknown = sorted(({i.person for i in self.income} | set(about)) - set(self.people))
        if unknown:
            raise ValueError(f"income of someone who is not applying: {', '.join(unknown)}")
        return self


@rule(
    id="abd.countable_income",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=CITE,
    effective=date(1974, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def countable_income(ctx: RuleContext, facts: SsiIncomeFacts) -> Criterion:
    """Countable income under the SSI method

    Income is earned (wages, tips, self-employment) or unearned (benefits, pensions, support,
    rent, gifts). Some is not income, or is not counted, such as interest on savings, a
    scholarship used for school, or the sale of something owned. The exclusions are then taken in
    order. Income received infrequently or irregularly is left out when the quarter's total of it
    is small enough. The general exclusion comes off unearned income first, but never off a
    benefit based on need, and what is left of it comes off earned income. Then a flat amount
    and half of the rest of earned income are left out. A couple who both apply get each exclusion
    once, on what they have together. Unused exclusions of earned income never reduce unearned
    income, and nothing goes below zero.

    Some exclusions depend on the person: earnings of a student up to a monthly and yearly amount,
    what a disabled person pays for work expenses caused by the impairment, what a blind person
    spends to earn, income set aside under a plan to achieve self-support, and a third of child
    support paid for a child by an absent parent.

    Shelter given to the person counts as in-kind support and maintenance; food no longer does.
    Someone living in another person's household who gets shelter and all meals there counts one
    third of the federal benefit rate, with no exclusions. Otherwise shelter given or paid for by
    others counts at what it is worth, up to a presumed maximum of one third of the rate plus the
    general exclusion. Rent at or above that maximum is a business arrangement and counts
    nothing. A household where someone else receives public assistance gives nothing that counts.
    """
    treatment = ctx.parameter("abd.income.treatment")
    amounts = ctx.parameter("abd.income.exclusions")
    share = ctx.parameter("abd.income.earned_share_excluded").number()
    who = ctx.input("people", list(facts.people), "derived")
    items: list[InputUse] = [who]
    notes: list[str] = []
    needed: set[str] = set()
    # Earned, unearned (the general exclusion applies) and unearned based on need (it doesn't).
    counted = {"earned": ZERO, "unearned": ZERO, "based_on_need": ZERO}
    infrequent = dict.fromkeys(counted, ZERO)
    about = {f.person: f for f in facts.person_facts}
    for n, f in enumerate(facts.person_facts):
        items.append(ctx.input(f"person_facts[{n}]", f.model_dump(mode="json"), f.source))
    earned_by: dict[str, Decimal] = defaultdict(lambda: ZERO)
    infrequent_earned_by: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for n, item in enumerate(facts.income):
        used = ctx.input(
            f"income[{n}]",
            {"person": item.person, "kind": item.kind.value, "monthly_amount": item.monthly_amount},
            item.source,
            verification=item.verification,
            verify=item.verification is not None,
        )
        items.append(used)
        label = f"{item.person} {item.kind.value} {item.monthly_amount}"
        how = treatment.text(item.kind.value)
        if how == "excluded" or (how == "month_received" and not item.received_this_month):
            notes.append(f"{label}: not counted")
            continue
        if how == "in_kind":
            # In-kind support and maintenance (416.1121(h)) is valued once, from the shelter facts
            # below, never from the item's own amount.
            if facts.shelter is None:
                needed.add("where the applicant lives and who provides their shelter")
            notes.append(f"{label}: valued as in-kind support and maintenance, not as itself")
            continue
        if how == "depends_on_need":
            if item.based_on_need is None:
                needed.add(f"whether {item.person}'s {item.kind.value} is based on need")
                continue
            how = "based_on_need" if item.based_on_need else "unearned"
        if how == "month_received":
            how = "unearned"
        amount = item.monthly_amount
        person = about.get(item.person)
        if item.kind is IncomeKind.CHILD_SUPPORT_RECEIVED and person is not None and person.child:
            # 416.1124(c)(11); RICR 3.4.4(A)(3): a third of support from an absent parent, the
            # third rounded up to the cent.
            third = (amount / 3).quantize(CENT, rounding=ROUND_UP)
            amount -= third
            notes.append(f"{label}: one third of child support, {third}, not counted")
        counted[how] += amount
        if how == "earned":
            earned_by[item.person] += amount
        if item.infrequent_or_irregular:
            infrequent[how] += amount
            if how == "earned":
                infrequent_earned_by[item.person] += amount
        notes.append(f"{label}: {how.replace('_', ' ')}")

    # 416.1112(c)(2), 416.1124(c)(6): left out when the quarter's total is at most the amount,
    # otherwise all of it counts (210-RICR-40-00-3 section 3.4.2(A)(1)). The State's text says
    # "less than"; a State may not be more restrictive than SSI (42 CFR 435.601(b)), so an amount
    # exactly at the limit is left out, as "the first $30" of the federal rule says.
    quarter = {
        "earned": (facts.infrequent_earned_this_quarter, ("earned",)),
        "unearned": (facts.infrequent_unearned_this_quarter, ("unearned", "based_on_need")),
    }
    for kind, (total, buckets) in quarter.items():
        if not any(infrequent[b] for b in buckets):
            continue
        if total is None:
            needed.add(f"the {kind} income received infrequently or irregularly this quarter")
        elif total <= amounts.number(f"infrequent_{kind}_per_quarter"):
            notes.append(f"{kind} income received infrequently or irregularly: not counted")
            for b in buckets:
                counted[b] -= infrequent[b]
            if kind == "earned":
                for p, left_out in infrequent_earned_by.items():
                    earned_by[p] -= left_out
        else:
            notes.append(f"{kind} income received infrequently or irregularly: over the limit")

    # Exclusions that depend on the person (#199), each limited to who may have it.
    seie = irwe = bwe = pass_earned = pass_unearned = ZERO
    for f in facts.person_facts:
        p = f.person
        before_65 = f.received_ssi_month_before_65 or (f.age is not None and f.age < 65)
        age_unknown = f.age is None and not f.received_ssi_month_before_65
        # 416.1112(c)(3) is for students under 22. The State's text also names "a person who is
        # blind or disabled and regularly attending school" (RICR 3.2.8(A)(6), 3.4.3(A)(6)):
        # read as any age, which favors the applicant.
        if f.regularly_attending_school and earned_by[p] > 0:
            if f.blind or f.disabled or (f.age is not None and f.age < 22):
                # Read only when it applies: the figures start in 2026.
                student = ctx.parameter("abd.income.student_exclusion")
                year_left = max(student.number("yearly") - f.student_exclusion_used_this_year, ZERO)
                x = min(earned_by[p], student.number("monthly"), year_left)
                seie += x
                notes.append(f"{p}: student earned income exclusion {x}")
            elif f.age is None:
                needed.add(f"{p}'s age")
        claims = (
            # 416.1112(c)(6); RICR 3.4.3(A)(5): disabled, not blind.
            (
                "impairment-related work expenses",
                f.impairment_related_work_expenses,
                f.disabled and not f.blind,
            ),
            # 416.1112(c)(8); RICR 3.4.3(A)(7).
            ("blind work expenses", f.blind_work_expenses, f.blind),
            # 416.1112(c)(9), 416.1124(c)(13). The State limits the exception after 65 to
            # blindness (RICR 3.4.2(A)(3)); the federal text, which also covers disability,
            # favors the applicant.
            (
                "plan to achieve self-support",
                f.pass_earned + f.pass_unearned,
                f.blind or f.disabled,
            ),
        )
        for name, amount, allowed in claims:
            if not amount:
                continue
            if not allowed:
                notes.append(f"{p}: {name} not excluded, not who the exclusion is for")
            elif age_unknown:
                needed.add(f"{p}'s age")
            elif not before_65:
                notes.append(f"{p}: {name} not excluded, 65 or older")
            elif name.startswith("impairment"):
                irwe += amount
            elif name.startswith("blind"):
                bwe += amount
            else:
                pass_earned += f.pass_earned
                pass_unearned += f.pass_unearned

    # In-kind support and maintenance (416.1130-416.1148, as amended from 2024-09-30): shelter
    # only. Rhode Island's text (210-RICR-40-00-3 section 3.4.7) still counts food and needs
    # everyone in a household to receive assistance; the federal rules are less restrictive and
    # apply (42 CFR 435.601(b)).
    one_third = ZERO  # the one-third reduction: counted with no exclusion
    ism = ZERO  # under the presumed value rule: unearned income like any other
    if facts.shelter is not None:
        shelter = facts.shelter
        items.append(
            ctx.input(
                "shelter",
                shelter.model_dump(mode="json", exclude={"source", "verification"}),
                shelter.source,
                verification=shelter.verification,
                verify=shelter.verification is not None,
            )
        )
        fbr = ctx.parameter("abd.income.federal_benefit_rate")
        rate = fbr.number("couple" if len(facts.people) == 2 else "individual")
        # One third of the rate, rounded down to the cent, which favors the applicant.
        third = (rate / 3).quantize(CENT, rounding=ROUND_DOWN)
        pmv = third + amounts.number("general")
        inside = shelter.household is Household.ANOTHERS and shelter.receives_shelter_from_household
        if inside and shelter.all_meals_from_household is None:
            needed.add("whether others in the household provide all the applicant's meals")
        elif inside and shelter.all_meals_from_household:
            # 416.1131: all or nothing, and no other ISM counts.
            one_third = third
            notes.append(f"living in another's household with all meals: one third, {third}")
        else:
            value = ZERO
            if inside and shelter.required_rent < pmv:
                # 416.1130(b)(1): rent at or above the PMV is a business arrangement.
                worth = pmv if shelter.market_rent is None else min(pmv, shelter.market_rent)
                value = max(worth - shelter.required_rent, ZERO)
            value += shelter.paid_by_others
            ism = min(value, pmv)  # 416.1140: never more than the presumed maximum value
            if ism:
                notes.append(f"in-kind support and maintenance: {ism} (at most {pmv})")
        counted["unearned"] += ism

    if needed:
        missing = ctx.derive("facts_needed", lambda *_: sorted(needed), *items)
        unknown = ctx.derive("countable_income", lambda *_: None, *items)
        return ctx.establish("Countable income (SSI method)", unknown, missing)

    # 416.1112(c): in this order, never below zero.
    general = amounts.number("general")
    from_unearned = min(general, counted["unearned"])
    unearned = counted["unearned"] - from_unearned + counted["based_on_need"]
    countable_unearned = max(unearned - pass_unearned, ZERO) + one_third
    flat = amounts.number("earned_flat")
    earned = counted["earned"]
    for off in (seie, general - from_unearned, flat, irwe):
        earned = max(earned - off, ZERO)
    earned = (earned * (1 - share)).quantize(CENT, rounding=ROUND_HALF_UP)
    for off in (bwe, pass_earned):
        earned = max(earned - off, ZERO)
    countable_earned = earned
    for name, amount in (
        ("impairment-related work expenses", irwe),
        ("blind work expenses", bwe),
        ("plan to achieve self-support, earned", pass_earned),
        ("plan to achieve self-support, unearned", pass_unearned),
    ):
        if amount:
            notes.append(f"{name}: {amount} excluded")
    values = {
        "countable_unearned": countable_unearned,
        "countable_earned": countable_earned,
        "countable_income": countable_unearned + countable_earned,
        "income_explained": notes,
    }
    derived = [ctx.derive(name, lambda *_, v=v: v, *items) for name, v in values.items()]
    return ctx.establish("Countable income (SSI method)", *derived)
