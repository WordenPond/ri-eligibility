"""Medicaid for elders and adults with disabilities (EAD) in the community (#231).

R.I. Gen. Laws section 40-8.5-1; 210-RICR-40-05-1 section 1.6.2. The person is 65 or older, or
blind or disabled as SSA or the State's Medicaid Assessment and Review Team (MART) found, and does
not receive SSI (whose recipients get Medicaid through SSI, section 1.6.4). Income is counted by
the SSI method and must be at or below 100% of the poverty guideline for the family size.
Resources are counted by the SSI method against the EAD limit. A spouse living with the applicant
is in the group whether or not they apply; the income and resources of one who isn't applying are
deemed (sections 1.11.2(A)(2), 1.11.5(C), 1.11.7).

Coverage can reach back up to three months before the month of application (two for applications
from 2027, P.L. 119-21 section 71112). Each of those months is decided on its own, with only the
income and resources the applicant had then and no deeming (210-RICR-40-05-3 section 3.2(A)(1)).

The 2026-10-21 amendment of 40-05-1, whose text was read, changed only the Medicare Premium
Payment Program, so the rules take effect with the resource rule they use, on 2026-03-19.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.status import DisabilitySource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, countable_income
from app.rules.programs.abd.income import without_deeming as own_income
from app.rules.programs.abd.resources import (
    ResourceStandard,
    SsiResource,
    SsiResourceFacts,
    countable_resources,
)
from app.rules.programs.abd.resources import without_deeming as own_resources
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.retroactive import months_before

RICR = "https://rules.sos.ri.gov/regulations/part/210-40-05-1"
NOT_IN_GROUP = "EAD-NOT-AGED-BLIND-DISABLED"
RECEIVES_SSI = "EAD-RECEIVES-SSI"
INCOME_OVER = "EAD-INCOME-OVER"
NOT_THIS_MONTH = "EAD-NOT-THIS-MONTH"
# Findings that settle blindness or disability for EAD (section 1.6.2(A)(1)(a)(2), (3);
# 1.10.2(B)). Anyone else's is a reason to ask MART.
BINDING = frozenset({DisabilitySource.SSA, DisabilitySource.STATE_REVIEW_TEAM})
AGE = 65


class EadFacts(BaseModel):
    """The applicant, or both spouses when both apply, in the month.

    ``age``: on the last day of the month (65 "in or before the month", section 1.9.2(A)(1)).
    ``blind`` and ``disabled``: who found it, if anyone did; ``None`` when nobody has said the
    person is blind or disabled, and ``*_verification`` whether the record of it is verified.
    ``receives_ssi``: SSI paid for the month."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    income: SsiIncomeFacts
    resources: list[SsiResource] = Field(default_factory=list)
    age: int | None = Field(default=None, ge=0, le=130)
    blind: DisabilitySource | None = None
    disabled: DisabilitySource | None = None
    # Whether the record of the finding is verified, when it comes from evidence.
    blind_verification: VerificationStatus | None = None
    disabled_verification: VerificationStatus | None = None
    receives_ssi: bool | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _applicant_counted(self) -> "EadFacts":
        if self.applicant not in self.income.people:
            raise ValueError("the applicant must be among the people whose income is counted")
        if self.income.ineligible_parents:
            raise ValueError("income is deemed from a spouse here, not from parents")
        return self


def _found(
    ctx: RuleContext,
    name: str,
    by: DisabilitySource | None,
    source: str,
    verification: VerificationStatus | None,
) -> Criterion:
    """Blind or disabled as SSA or MART found; anyone else's finding waits for MART's."""
    value = None if by is not None and by not in BINDING else by is not None
    found = ctx.input(
        name, value, source, verification=verification, verify=verification is not None
    )
    return ctx.is_true(found, label=f"{name.capitalize()} as SSA or MART found")


