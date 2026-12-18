"""Whether MAGI coverage is funded by Medicaid (Title XIX) or CHIP (Title XXI) (#97).

Rhode Island covers children above the Medicaid levels as a CHIP-funded expansion of Medicaid,
not in a separate program, so funding never changes what a child or a pregnant person gets.
It matters for two things: what the State reports, and retroactive coverage, which the 1115
waiver leaves only to children in the federal poverty-level groups (1902(l)(4)(A)).
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.coverage import CoverageFacts, magi_coverage_group

SPA = (
    "https://www.medicaid.gov/State-resource-center/Medicaid-State-Plan-Amendments/"
    "Downloads/RI/RI-13-0018-MM1.pdf"
)
MEDICAID, CHIP = "title_xix", "title_xxi"


class FundingFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    coverage: CoverageFacts
    # Covered by a group health plan or other health insurance. A child or pregnant person
    # with it can't be a targeted low-income child or pregnant woman (Social Security Act
    # 2110(b)(1)(C), 2112(b)(4)), so their coverage is funded by Medicaid.
    other_coverage: bool | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def poverty_level_child(
    ctx: RuleContext, coverage: Criterion, reason_fail: str | None = None
) -> Criterion:
    """Whether a child placed in the children's group is also in a federal poverty-level group:
    infants up to 190%, children 1 to 5 up to 142%, 6 to 18 up to 133% (RI SPA 13-0018 page S30).

    The 5% disregard is added to the band. 42 CFR 435.603(d)(4) gives it only for the group with
    the highest standard, but neither the State plan nor the 1115 waiver says how a child is
    sorted into these groups for the waiver's retroactive coverage, and adding it favors the
    child (decision of 2026-12-17). A child found eligible through the tax family fallback has
    income below 100% FPL, under every band.
    """
    bands = ctx.parameter("magi.coverage.poverty_level_child_fpl_ratio")
    ages = ctx.parameter("magi.coverage.poverty_level_child_ages")
    disregard = ctx.parameter("magi.income_disregard_pct_fpl").number()
    age, total = coverage.find("applicant_age"), coverage.find("household_income")
    annual, fallback = coverage.find("annual_fpl"), coverage.find("tax_family_fallback")
    assert age and total and annual and fallback  # noqa: S101 (a placement records them)

    def band(years: int) -> str:
        if years < ages.number("infant_under"):
            return "infant"
        return "young_child" if years < ages.number("young_child_under") else "older_child"

    if fallback.value:
        below = ctx.derive("poverty_level_child", lambda _: True, fallback)
        label = "Child in a poverty-level group (tax family below 100% FPL)"
        return ctx.is_true(below, label=label, reason_fail=reason_fail)
    limit = ctx.derive(
        "poverty_level_income_limit",
        lambda y, a: Decimal(a) * (bands.number(band(y)) + disregard) / 12,
        age,
        annual,
    )
    within = ctx.derive("poverty_level_child", lambda t, m: Decimal(t) <= m, total, limit)
    return ctx.is_true(within, label="Child in a poverty-level group", reason_fail=reason_fail)


@rule(
    id="magi.medicaid_or_chip",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="RI SPA 13-0018 pages S28, S30 and S54; 42 CFR 435.116, 435.118, 435.229; "
        "Social Security Act 2110(b), 2112; RI Comprehensive Demonstration approval of "
        "11/28/2025 (budget populations 3, 6a and 6b)",
        url=SPA,
    ),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def magi_medicaid_or_chip(ctx: RuleContext, facts: FundingFacts) -> Criterion:
    """Medicaid or CHIP funding

    Says whether a person's MAGI coverage is paid for by Medicaid (Title XIX) or CHIP (Title
    XXI). Parents, caretaker relatives and adults are Medicaid. A child is Medicaid up to the
    poverty-level limit for their age (190% of the poverty guideline under 1, 142% from 1 to 5,
    133% from 6 to 18, each with the 5% disregard), and above it is CHIP unless they have other
    health insurance. A pregnant person is Medicaid at or below 190%, measured without the
    disregard, and above it is CHIP unless insured. Funding never changes what the person gets.
    """
    eligible = ctx.apply(magi_coverage_group, facts.coverage)
    group = eligible.find("coverage_group")
    if eligible.outcome is Outcome.FAIL or group is None or group.missing:
        return ctx.all_of("Medicaid or CHIP", eligible)
    insured = ctx.input("other_coverage", facts.other_coverage, facts.source)
    if group.value == "child":
        poverty = poverty_level_child(ctx, eligible)
        level = poverty.find("poverty_level_child")
        assert level is not None  # noqa: S101 (recorded by the test)
        funded = (
            ctx.derive("funding", lambda _: MEDICAID, level)
            if level.value
            else ctx.derive("funding", lambda i: MEDICAID if i else CHIP, insured)
        )
        shown = ctx.alongside("Funding test", poverty)
        return ctx.all_of("Medicaid or CHIP", eligible, shown, ctx.establish("Funding", funded))
    if group.value == "pregnant":
        total, annual = eligible.find("household_income"), eligible.find("annual_fpl")
        assert total and annual  # noqa: S101 (a placement records them)
        ratio = ctx.parameter("magi.coverage.pregnant_medicaid_fpl_ratio").number()
        limit = ctx.derive("medicaid_income_limit", lambda a: Decimal(a) * ratio / 12, annual)
        under = ctx.compare(
            total, "<=", limit, label=f"Income at or below {(ratio * 100).normalize():f}% FPL"
        )
        if under.outcome is Outcome.PASS:
            funded = ctx.derive("funding", lambda _: MEDICAID, group)
        else:
            funded = ctx.derive("funding", lambda i: MEDICAID if i else CHIP, insured)
        shown = ctx.alongside("Funding test", under)
        return ctx.all_of("Medicaid or CHIP", eligible, shown, ctx.establish("Funding", funded))
    funded = ctx.derive("funding", lambda _: MEDICAID, group)
    return ctx.all_of("Medicaid or CHIP", eligible, ctx.establish("Funding", funded))
