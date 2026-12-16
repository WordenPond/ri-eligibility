"""Part D Extra Help (the low-income subsidy): screening for the full subsidy (#206).

Since 2024 everyone with income below 150% of the poverty guideline and resources at or below the
subsidy's limit has the full subsidy (42 CFR 423.773(a), (b), as amended by 88 FR 22340). Some
people are treated as eligible without a test: full-benefit dual eligibles, SSI recipients, and
QMB, SLMB and QI enrollees (423.773(c)). SSA decides Extra Help; this screens for it, so that the
State can help someone apply (Social Security Act 1935(a)(1)-(3)).

Income is counted by the SSI method without in-kind support and maintenance (20 CFR 418.3350(a)),
for the applicant and a spouse living with them. Resources are counted as Extra Help counts them:
liquid resources and real property other than the home (20 CFR 418.3405).
"""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, countable_income
from app.rules.programs.abd.resources import (
    ResourceStandard,
    SsiResource,
    SsiResourceFacts,
    countable_resources,
)
from app.rules.programs.magi.household import Ref

NO_MEDICARE = "LIS-NO-MEDICARE"
INCOME_OVER = "LIS-INCOME-OVER"


class TreatedAsEligible(StrEnum):
    """Why someone is treated as eligible for the full subsidy (42 CFR 423.773(c)(1))."""

    FULL_BENEFIT_DUAL = "full_benefit_dual"
    SSI = "ssi"
    MEDICARE_SAVINGS_PROGRAM = "medicare_savings_program"  # QMB, SLMB or QI


class LisFacts(BaseModel):
    """The applicant, a spouse living with them (both in ``income.people``), their income and
    resources, and ``dependents``: relatives living with them who depend on them for at least half
    their support (423.772, family size)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    income: SsiIncomeFacts
    resources: list[SsiResource] = Field(default_factory=list)
    dependents: int = Field(default=0, ge=0)
    medicare: bool | None = None  # entitled to Part A or enrolled in Part B
    treated_as_eligible: TreatedAsEligible | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _applicant_counted(self) -> "LisFacts":
        if self.applicant not in self.income.people:
            raise ValueError("the applicant must be among the people whose income is counted")
        if self.income.deemors or self.income.sponsor:
            raise ValueError("Extra Help counts a spouse's income with the applicant's")
        return self


@rule(
    id="lis.full_subsidy",
    version=1,
    program=Program.PART_D_LIS,
    citation=Citation(
        source="Social Security Act 1860D-14(a)(3); 42 CFR 423.772, 423.773; 20 CFR 418 "
        "subparts D, E",
        url="https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-B/part-423/subpart-P",
    ),
    effective=date(2026, 3, 19),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        NO_MEDICARE: "Not entitled to Medicare Part A or enrolled in Part B",
        INCOME_OVER: "Countable income is not below the Extra Help limit",
    },
)
def lis_full_subsidy(ctx: RuleContext, facts: LisFacts) -> Criterion:
    """Part D Extra Help

    Screens a person with Medicare for the full Part D low-income subsidy. Someone who has full
    Medicaid, receives SSI, or is in a Medicare Savings Program is treated as eligible. Anyone
    else qualifies with income below 150% of the poverty guideline for their family (the
    applicant, a spouse living with them, and relatives who depend on them) and resources at or
    below the subsidy's limit. Income is counted as SSI counts it, without help with shelter;
    resources are cash, accounts, investments and real property other than the home.
    """
    medicare = ctx.is_true(
        ctx.input("medicare", facts.medicare, facts.source),
        label="Entitled to Part A or enrolled in Part B",
        reason_fail=NO_MEDICARE,
    )
    if facts.treated_as_eligible is not None:
        why = ctx.input("treated_as_eligible", facts.treated_as_eligible.value, facts.source)
        treated = ctx.is_true(
            ctx.derive("treated_as_eligible_known", lambda _: True, why),
            label="Treated as eligible for the full subsidy",
        )
        return ctx.all_of("Part D Extra Help", medicare, treated)
    fpl = ctx.parameter("federal.fpl.first_person_annual").number("contiguous")
    additional = ctx.parameter("federal.fpl.additional_person_annual").number("contiguous")
    ratio = ctx.parameter("lis.income_limit_fpl").number()
    size = len(facts.income.people) + facts.dependents
    family = ctx.input("family_size", size, "derived")
    limit = ctx.derive("income_limit", lambda n: (fpl + additional * (n - 1)) / 12 * ratio, family)
    # 418.3350(a): in-kind support and maintenance is not income for Extra Help.
    without_ism = facts.income.model_copy(
        update={
            "shelter": None,
            "income": [i for i in facts.income.income if i.kind.value != "in_kind"],
        }
    )
    income = ctx.apply(countable_income, without_ism)
    total = income.find("countable_income")
    assert total is not None  # noqa: S101 (always established, maybe as missing)
    resources = ctx.apply(
        countable_resources,
        SsiResourceFacts(
            people=facts.income.people, standard=ResourceStandard.LIS, resources=facts.resources
        ),
    )
    below = ctx.compare(
        total,
        "<",
        limit,
        label=f"Income below {(ratio * 100).normalize():f}% of the poverty guideline",
        reason_fail=INCOME_OVER,
    )
    return ctx.all_of("Part D Extra Help", medicare, income, below, resources)
