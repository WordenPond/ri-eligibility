"""Medicare Savings Programs (#40): which groups a person qualifies for in a month, and which one
can cover the month given when they applied.

Rhode Island calls them the Medicare Premium Payment Program (210-RICR-40-05-1 section 1.7).
Income and resources are counted by the SSI method (``abd.countable_income``,
``abd.countable_resources``). Since February 2026 the State disregards income between 100% and
125% of the poverty guideline for QMB and between 135% and 168% for QI (SPA RI-26-0003). The
income of a spouse at home who isn't applying is deemed for QI and QDWI, not for QMB and SLMB
(RICR 1.7.2(A)(1)(d), (3)(c)). SSI recipients' automatic QMB and Part D Extra Help leads and
screening are #206.
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, InputUse, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.abd.income import SsiIncomeFacts, countable_income, without_deeming
from app.rules.programs.abd.resources import (
    ResourceStandard,
    SsiResource,
    SsiResourceFacts,
    countable_resources,
)
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeKind
from app.rules.programs.magi.retroactive import months_before

RICR = "https://rules.sos.ri.gov/regulations/part/210-40-05-1"
# In order of what they pay for: QMB pays Part A and B premiums and cost sharing; SLMB and QI the
# Part B premium; QDWI the Part A premium. Someone in more than one is placed in the first.
GROUPS = ("qmb", "slmb", "qi", "qdwi")
LABELS = {
    "qmb": "Qualified Medicare Beneficiaries (QMB)",
    "slmb": "Specified Low-Income Medicare Beneficiaries (SLMB)",
    "qi": "Qualifying Individuals (QI)",
    "qdwi": "Qualified Disabled and Working Individuals (QDWI)",
}
NO_MEDICARE = "MSP-NO-MEDICARE"
INCOME_OVER = "MSP-INCOME-OVER"
OTHER_MEDICAID = "MSP-OTHER-MEDICAID"
NOT_THIS_MONTH = "MSP-NOT-THIS-MONTH"


class MspFacts(BaseModel):
    """The applicant's Medicare, and the income and resources of the applicant, or of both
    spouses when both apply.

    ``title_ii_cola``: the increase in the month's Social Security of the people in ``income``,
    a spouse whose income is deemed included, from January's cost-of-living adjustment. It is
    needed only from January until the end of the month after the year's poverty guidelines come
    out, when it is disregarded."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    income: SsiIncomeFacts
    resources: list[SsiResource] = Field(default_factory=list)
    part_a: bool | None = None  # entitled to Part A, premium-free or bought
    part_b_immunosuppressive: bool = False  # Part B for immunosuppressive drugs only (QMB)
    # QDWI: lost premium-free Part A on returning to work, and may buy it (1818A).
    may_buy_part_a_after_work: bool | None = None
    otherwise_eligible_for_medicaid: bool | None = None  # QI and QDWI must not be
    # Married and living with a spouse who isn't applying, named in ``income.ineligible_spouse``
    # with their income: QI and QDWI deem it.
    spouse_not_applying_at_home: bool | None = None
    title_ii_cola: Decimal | None = Field(default=None, ge=0)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _applicant_counted(self) -> "MspFacts":
        if self.applicant not in self.income.people:
            raise ValueError("the applicant must be among the people whose income is counted")
        if self.income.ineligible_parents:
            raise ValueError("income is deemed from a spouse here, not from parents")
        named = self.income.ineligible_spouse is not None
        if named != bool(self.spouse_not_applying_at_home) and (
            named or self.spouse_not_applying_at_home is not None
        ):
            raise ValueError(
                "a spouse who isn't applying is named in income exactly when one lives at home"
            )
        return self


