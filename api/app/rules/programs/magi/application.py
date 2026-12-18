"""A MAGI application decided from the evidence (#42): docs/architecture/magi-application.md.

``magi.application`` decides one person applying, for one month, with ``magi.coverage_group``
on the household as recorded, and says how long a period it would begin lasts
(``magi.eligibility_period``), so that a pass can be granted until its renewal.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.period import PERIOD_END
from app.rules.programs.magi.coverage import CoverageFacts, magi_coverage_group
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import HouseholdIncomeFacts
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


class MagiApplicationFacts(BaseModel):
    """The household as recorded, and what is asked of each person applying. ``applicant`` is
    the person this determination decides; the household's own ``applicant`` is replaced by it.
    A person missing from a map was not asked."""

    model_config = ConfigDict(extra="forbid")

    applicant: Ref
    income: HouseholdIncomeFacts
    medicare: dict[Ref, bool | None] = Field(default_factory=dict)
    caretaker_relative: dict[Ref, bool] = Field(default_factory=dict)
    # An American Indian or Alaska Native exempt from 6-month renewals (1902(e)(14)(L)(ii)).
    renewal_exempt: dict[Ref, bool | None] = Field(default_factory=dict)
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
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={},
)
def magi_application(ctx: RuleContext, facts: MagiApplicationFacts) -> Criterion:
    """MAGI application

    Decides one person applying for a month: the MAGI coverage group they are placed in, on the
    household as recorded, and, when they are in one, how long the period it begins lasts.
    """
    who = facts.applicant
    household = facts.income.household.model_copy(update={"applicant": who})
    decided = ctx.apply(
        magi_coverage_group,
        CoverageFacts(
            income=facts.income.model_copy(update={"household": household}),
            medicare=facts.medicare.get(who),
            caretaker_relative=facts.caretaker_relative.get(who, False),
            source=facts.source,
        ),
    )
    for name in CONCLUSIONS:
        if (found := decided.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    group = decided.find("coverage_group")
    if group is None or group.value is None:
        return ctx.all_of("MAGI application", decided)
    period = ctx.apply(
        magi_eligibility_period,
        PeriodFacts(
            group=group.value, renewal_exempt=facts.renewal_exempt.get(who), source=facts.source
        ),
    )
    if (end := period.find(PERIOD_END)) is not None:
        ctx.derive(PERIOD_END, lambda v=end.value: v)
    return ctx.all_of("MAGI application", decided, period)
