"""Household income under 26 CFR 1.36B-1(e), for the fallback of 42 CFR 435.603(i).

When MAGI household income makes someone financially ineligible, but the income of their
tax family (1.36B-1(d)(2)) is below 100% of the poverty guideline, Medicaid financial
eligibility is determined on the tax family's income. The tax family is the taxpayer who
files for the applicant (the applicant, or whoever claims them), a spouse on a joint return,
and the dependents they claim. Its income is the taxpayers' MAGI plus that of other family
members required to file (1.36B-1(e)(1)).
"""

from datetime import date
from decimal import Decimal

from app.params import Citation
from app.rules import Criterion, InputUse, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import FamilyGraph, Options
from app.rules.programs.magi.income import (
    FamilySize,
    HouseholdIncomeFacts,
    poverty_guideline,
    required_to_file,
)


def tax_family(graph: FamilyGraph, applicant: str) -> tuple[set[str], set[str]] | None:
    """(taxpayers, family) for the applicant's tax return, or ``None`` when nobody is expected
    to file one that includes them."""
    me = graph.people[applicant]
    claimant = graph.claimant(applicant)
    if me.expects_to_file:
        filer = applicant
    elif claimant is not None and graph.people[claimant].expects_to_file:
        filer = claimant
    else:
        return None
    taxpayers = {filer} | {s for s in graph.spouses.get(filer, set()) if graph.joint(filer, s)}
    claimed = {p for p in graph.people if graph.claimant(p) in taxpayers}
    return taxpayers, taxpayers | claimed


@rule(
    id="magi.tax_household_income",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.603(i); 26 CFR 1.36B-1(d)(2), (e)",
        url="https://www.ecfr.gov/current/title-26/chapter-I/subchapter-A/part-1/section-1.36B-1",
    ),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def magi_tax_household_income(ctx: RuleContext, facts: HouseholdIncomeFacts) -> Criterion:
    """Tax family income below the poverty guideline

    Finds the applicant's tax family (the person filing the tax return the applicant is on, a
    spouse filing jointly, and the dependents they claim) and adds up the current monthly
    income of the filers and of any other family member required to file. When this is below
    100% of the poverty guideline, Medicaid treats the applicant as financially eligible even
    if MAGI household income is too high.
    """
    treatment = ctx.parameter("magi.income.treatment")
    filing = ctx.parameter("federal.irs.filing_requirement")
    exemption = ctx.parameter("federal.irs.personal_exemption").number()
    limits = ctx.parameter("magi.household.child_age_limit")
    household = facts.household
    graph = FamilyGraph(
        household,
        Options(int(limits.number("under")), int(limits.number("full_time_student_under")), "one"),
    )
    found = tax_family(graph, household.applicant)
    filed = ctx.input("on_a_tax_return", found is not None, household.source)
    has_family = ctx.is_true(filed, label="Someone files a return including the applicant")
    if found is None:
        return ctx.all_of("Tax family income", has_family)
    taxpayers, family = found
    used = ctx.input("tax_family", sorted(family), household.source)
    tax_years = {t.person: t for t in facts.tax_year}
    needed: set[str] = set()
    total = Decimal(0)
    items: list[InputUse] = []
    for n, item in enumerate(facts.income):
        if item.person not in family:
            continue
        items.append(
            ctx.input(
                f"income[{n}]",
                {
                    "person": item.person,
                    "kind": item.kind.value,
                    "monthly_amount": item.monthly_amount,
                },
                item.source,
                verification=item.verification,
                verify=item.verification is not None,
            )
        )
        how = treatment.text(item.kind.value)
        if how in ("excluded", "state_option") or (
            how == "month_received" and not item.received_this_month
        ):
            continue  # cash support is a gift, not income, for tax purposes
        if item.person not in taxpayers:
            person = graph.people[item.person]
            files = required_to_file(
                tax_years.get(item.person),
                dependent=True,
                married=bool(graph.spouses.get(item.person)),
                age=person.age,
                amounts=filing,
                exemption=exemption,
            )
            if files is None:
                needed.add(f"whether {item.person} is expected to be required to file taxes")
                continue
            if not files:
                continue
        total += item.monthly_amount
    size = ctx.derive("tax_family_size", lambda f: len(f), used)
    if needed:
        missing = ctx.derive("facts_needed", lambda *_: sorted(needed), used, *items)
        income = ctx.derive("tax_household_income", lambda *_: None, used, *items)
        return ctx.all_of(
            "Tax family income", has_family, ctx.establish("Tax family", size, income, missing)
        )
    income = ctx.derive("tax_household_income", lambda *_: total, used, *items)
    guideline = ctx.apply(poverty_guideline, FamilySize(family_size=len(family)))
    annual = guideline.find("annual_fpl")
    assert annual is not None  # noqa: S101 (always established)
    fpl = ctx.derive("tax_family_monthly_fpl_exact", lambda a: Decimal(a) / 12, annual)
    below = ctx.compare(income, "<", fpl, label="Below 100% FPL")
    established = ctx.establish("Tax family", size, income)
    return ctx.all_of("Tax family income", has_family, guideline, established, below)