def _month_after(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def _without_cola(income: SsiIncomeFacts, cola: Decimal) -> SsiIncomeFacts:
    """The income with January's increase taken off Social Security, first item first.

    A deemed spouse's Social Security is included: 1905(p)(2)(D)(i) speaks of the individual's
    benefits, and taking the spouse's increase off too favors the applicant."""
    items = []
    for item in income.income:
        if item.kind is IncomeKind.SOCIAL_SECURITY and cola:
            off = min(cola, item.monthly_amount)
            cola -= off
            item = item.model_copy(update={"monthly_amount": item.monthly_amount - off})
        items.append(item)
    return income.model_copy(update={"income": items})


@rule(
    id="msp.coverage_group",
    version=1,
    program=Program.MSP,
    citation=Citation(
        source="Social Security Act 1905(p), (s), 1902(a)(10)(E); 210-RICR-40-05-1 section "
        "1.7.2; SPA RI-26-0003",
        url=RICR,
    ),
    effective=date(2026, 3, 19),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        NO_MEDICARE: "Not entitled to Medicare Part A",
        INCOME_OVER: "Countable income is over the limit",
        OTHER_MEDICAID: "Eligible for full Medicaid, which QI and QDWI are not for",
    },
)
def msp_coverage_group(ctx: RuleContext, facts: MspFacts) -> Criterion:
    """Medicare Savings Program groups

    Finds which Medicare Savings Programs the person qualifies for in the month. QMB, SLMB and
    QI are for people entitled to Medicare Part A (for QMB, also Part B for immunosuppressive
    drugs alone); QDWI is for working people with a disability who lost premium-free Part A and
    may buy it. Income is counted as SSI counts it and compared with the poverty guideline for
    one person, or two when both spouses apply. For QI and QDWI, part of the income of a spouse
    at home who isn't applying may be deemed, and then the limit is the one for two; QMB and SLMB
    count only the applicant's own income. Rhode Island disregards income from 100% to 125%
    of the guideline for QMB and from 135% to 168% for QI. Resources are counted as SSI counts
    them and compared with the standard of the full Part D Extra Help (QMB, SLMB, QI), or twice
    the SSI limit (QDWI). January's Social Security increase is not counted until the month after
    the new guidelines come out.
    """
    fpl = ctx.parameter("federal.fpl.first_person_annual")
    additional = ctx.parameter("federal.fpl.additional_person_annual").number("contiguous")
    standards = ctx.parameter("msp.income_standards")
    disregard = ctx.parameter("msp.income_disregard_fpl")
    size = len(facts.income.people)

    def guideline(n: int) -> Decimal:
        return (fpl.number("contiguous") + additional * (n - 1)) / 12

    monthly = ctx.derive("monthly_fpl", guideline, ctx.input("family_size", size, "derived"))

    # 1905(p)(2)(D)(i); RICR 1.7.2(B): the guideline in force is taken to have come out in the
    # month it took effect (in 2026 both were January).
    income_facts = facts.income
    window = fpl.start.year < ctx.on.year or ctx.on <= _month_after(fpl.start)
    social_security = any(i.kind is IncomeKind.SOCIAL_SECURITY for i in income_facts.income)
    if window and social_security:
        cola = ctx.input("title_ii_cola", facts.title_ii_cola, facts.source)
        if cola.missing:
            needed = ctx.derive(
                "facts_needed",
                lambda *_: [
                    "the increase in Social Security from January's cost-of-living adjustment"
                ],
                monthly,
            )
            return ctx.establish("Medicare Savings Program groups", cola, needed)
        income_facts = _without_cola(income_facts, Decimal(cola.value))
    # QMB and SLMB: "Deeming rules do not apply" (RICR 1.7.2(A)(1)(d)); QI: "Deeming applies"
    # (1.7.2(A)(3)(c)); QDWI is silent, so the general rule of 1.11.5 applies.
    deeming_spouse = income_facts.ineligible_spouse is not None
    own = ctx.apply(countable_income, without_deeming(income_facts))
    income = ctx.apply(countable_income, income_facts) if deeming_spouse else own
    total = own.find("countable_income")
    deemed_total = income.find("countable_income")
    deemed_size = income.find("family_size")
    # Always established, maybe as missing.
    assert total is not None and deemed_total is not None and deemed_size is not None  # noqa: S101
    deemed_monthly = (
        ctx.derive("deemed_monthly_fpl", guideline, deemed_size) if deeming_spouse else monthly
    )

    def limit(name: str, ratio: Decimal, base: InputUse | None = None) -> InputUse:
        return ctx.derive(f"{name}_limit", lambda m: m * ratio, base or monthly)

    def pct(ratio: Decimal) -> str:
        return f"{(ratio * 100).normalize():f}% FPL"

    part_a = ctx.input("part_a", facts.part_a, facts.source)
    part_b_id = ctx.input("part_b_immunosuppressive", facts.part_b_immunosuppressive, facts.source)
    other = ctx.input(
        "otherwise_eligible_for_medicaid", facts.otherwise_eligible_for_medicaid, facts.source
    )
    not_other = ctx.derive("not_otherwise_eligible_for_medicaid", lambda o: not o, other)
    spouse = ctx.input(
        "spouse_not_applying_at_home", facts.spouse_not_applying_at_home, facts.source
    )
    # QI and QDWI wait until it is known whether such a spouse lives at home.
    spouse_known = ctx.derive("spouse_at_home_known", lambda _: True, spouse)
    not_medicaid = ctx.is_true(
        not_other, label="Not eligible for full Medicaid", reason_fail=OTHER_MEDICAID
    )
    deeming = ctx.is_true(spouse_known, label="Known whether a spouse who isn't applying is home")

    medicare = (
        ctx.is_true(part_b_id, label="Part B for immunosuppressive drugs")
        if facts.part_b_immunosuppressive
        else ctx.is_true(part_a, label="Entitled to Part A", reason_fail=NO_MEDICARE)
    )
    qmb_ratio = standards.number("qmb") + disregard.number("qmb")
    qi_ratio = standards.number("qi_below") + disregard.number("qi")
    fits: dict[str, list[Criterion]] = {
        "qmb": [
            medicare,
            ctx.compare(
                total,
                "<=",
                limit("qmb", qmb_ratio),
                label=f"Income at or below {pct(qmb_ratio)}",
                reason_fail=INCOME_OVER,
            ),
        ],
        "slmb": [
            ctx.is_true(part_a, label="Entitled to Part A", reason_fail=NO_MEDICARE),
            ctx.compare(
                total,
                ">",
                limit("slmb_above", standards.number("slmb_above")),
                label=f"Income above {pct(standards.number('slmb_above'))}",
            ),
            ctx.compare(
                total,
                "<",
                limit("slmb_below", standards.number("slmb_below")),
                label=f"Income below {pct(standards.number('slmb_below'))}",
                reason_fail=INCOME_OVER,
            ),
        ],
        "qi": [
            ctx.is_true(part_a, label="Entitled to Part A", reason_fail=NO_MEDICARE),
            not_medicaid,
            deeming,
            ctx.compare(
                deemed_total,
                ">=",
                limit("qi_from", standards.number("qi_from"), deemed_monthly),
                label=f"Income at or above {pct(standards.number('qi_from'))}",
            ),
            ctx.compare(
                deemed_total,
                "<",
                limit("qi", qi_ratio, deemed_monthly),
                label=f"Income below {pct(qi_ratio)}",
                reason_fail=INCOME_OVER,
            ),
        ],
    }
    resources = SsiResourceFacts(
        people=income_facts.people, standard=ResourceStandard.MSP, resources=facts.resources
    )
    msp_resources = ctx.apply(countable_resources, resources)
    for g in ("qmb", "slmb", "qi"):
        fits[g].append(msp_resources)
    groups = {g: ctx.all_of(LABELS[g], *fits[g]) for g in ("qmb", "slmb", "qi")}
    # QDWI (1905(s); RICR 1.7.2(A)(4)) only for someone without Part A.
    if facts.part_a is False:
        buy = ctx.input("may_buy_part_a_after_work", facts.may_buy_part_a_after_work, facts.source)
        qdwi_resources = ctx.apply(
            countable_resources, resources.model_copy(update={"standard": ResourceStandard.QDWI})
        )
        groups["qdwi"] = ctx.all_of(
            LABELS["qdwi"],
            ctx.is_true(
                buy, label="May buy Part A after returning to work", reason_fail=NO_MEDICARE
            ),
            not_medicaid,
            deeming,
            ctx.compare(
                deemed_total,
                "<=",
                limit("qdwi", standards.number("qdwi"), deemed_monthly),
                label=f"Income at or below {pct(standards.number('qdwi'))}",
                reason_fail=INCOME_OVER,
            ),
            qdwi_resources,
        )
    decided = ctx.any_of("In a Medicare Savings Program group", *groups.values())
    if decided.outcome is Outcome.FAIL:
        return ctx.all_of("Medicare Savings Program groups", *_counted(own, income), decided)
    ok = (Outcome.PASS, Outcome.PENDING_VERIFICATION)
    eligible = [g for g in groups if groups[g].outcome in ok]
    undecided = [g for g in groups if groups[g].outcome is Outcome.UNKNOWN]
    values = [
        ctx.derive("eligible_groups", lambda *_: eligible, monthly),
        ctx.derive("undecided_groups", lambda *_: undecided, monthly),
    ]
    return ctx.all_of(
        "Medicare Savings Program groups",
        *_counted(own, income),
        decided,
        ctx.establish("Groups", *values),
    )


