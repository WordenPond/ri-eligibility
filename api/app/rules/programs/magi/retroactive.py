"""Retroactive MAGI coverage for one month before the application (42 CFR 435.915(a);
Social Security Act 1902(a)(34) as amended by P.L. 119-21 section 71112; RI 1115 waiver).

Each retroactive month is decided on its own, from the facts of that month: the coverage
group the person was in then, and whether that group can reach back that far from the
application. Evaluate it with ``benefit_month`` set to the retroactive month and
``application_date`` to the application.
"""

from datetime import date

from pydantic import BaseModel, ConfigDict

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, RuleError, rule
from app.rules.programs.magi.coverage import CoverageFacts, magi_coverage_group

NOT_AVAILABLE = "MAGI-RETRO-NOT-AVAILABLE"
TOO_EARLY = "MAGI-RETRO-TOO-EARLY"
NO_SERVICES = "MAGI-RETRO-NO-SERVICES"


class RetroactiveMonthFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    coverage: CoverageFacts  # as things stood in the retroactive month
    received_covered_services: bool | None = None  # 435.915(a)(1): services in the period
    # For a child: in a 1902(l)(4)(A) group (infants, poverty-level children), the only
    # children the RI waiver leaves retroactive coverage to (#97).
    poverty_level_child: bool | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def months_before(month: date, application_date: date) -> int:
    """How many months ``month`` is before the month of ``application_date``."""
    return (application_date.year - month.year) * 12 + application_date.month - month.month


@rule(
    id="magi.retroactive_month",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.915(a); Social Security Act 1902(a)(34) (P.L. 119-21 section 71112); "
        "RI Comprehensive Demonstration waiver of retroactive eligibility",
        url="https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-C/part-435/subpart-J/section-435.915",
    ),
    effective=date(2026, 1, 1),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={
        NOT_AVAILABLE: "Retroactive coverage is not available to the coverage group the person "
        "was in that month",
        TOO_EARLY: "The month is earlier than retroactive coverage can reach for the group",
        NO_SERVICES: "No covered services were received in the retroactive period",
    },
)
def magi_retroactive_month(ctx: RuleContext, facts: RetroactiveMonthFacts) -> Criterion:
    """Retroactive MAGI coverage for a month

    Decides whether Medicaid can cover one month before the application month. The person
    must have been eligible in that month, judged on that month's facts, and must have received
    covered services in the period. Rhode Island's waiver leaves retroactive coverage only to
    pregnant people and children in the federal poverty-level groups. From January 2027 it
    reaches back at most two months; before then, three.
    """
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    back = months_before(month, ctx.on)
    if back < 1:
        raise RuleError(f"{month} is not before the month of application {ctx.on}")
    reach = ctx.parameter("magi.retroactive.months_by_group")
    eligible = ctx.apply(magi_coverage_group, facts.coverage)
    services = ctx.input("received_covered_services", facts.received_covered_services, facts.source)
    served = ctx.is_true(services, label="Covered services received", reason_fail=NO_SERVICES)
    group = eligible.find("coverage_group")
    if group is None or group.missing:  # not eligible that month, or not yet known
        return ctx.all_of("Retroactive month", eligible, served)
    months = ctx.derive("months_before_application", lambda _: back, group)
    allowed = int(reach.number(group.value))
    available = ctx.compare(
        allowed, ">", 0, label="Group has retroactive coverage", reason_fail=NOT_AVAILABLE
    )
    if allowed == 0:
        return ctx.all_of("Retroactive month", eligible, served, available)
    checks = [available]
    if group.value == "child":
        poverty = ctx.input("poverty_level_child", facts.poverty_level_child, facts.source)
        checks.append(
            ctx.is_true(poverty, label="Child in a poverty-level group", reason_fail=NOT_AVAILABLE)
        )
    within = ctx.compare(
        months, "<=", allowed, label=f"No more than {allowed} months back", reason_fail=TOO_EARLY
    )
    return ctx.all_of("Retroactive month", eligible, served, *checks, within)
