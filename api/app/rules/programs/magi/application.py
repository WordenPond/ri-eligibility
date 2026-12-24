"""A MAGI application decided from the evidence (#42): docs/architecture/magi-application.md.

``magi.application`` decides one person applying, for one month, with ``magi.coverage_group``
on the household as recorded, and says how long a period it would begin lasts
(``magi.eligibility_period``), so that a pass can be granted until its renewal.

When electronic sources were asked about the household's income (#43) and the decision waits only
for proof of what was said, ``magi.income_compatibility`` compares the two. If they are reasonably
compatible, or the applicant explained the difference, what was said is accepted: the group is
decided again with that income taken as reasonably compatible.
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import ACCEPTED, Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.period import PERIOD_END
from app.rules.programs.magi.community_engagement import (
    ANSWERED,
    ASSESSMENT,
    IFR,
    MONTHS,
    EngagementFacts,
    NoncomplianceFacts,
    community_engagement_noncompliance,
    magi_community_engagement,
)
from app.rules.programs.magi.community_engagement import CONCLUSIONS as CE_CONCLUSIONS
from app.rules.programs.magi.coverage import CoverageFacts, magi_coverage_group
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.immigration import (
    OPPORTUNITY_ENDS,
    PROVISIONAL,
    StatusFacts,
    immigration_status_v2,
)
from app.rules.programs.magi.income import HouseholdIncomeFacts
from app.rules.programs.magi.verification import (
    DOCUMENTS_DUE,
    CompatibilityFacts,
    Explanation,
    ReconciliationFacts,
    income_compatibility,
    income_reconciliation,
)
from app.rules.programs.medicaid.death import DeathFacts, living
from app.rules.programs.medicaid.renewal import RenewalFacts, renewing
from app.rules.programs.snap.certification import add_months

SMD = "https://www.medicaid.gov/federal-policy-guidance/downloads/smd26001.pdf"
# What a determination shows at the top, from the coverage group.
CONCLUSIONS = (
    "coverage_group",
    "eligible_groups",
    "disregard_applied",
    "tax_family_fallback",
    "continuous_eligibility_months",
)
ADULT = "expansion_adult"
CENT = Decimal("0.01")  # amounts compared for compatibility, to the cent


class MagiApplicationFacts(BaseModel):
    """The household as recorded, and what is asked of each person applying. ``applicant`` is
    the person this determination decides; the household's own ``applicant`` is replaced by it.
    A person missing from a map was not asked. ``income_data``: each person's monthly income as
    electronic sources found it, ``0`` when they found none, for those they were asked about, on
    ``income_data_asked_on``; ``explanation``: a reasonable explanation the applicant gave for a
    difference."""

    model_config = ConfigDict(extra="forbid")

    applicant: Ref
    income: HouseholdIncomeFacts
    medicare: dict[Ref, bool | None] = Field(default_factory=dict)
    caretaker_relative: dict[Ref, bool] = Field(default_factory=dict)
    # An American Indian or Alaska Native exempt from 6-month renewals (1902(e)(14)(L)(ii)).
    renewal_exempt: dict[Ref, bool | None] = Field(default_factory=dict)
    income_data: dict[Ref, Decimal] = Field(default_factory=dict)
    income_data_source: EvidenceSource = EvidenceSource.SWICA
    income_data_asked_on: date | None = None
    explanation: dict[Ref, Explanation] = Field(default_factory=dict)
    # Each person's status as recorded (#43). Left out, as before it was read, status decides
    # nothing; a person missing from it has no status on record.
    immigration: dict[Ref, StatusFacts] | None = None
    # Community engagement for each person applying (#46), read from version 2 on. Left out, or
    # a person missing from it, nothing about it is on record.
    engagement: dict[Ref, EngagementFacts] | None = None
    # The renewal of each person whose month renews a period (#45): see medicaid.renewal_response.
    renewal: dict[Ref, RenewalFacts] | None = None
    # A person's death on record (#52): see medicaid.alive. None, or nobody in it: decides nothing.
    death: dict[Ref, DeathFacts] | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class PeriodFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group: str
    renewal_exempt: bool | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="magi.eligibility_period",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.916(a)(1); Social Security Act 1902(e)(14)(L); CMS SMD #26-001",
        url=SMD,
    ),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.DECISION_DATE,
    reasons={},
)
def magi_eligibility_period(ctx: RuleContext, facts: PeriodFacts) -> Criterion:
    """How long a MAGI eligibility period lasts

    A period lasts until its renewal is due, counted from its first month: twelve months, or six
    for someone the State determines eligible in the adult group from January 1, 2027, unless
    they are an American Indian or Alaska Native exempt under section 1902(e)(14)(L)(ii). The
    figure in force on the day of the decision applies, because granting a period schedules its
    renewal (CMS SMD #26-001, footnote 17). Until the exemption is answered, the adult's period is
    the six months the statute sets: a question about when to renew never holds up coverage.
    """
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    months = ctx.parameter("magi.renewal.months")
    adult, other = int(months.number(ADULT)), int(months.number("other"))
    exempt = ctx.input("renewal_exempt", facts.renewal_exempt, facts.source)
    group = ctx.input("coverage_group", facts.group, "derived")
    # Unanswered, the exemption gives way to the period the statute sets for the group, so that a
    # question about renewal never holds up coverage; the trace shows it was not answered.
    shorter = group.value == ADULT and exempt.value is not True
    length = ctx.input("renewal_months", adult if shorter else other, "derived")
    end = ctx.derive(PERIOD_END, lambda n: add_months(month, n), length)
    return ctx.establish("Eligibility period", end)


@rule(
    id="magi.application",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.603, 435.911, 435.916; 210-RICR-30-00-1 section 1.6",
        url="https://rules.sos.ri.gov/regulations/part/210-30-00-1",
    ),
    effective=date(2025, 8, 17),  # as magi.coverage_group
    until=date(2027, 1, 1),  # version 2 adds community engagement
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={},
)
def magi_application(ctx: RuleContext, facts: MagiApplicationFacts) -> Criterion:
    """MAGI application

    Decides one person applying for a month: the MAGI coverage group they are placed in, on the
    household as recorded, and, when they are in one, how long the period it begins lasts.

    A month that renews a period, which what is on record leaves undecided, asks for a renewal
    form (``medicaid.renewal_response``).

    Nobody is eligible for a month after a confirmed death (``medicaid.alive``).
    """
    renewal = (facts.renewal or {}).get(facts.applicant)
    death = (facts.death or {}).get(facts.applicant)
    decided = renewing(ctx, "MAGI application", _magi_v1(ctx, facts), renewal)
    return living(ctx, "MAGI application", decided, death)


def _magi_v1(ctx: RuleContext, facts: MagiApplicationFacts) -> Criterion:
    steps, group = _placed(ctx, facts)
    if group is None:
        return ctx.all_of("MAGI application", *steps)
    return ctx.all_of("MAGI application", *steps, _period(ctx, facts, group))


@rule(
    id="magi.application",
    version=2,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.603, 435.911, 435.916, 435.550-435.560; Social Security Act "
        "1902(xx); 210-RICR-30-00-1 section 1.6",
        url=IFR,
    ),
    effective=date(2027, 1, 1),  # 42 CFR 435.559(a)
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={},
)
def magi_application_v2(ctx: RuleContext, facts: MagiApplicationFacts) -> Criterion:
    """MAGI application, with community engagement

    As before, and from January 1, 2027, someone placed in the adult group also has to show
    community engagement, or be excluded from it. Someone who has not shown it is given a notice
    of noncompliance and 30 days to answer it: an application waits meanwhile, and coverage
    someone already has continues. Nothing is decided against anyone for it during the
    hold-harmless period.

    A month that renews a period, which what is on record leaves undecided, asks for a renewal
    form (``medicaid.renewal_response``).

    Nobody is eligible for a month after a confirmed death (``medicaid.alive``).
    """
    renewal = (facts.renewal or {}).get(facts.applicant)
    death = (facts.death or {}).get(facts.applicant)
    decided = renewing(ctx, "MAGI application", _magi_v2(ctx, facts), renewal)
    return living(ctx, "MAGI application", decided, death)


def _magi_v2(ctx: RuleContext, facts: MagiApplicationFacts) -> Criterion:
    steps, group = _placed(ctx, facts)
    if group is None:
        return ctx.all_of("MAGI application", *steps)
    if group == ADULT:
        steps.append(_engagement(ctx, facts))
    return ctx.all_of("MAGI application", *steps, _period(ctx, facts, group))


def coverage_facts(facts: MagiApplicationFacts) -> CoverageFacts:
    """What the coverage group is decided on for the person applying, as reported."""
    who = facts.applicant
    household = facts.income.household.model_copy(update={"applicant": who})
    return CoverageFacts(
        income=facts.income.model_copy(update={"household": household}),
        medicare=facts.medicare.get(who),
        caretaker_relative=facts.caretaker_relative.get(who, False),
        source=facts.source,
    )


def _placed(ctx: RuleContext, facts: MagiApplicationFacts) -> tuple[list[Criterion], str | None]:
    """The coverage group, decided again on income found reasonably compatible, and status:
    the steps, and the group the person was placed in, if any."""
    who = facts.applicant
    household = facts.income.household.model_copy(update={"applicant": who})
    coverage = coverage_facts(facts)
    decided = ctx.apply(magi_coverage_group, coverage)
    checked = _compatibility(ctx, facts, coverage, decided)
    if checked is not None:
        compatible, decided = checked
        steps = [compatible, decided]
    else:
        steps = [decided]
    if facts.immigration is not None:
        me = next(p for p in household.people if p.id == who)
        status = facts.immigration.get(who) or StatusFacts(source=facts.source)
        steps.append(
            ctx.apply(
                immigration_status_v2,
                status.model_copy(update={"age": me.age, "pregnant": me.expected_children > 0}),
            )
        )
        for name in (PROVISIONAL, OPPORTUNITY_ENDS):
            if (found := steps[-1].find(name)) is not None:
                ctx.derive(name, lambda v=found.value: v)
    for name in CONCLUSIONS:
        if (found := decided.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    group = decided.find("coverage_group")
    if group is None or group.value is None:
        return steps, None
    return steps, str(group.value)


def _period(ctx: RuleContext, facts: MagiApplicationFacts, group: str) -> Criterion:
    """How long a period in ``group`` lasts, with its end shown at the top."""
    period = ctx.apply(
        magi_eligibility_period,
        PeriodFacts(
            group=group,
            renewal_exempt=facts.renewal_exempt.get(facts.applicant),
            source=facts.source,
        ),
    )
    if (end := period.find(PERIOD_END)) is not None:
        ctx.derive(PERIOD_END, lambda v=end.value: v)
    return period


def _engagement(ctx: RuleContext, facts: MagiApplicationFacts) -> Criterion:
    """Community engagement for someone in the adult group (42 CFR 435.551), and what follows
    if they did not show it (435.558). Someone applying waits while they have time to answer the
    notice; someone already covered stays covered (435.558(a)(3))."""
    who = facts.applicant
    said = (facts.engagement or {}).get(who) or EngagementFacts(person=who, source=facts.source)
    assessed = ctx.apply(magi_community_engagement, said)
    if assessed.outcome is not Outcome.FAIL:
        _concluded(ctx, assessed)
        return assessed
    kind = assessed.find(ASSESSMENT)
    months = assessed.find(MONTHS)
    assert kind is not None and months is not None  # noqa: S101 (always established)
    enrollment = said.enrollment
    answered = assessed.find(ANSWERED)  # from version 2 of the assessment on
    then = ctx.apply(
        community_engagement_noncompliance,
        NoncomplianceFacts(
            kind=kind.value,
            months=[date.fromisoformat(m) for m in months.value],
            period_end=enrollment.end if enrollment is not None else None,
            answered=answered.value if answered is not None else None,
            notices=said.notices,
            source=facts.source,
        ),
    )
    _concluded(ctx, assessed, then)
    if then.outcome is Outcome.FAIL:
        return ctx.all_of("Community engagement", assessed, then)
    covered = kind.value != "application"
    if then.outcome is Outcome.PASS or covered:
        return ctx.alongside("Community engagement", assessed, then)
    return ctx.all_of("Community engagement", ctx.alongside("Assessed", assessed), then)


def _concluded(ctx: RuleContext, *steps: Criterion) -> None:
    """Show what community engagement concluded at the top: what a later step found (held
    harmless, say) in place of what an earlier one did."""
    found: dict[str, object] = {}
    for step in steps:
        for name in CE_CONCLUSIONS:
            if (used := step.find(name)) is not None:
                found[name] = used.value
    for name, value in found.items():
        ctx.derive(name, lambda v=value: v)


def _compatibility(
    ctx: RuleContext, facts: MagiApplicationFacts, coverage: CoverageFacts, decided: Criterion
) -> tuple[Criterion, Criterion] | None:
    """When the decision waits for proof of income and electronic data covers everyone in the
    household, compare the two. If they are compatible, decide again with the income said taken
    as reasonably compatible. ``None`` when there is nothing to compare."""
    if decided.outcome is not Outcome.PENDING_VERIFICATION:
        return None
    members = decided.find("household_members")
    total = decided.find("household_income")
    group = decided.find("coverage_group")
    if members is None or total is None or group is None or group.value is None:
        return None
    if not set(members.value) <= set(facts.income_data):
        return None
    limit = decided.find(f"{group.value}_income_limit")
    assert limit is not None  # noqa: S101 (derived for every group)
    compatible = ctx.apply(
        income_compatibility,
        CompatibilityFacts(
            attested=Decimal(total.value).quantize(CENT),
            data=sum((facts.income_data[m] for m in members.value), Decimal(0)).quantize(CENT),
            limit=Decimal(limit.value).quantize(CENT),
            data_source=facts.income_data_source,
            explanation=facts.explanation.get(facts.applicant),
            source=facts.source,
        ),
    )
    if compatible.outcome is not Outcome.PASS:
        # Not compatible asks for proof of current income (section 5.11), within its days.
        before = ctx.alongside("Reasonable compatibility, before proof", compatible)
        if facts.income_data_asked_on is None:
            return before, decided
        days = ctx.apply(
            income_reconciliation,
            ReconciliationFacts(
                asked_on=facts.income_data_asked_on, source=facts.income_data_source
            ),
        )
        if (due := days.find(DOCUMENTS_DUE)) is not None:
            ctx.derive(DOCUMENTS_DUE, lambda v=due.value: v)
        return before, ctx.all_of("Waiting for proof of income", decided, days)
    accepted = [
        i.model_copy(update={"verification": VerificationStatus.REASONABLY_COMPATIBLE})
        if i.person in members.value and i.verification not in ACCEPTED
        else i
        for i in coverage.income.income
    ]
    again = coverage.model_copy(
        update={"income": coverage.income.model_copy(update={"income": accepted})}
    )
    return compatible, ctx.apply(magi_coverage_group, again)