def _counted(own: Criterion, deemed: Criterion) -> tuple[Criterion, ...]:
    """The income counted: the applicant's own, and with deeming when that differs."""
    return (own,) if own is deemed else (own, deemed)


class MspMonthFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    coverage: MspFacts


@rule(
    id="msp.coverage_month",
    version=1,
    program=Program.MSP,
    citation=Citation(
        source="Social Security Act 1902(a)(34), 1902(e)(8), 1905(a); 42 CFR 435.915(a); "
        "210-RICR-40-05-1 section 1.7.2(A)(1)(b), (e), (A)(3)(b), (d)",
        url=RICR,
    ),
    # The earliest application date whose retroactive months all fall under the resource rule
    # in force (abd.countable_resources, from 2026-03-19).
    effective=date(2026, 6, 19),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={NOT_THIS_MONTH: "No Medicare Savings Program group can cover this month"},
)
def msp_coverage_month(ctx: RuleContext, facts: MspMonthFacts) -> Criterion:
    """Medicare Savings Program for a month

    Decides which Medicare Savings Program covers a month, given when the person applied. QMB
    begins the month after the application, never earlier. SLMB, QI and QDWI can begin in the
    month of application and reach back up to three months before it (two for applications from
    January 2027); QI covers months of the calendar year of the application only. Someone who
    qualifies for more than one group is placed in the one that pays for the most: QMB, then
    SLMB, then QI, then QDWI.
    """
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    back = months_before(month, ctx.on)
    reach = ctx.parameter("msp.retroactive_months")
    groups = ctx.apply(msp_coverage_group, facts.coverage)
    eligible_v, undecided_v = groups.find("eligible_groups"), groups.find("undecided_groups")
    if groups.outcome is Outcome.FAIL or eligible_v is None or undecided_v is None:
        return ctx.all_of("Medicare Savings Program for the month", groups)
    when = ctx.input("months_before_application", back, "derived")
    timing: dict[str, Criterion] = {}
    for g in GROUPS:
        if g not in eligible_v.value and g not in undecided_v.value:
            continue
        allowed = int(reach.number(g))
        checks = [
            ctx.compare(
                when,
                "<=",
                allowed - 1 if g == "qmb" else allowed,
                label="Month after the month of application"
                if g == "qmb"
                else f"No more than {allowed} months before the month of application",
            )
        ]
        if g == "qi":
            year = ctx.input("same_calendar_year", month.year == ctx.on.year, "derived")
            checks.append(ctx.is_true(year, label="In the calendar year of the application"))
        timing[g] = ctx.all_of(LABELS[g], *checks)
    covered = [g for g in timing if timing[g].outcome is Outcome.PASS]
    decided = ctx.any_of(
        "A group can cover the month", *timing.values(), reason_fail=NOT_THIS_MONTH
    )
    if not covered:
        return ctx.all_of("Medicare Savings Program for the month", groups, decided)
    # Placed in the first group that can cover the month, unless that one is still undecided.
    placed = None if covered[0] in undecided_v.value else covered[0]
    group = ctx.derive("msp_group", lambda *_: placed, when)
    result = ctx.establish("Placement", group)
    if placed is None:
        return ctx.all_of("Medicare Savings Program for the month", groups, result)
    return ctx.all_of("Medicare Savings Program for the month", groups, decided, result)