@rule(
    id="abd.ead",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="R.I. Gen. Laws section 40-8.5-1; 210-RICR-40-05-1 sections 1.6.2, 1.6.4, 1.9.2, "
        "1.10.2, 1.11.2, 1.11.5(C), 1.11.7; Social Security Act 1902(a)(10)(A)(ii)(X), 1902(m)",
        url=RICR,
    ),
    effective=date(2026, 3, 19),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        NOT_IN_GROUP: "Not 65 or older, blind or disabled",
        RECEIVES_SSI: "Receives SSI, which brings Medicaid on its own",
        INCOME_OVER: "Countable income is over 100% of the poverty guideline",
    },
)
def ead(ctx: RuleContext, facts: EadFacts) -> Criterion:
    """Medicaid for elders and adults with disabilities

    Decides whether the person qualifies for Medicaid as an elder or adult with a disability in
    the month. They are 65 or older, or blind or disabled as Social Security or the State's
    review team (MART) found, and don't receive SSI. Income is counted as SSI counts it and must
    be at or below the poverty guideline for the family: one person, or two with a spouse at home
    whose income is deemed or who applies too. Resources are counted as SSI counts them, with
    those of a spouse at home who isn't applying, and must be at or below the EAD limit.
    """
    source = facts.source
    age = ctx.input("age", facts.age, source)
    category = ctx.any_of(
        "65 or older, blind or disabled",
        ctx.compare(age, ">=", AGE, label="65 or older"),
        _found(ctx, "blind", facts.blind, source, facts.blind_verification),
        _found(ctx, "disabled", facts.disabled, source, facts.disabled_verification),
        reason_fail=NOT_IN_GROUP,
    )
    ssi = ctx.input("receives_ssi", facts.receives_ssi, source)
    no_ssi = ctx.is_true(
        ctx.derive("not_receiving_ssi", lambda s: not s, ssi),
        label="Doesn't receive SSI",
        reason_fail=RECEIVES_SSI,
    )
    fpl = ctx.parameter("federal.fpl.first_person_annual").number("contiguous")
    additional = ctx.parameter("federal.fpl.additional_person_annual").number("contiguous")
    ratio = ctx.parameter("abd.income.ead_limit_fpl").number()
    income = ctx.apply(countable_income, facts.income)
    counted, size = income.find("countable_income"), income.find("family_size")
    assert counted is not None and size is not None  # noqa: S101 (always established)
    limit = ctx.derive(
        "ead_income_limit",
        lambda n: (fpl + additional * (n - 1)) / 12 * ratio,
        size,
    )
    resources = ctx.apply(
        countable_resources,
        SsiResourceFacts(
            people=facts.income.people,
            standard=ResourceStandard.EAD,
            resources=facts.resources,
            ineligible_spouse=facts.income.ineligible_spouse,
        ),
    )
    return ctx.all_of(
        "Medicaid for elders and adults with disabilities",
        category,
        no_ssi,
        income,
        ctx.compare(
            counted,
            "<=",
            limit,
            label="Income at or below 100% of the poverty guideline",
            reason_fail=INCOME_OVER,
        ),
        resources,
    )


@rule(
    id="abd.ead_month",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(a)(34); 42 CFR 435.915(a), (b); 210-RICR-40-05-3 "
        "sections 3.1, 3.2(A); P.L. 119-21 section 71112",
        url="https://rules.sos.ri.gov/regulations/part/210-40-05-3",
    ),
    # Every month it can reach back to falls under abd.ead (from 2026-03-19).
    effective=date(2026, 6, 19),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={NOT_THIS_MONTH: "More months before the application than coverage can reach"},
)
def ead_month(ctx: RuleContext, facts: EadFacts) -> Criterion:
    """Medicaid for elders and adults with disabilities for a month

    Decides a month given when the person applied. Coverage can start in the month of
    application, and can reach back up to three months before it (two for applications from
    January 2027). Each of those earlier months is decided on its own, with only the income and
    resources the person had then: nothing of a spouse who isn't applying is deemed.
    """
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    back = months_before(month, ctx.on)
    if back <= 0:
        return ctx.all_of(
            "Elders and adults with disabilities for the month", ctx.apply(ead, facts)
        )
    reach = int(ctx.parameter("abd.retroactive_months").number("ead"))
    before = ctx.input("months_before_application", back, "derived")
    within = ctx.compare(
        before,
        "<=",
        reach,
        label=f"No more than {reach} months before the month of application",
        reason_fail=NOT_THIS_MONTH,
    )
    if within.outcome is Outcome.FAIL:
        return ctx.all_of("Elders and adults with disabilities for the month", within)
    own = facts.model_copy(update={"income": own_income(facts.income)})
    resources = own_resources(
        SsiResourceFacts(
            people=facts.income.people,
            standard=ResourceStandard.EAD,
            resources=facts.resources,
            ineligible_spouse=facts.income.ineligible_spouse,
        )
    )
    own = own.model_copy(update={"resources": resources.resources})
    return ctx.all_of(
        "Elders and adults with disabilities for the month", within, ctx.apply(ead, own)
    )
