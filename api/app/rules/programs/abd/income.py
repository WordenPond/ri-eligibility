"""Countable income under the SSI method, for an applicant or a couple who both apply (#38).

Medicaid for elders and adults with disabilities uses the financial method of SSI (42 CFR
435.601; 210-RICR-40-00-3 section 3.2). This rule counts monthly income as 20 CFR 416 subpart K
and 210-RICR-40-00-3 sections 3.3 and 3.4 do: earned and unearned income, with the exclusions in
their order. In-kind support and maintenance, deeming from an ineligible spouse or parent, and the
exclusions that need more facts (work expenses, a plan to achieve self-support, a student's
earnings) are #199. Comparing the result with a group's income limit is for the coverage rules.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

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

    @model_validator(mode="after")
    def _known_people(self) -> "SsiIncomeFacts":
        if len(set(self.people)) != len(self.people):
            raise ValueError("a couple is two different people")
        unknown = sorted({i.person for i in self.income} - set(self.people))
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
            needed.add(f"the value of {item.person}'s in-kind support and maintenance (#199)")
            continue
        if how == "depends_on_need":
            if item.based_on_need is None:
                needed.add(f"whether {item.person}'s {item.kind.value} is based on need")
                continue
            how = "based_on_need" if item.based_on_need else "unearned"
        if how == "month_received":
            how = "unearned"
        counted[how] += item.monthly_amount
        if item.infrequent_or_irregular:
            infrequent[how] += item.monthly_amount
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
        else:
            notes.append(f"{kind} income received infrequently or irregularly: over the limit")

    if needed:
        missing = ctx.derive("facts_needed", lambda *_: sorted(needed), *items)
        unknown = ctx.derive("countable_income", lambda *_: None, *items)
        return ctx.establish("Countable income (SSI method)", unknown, missing)

    general = amounts.number("general")
    from_unearned = min(general, counted["unearned"])
    countable_unearned = counted["unearned"] - from_unearned + counted["based_on_need"]
    flat = amounts.number("earned_flat")
    rest = max(counted["earned"] - (general - from_unearned) - flat, ZERO)
    countable_earned = (rest * (1 - share)).quantize(CENT, rounding=ROUND_HALF_UP)
    values = {
        "countable_unearned": countable_unearned,
        "countable_earned": countable_earned,
        "countable_income": countable_unearned + countable_earned,
        "income_explained": notes,
    }
    derived = [ctx.derive(name, lambda *_, v=v: v, *items) for name, v in values.items()]
    return ctx.establish("Countable income (SSI method)", *derived)
