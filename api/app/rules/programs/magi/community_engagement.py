"""Medicaid community engagement, the work requirement of the adult group (#46): Social Security
Act 1902(xx), added by P.L. 119-21 section 71119; 42 CFR 435.550-435.560 (CMS-2454-IFC, 91 FR
33348, June 3, 2026). docs/architecture/community-engagement.md.

``magi.community_engagement`` decides, for one person in the adult group, whether they are
excluded from the requirement (435.554), or showed community engagement, or are deemed to have
shown it (435.552, 435.553, 435.555), for the months it is assessed for (435.556).
``magi.community_engagement_noncompliance`` says what follows when they did not (435.558): a
notice of noncompliance and 30 days to answer it, during which someone already covered stays
covered, and nothing decided against anyone while the hold-harmless period lasts.
``magi.application`` (version 2, from January 1, 2027, 435.559(a)) uses both for a person it
places in the adult group.

What nobody has said is not a "no" here, but it shows nothing either: the regulation's answer to
what the agency cannot verify is the notice of noncompliance and its 30 days (435.558(b)), not a
missing fact.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, InputUse, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeItem, as_reported
from app.rules.programs.snap.certification import add_months

IFR = "https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm"
NOT_SHOWN = "MAGI-CE-NOT-SHOWN"
REASONS = {
    NOT_SHOWN: "Community engagement was not shown for the months assessed, and no exclusion or "
    "exception applies"
}
# From version 2 on, which of the two it was (#364): CMS asks for them separately.
NOT_MET = "MAGI-CE-NOT-MET"
NOT_ANSWERED = "MAGI-CE-NOT-ANSWERED"
REASONS_V2 = {
    NOT_MET: "What is on record for every month assessed does not meet community engagement, and "
    "no exclusion or exception applies",
    NOT_ANSWERED: "What was needed to decide community engagement for the months assessed was not "
    "given, and no exclusion or exception applies",
}
# The first benefit month of version 2. Nobody can be denied for community engagement on an
# application or a renewal for an earlier month: they are held harmless.
TOLD_APART = date(2027, 7, 1)
ADULT = "expansion_adult"
# What a decision concluded about community engagement, shown at the top of a determination.
RESULT = "community_engagement"  # excluded, shown, not_assessed, not_shown, held_harmless
ASSESSMENT = "community_engagement_assessment"  # application, renewal, change, none
MONTHS = "community_engagement_months"  # the months assessed, oldest first
EXCLUDED_AS = "community_engagement_excluded_as"  # the exclusions that apply
DUE = "community_engagement_due"  # the last day to answer the notice of noncompliance
ANSWERED = "community_engagement_answered"  # every month assessed is settled by what is on record
ASKED = "community_engagement_asked"  # this decision's notice is a notice of noncompliance
CONCLUSIONS = (RESULT, ASSESSMENT, MONTHS, EXCLUDED_AS, DUE, ASKED)
A_MONTH_OF_HOURS = Decimal(744)  # 31 days of 24 hours: more can't be true
Kind = Literal["application", "renewal", "change", "none"]
Enrolled = Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"]


class Exclusion(StrEnum):
    """The specified excluded individuals (42 CFR 435.554(c)). Someone pregnant is never in the
    adult group, so only postpartum is asked."""

    FORMER_FOSTER_YOUTH = "former_foster_youth"  # (c)(1)
    INDIAN = "indian"  # (c)(2), as 447.51 defines it
    # (c)(3): a parent, guardian, caretaker relative or family caregiver of a dependent child
    # (13 or under) or of a disabled individual, as (a) defines each.
    CAREGIVER = "caregiver"
    DISABLED_VETERAN = "disabled_veteran"  # (c)(4): a disability rated as total
    MEDICALLY_FRAIL = "medically_frail"  # (c)(5)
    TANF_COMPLIANT = "tanf_compliant"  # (c)(6): complying with RI Works work rules
    SNAP_WORK_REGISTRANT = "snap_work_registrant"  # (c)(7): in a SNAP household, not exempt
    TREATMENT_PROGRAM = "treatment_program"  # (c)(8): drug or alcohol treatment
    INMATE = "inmate"  # (c)(9)
    POSTPARTUM = "postpartum"  # (c)(10)


class Hardship(StrEnum):
    """The short-term hardship events of 42 CFR 435.555(d), offered as the State elects."""

    INPATIENT = "inpatient"  # (d)(1)
    DISASTER = "disaster"  # (d)(2)
    HIGH_UNEMPLOYMENT = "high_unemployment"  # (d)(3)
    MEDICAL_TRAVEL = "medical_travel"  # (d)(4)


class Said(BaseModel):
    """One yes or no, with where it comes from. Not given: nobody has said."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: bool
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    fact_id: uuid.UUID | None = None


class EngagementMonth(BaseModel):
    """What is on record for one month. Hours are the month's; ``weekly_work_hours`` is the
    weekly average another record gives (hourly pay), made monthly by the rule. ``income``: the
    person's own income in force that month; ``preceding_income``: theirs in each month before
    it, the nearest first, for a seasonal worker's average. ``excluded``: exclusions that held for
    part or all of the month; ``medicare``: Medicare Part A or B for part or all of it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    month: date
    work_hours: Decimal | None = Field(default=None, ge=0, le=A_MONTH_OF_HOURS)
    weekly_work_hours: Decimal | None = Field(default=None, ge=0, le=168)
    community_service_hours: Decimal | None = Field(default=None, ge=0, le=A_MONTH_OF_HOURS)
    work_program_hours: Decimal | None = Field(default=None, ge=0, le=A_MONTH_OF_HOURS)
    education: Enrolled | None = None
    credit_hours: Decimal | None = Field(default=None, ge=0, le=60)
    class_hours: Decimal | None = Field(default=None, ge=0, le=A_MONTH_OF_HOURS)
    income: list[IncomeItem] = Field(default_factory=list)
    preceding_income: list[list[IncomeItem]] = Field(default_factory=list)
    hardship: list[Hardship] = Field(default_factory=list)
    excluded: list[Exclusion] = Field(default_factory=list)
    medicare: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    fact_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _first_of_the_month(self) -> Self:
        if self.month.day != 1:
            raise ValueError("a month is given by its first day")
        return self


class Enrollment(BaseModel):
    """The eligibility period that stood for the person in a MAGI group: from ``start``, its
    first month, to ``end``, the first day after it, when its renewal is due."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: date
    end: date
    group: str


class NoticeGiven(BaseModel):
    """A notice of noncompliance given on ``given_on`` for the months assessed then."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    months: list[date]
    given_on: date


class EngagementFacts(BaseModel):
    """One person in the adult group. ``exclusions``: what is on record at the decision;
    ``children_ages``: the ages of the children they are a parent of and live with;
    ``nineteen_on``: their 19th birthday; ``seasonal_worker``: whether they work seasonally (26
    U.S.C. 45R(d)(5)(B)); ``notices``: notices of noncompliance they were given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    enrollment: Enrollment | None = None
    exclusions: dict[Exclusion, Said] = Field(default_factory=dict)
    children_ages: list[int] = Field(default_factory=list)
    nineteen_on: date | None = None
    seasonal_worker: Said | None = None
    months: list[EngagementMonth] = Field(default_factory=list)
    notices: list[NoticeGiven] = Field(default_factory=list)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


def months_between(start: date, end: date) -> list[date]:
    """The first days of the months from ``start``'s up to, not including, ``end``'s."""
    found, month = [], start.replace(day=1)
    while month < end.replace(day=1):
        found.append(month)
        month = add_months(month, 1)
    return found


def assessment(
    enrollment: Enrollment | None, month: date, application_date: date, before: int
) -> tuple[Kind, list[date]]:
    """Which assessment a decision for ``month`` is, and the months it looks at (42 CFR
    435.556(a)): the ``before`` months before the month of application, for someone applying;
    the months of the period that stood, at its renewal (435.556(a)(2)(i)); the months of it so
    far, for someone who joins the adult group from another MAGI group during it
    (435.556(a)(2)(iii)). Someone already in the adult group during their period is not assessed
    again until renewal (435.556(a)(2), 435.559(c))."""
    if enrollment is not None and enrollment.start < month < enrollment.end:
        if enrollment.group == ADULT:
            return "none", []
        return "change", months_between(enrollment.start, month)
    if enrollment is not None and enrollment.end == month:
        return "renewal", months_between(enrollment.start, enrollment.end)
    applied = application_date.replace(day=1)
    return "application", [add_months(applied, -n) for n in range(before, 0, -1)]


@rule(
    id="magi.community_engagement",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(xx); 42 CFR 435.551-435.556 (CMS-2454-IFC, 91 FR "
        "33348); Massachusetts v. Oz (D. Mass., October 29, 2026)",
        url=IFR,
    ),
    effective=date(2027, 1, 1),
    until=TOLD_APART,  # version 2 tells not met from not answered
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons=REASONS,
)
def magi_community_engagement(ctx: RuleContext, facts: EngagementFacts) -> Criterion:
    """Community engagement

    From January 1, 2027, an adult in the adult group, 19 to 64, has to show community
    engagement unless excluded. Excluded are former foster youth; American Indians and Alaska
    Natives; parents, guardians, caretaker relatives and family caregivers of a child 13 or
    under or of a disabled person; veterans with a disability rated as total; people who are
    medically frail; people complying with RI Works work rules, or in a SNAP household and not
    exempt from SNAP's work requirement; people in drug or alcohol treatment; inmates; and people
    who are postpartum. Since Massachusetts v. Oz a medically frail person does not also have to
    show that their condition keeps them from complying.

    A month is shown with 80 hours of work, community service or a work program, or of them
    together with school taken less than half time; with school at least half time; with income
    of at least the federal minimum wage times 80 hours; or, for a seasonal worker, with that much
    on average over the six months before. A month is deemed shown for someone who, for any part
    of it, was under 19, had Medicare or was excluded; who was an inmate in the three months
    before it; or who had a short-term hardship the State offers (an inpatient stay, a declared
    disaster, travel for serious medical care).

    Someone applying shows it for the month before the month of application. At renewal, any one
    month since the period began is enough. Someone already in the adult group is not assessed
    again until their renewal; someone who joins it from another group during a period is
    assessed on the months of it so far.
    """
    return _assess(ctx, facts, tell_apart=False)


@rule(
    id="magi.community_engagement",
    version=2,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1902(xx); 42 CFR 435.551-435.556, 435.562(d) (CMS-2454-IFC, "
        "91 FR 33348); Massachusetts v. Oz (D. Mass., October 29, 2026)",
        url=IFR,
    ),
    effective=TOLD_APART,
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons=REASONS_V2,
)
def magi_community_engagement_v2(ctx: RuleContext, facts: EngagementFacts) -> Criterion:
    """Community engagement, not met told from not answered

    An adult in the adult group, 19 to 64, has to show community engagement unless excluded. Who
    is excluded, what shows a month, what deems it shown and which months are assessed are as in
    version 1.

    When it is not shown, this version also says which it was, because CMS asks for the two
    separately (42 CFR 435.562(d)). It was not met when what is on record settles it: every month
    assessed has an answer, whenever it was given, none of them is enough, and nothing waits for
    proof. Otherwise it was not answered: a month nobody said anything about, school less than
    half time without its hours, or something said that still has to be proved.
    """
    return _assess(ctx, facts, tell_apart=True)


def _assess(ctx: RuleContext, facts: EngagementFacts, *, tell_apart: bool) -> Criterion:
    """Both versions. ``tell_apart``: version 2, which says whether it was not met or not
    answered."""
    ctx.input("person", facts.person, facts.source)
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    applied = ctx.date(RelevantDate.APPLICATION_DATE)
    before = int(ctx.parameter("magi.community_engagement.months_before_application").number())
    kind, assessed = assessment(facts.enrollment, month, applied, before)
    which = ctx.input(ASSESSMENT, kind, "derived")
    months = ctx.input(MONTHS, [m.isoformat() for m in assessed], "derived")
    excluded, named = _excluded(ctx, facts)
    if named:
        result = ctx.input(RESULT, "excluded", "derived")
        return ctx.all_of(
            "Community engagement", excluded, ctx.establish("Result", which, months, result)
        )
    considered = ctx.alongside("No exclusion applies", *excluded.children)
    if kind == "none":
        result = ctx.input(RESULT, "not_assessed", "derived")
        return ctx.all_of(
            "Community engagement",
            considered,
            ctx.establish("Not assessed again until renewal", which, months, result),
        )
    on_record = {m.month: m for m in facts.months}
    each = [_month(ctx, facts, on_record.get(m) or EngagementMonth(month=m)) for m in assessed]
    if kind == "application":
        asked = before
    else:
        asked = int(ctx.parameter("magi.community_engagement.months_at_renewal").number())
    # Months that haven't happened can't be asked for: a change in a period's first month has
    # none before it, and none required (435.556(a)(2)(iii)).
    required = ctx.input("months_required", min(asked, len(assessed)), "derived")
    shown = ctx.derive(
        "months_shown", lambda *_: sum(c.outcome is Outcome.PASS for c in each), months
    )
    reason = NOT_SHOWN
    settled: list[Criterion] = []
    if tell_apart and shown.value < required.value:
        complete = all(
            c.outcome is Outcome.PASS
            or (c.outcome is Outcome.FAIL and m in on_record and _answered(on_record[m]))
            for m, c in zip(assessed, each, strict=True)
        )
        answered = ctx.derive(ANSWERED, lambda _: complete, months)
        settled.append(ctx.establish("Every month assessed was answered", answered))
        reason = NOT_MET if complete else NOT_ANSWERED
    enough = ctx.compare(shown, ">=", required, label="enough_months", reason_fail=reason)
    passed = enough.outcome is Outcome.PASS
    result = ctx.input(RESULT, "shown" if passed else "not_shown", "derived")
    return ctx.all_of(
        "Community engagement",
        considered,
        ctx.alongside("Months assessed", *each) if each else ctx.establish("Months", months),
        *settled,
        enough,
        ctx.establish("Result", which, months, result),
    )


def _answered(said: EngagementMonth) -> bool:
    """Whether the person's answer about a month is on record, whole enough to settle it. The
    income and the weekly hours of other records are no answer of theirs. School less than half
    time counts by its hours, so without them the answer is not whole."""
    if said.education == "less_than_half_time" and (
        said.credit_hours is None and said.class_hours is None
    ):
        return False
    return bool(said.hardship) or any(
        value is not None
        for value in (
            said.work_hours,
            said.community_service_hours,
            said.work_program_hours,
            said.education,
        )
    )


def _excluded(ctx: RuleContext, facts: EngagementFacts) -> tuple[Criterion, list[str]]:
    """The exclusions of 42 CFR 435.554(c) on record, and those that apply: said, or worked out
    from the household (a parent of a child 13 or under living with them)."""
    oldest = int(ctx.parameter("magi.community_engagement.dependent_child_age").number())
    steps: list[Criterion] = []
    applies: list[str] = []
    for kind in Exclusion:
        said = facts.exclusions.get(kind)
        if said is None:
            continue
        used = ctx.input(f"excluded_{kind.value}", said.value, said.source, fact_id=said.fact_id)
        steps.append(ctx.is_true(used, label=kind.value))
        if said.value:
            applies.append(kind.value)
    if facts.children_ages:
        ages = ctx.input("ages_of_children_living_with_them", facts.children_ages, facts.source)
        young = ctx.derive(
            "parent_of_a_dependent_child", lambda a: any(x <= oldest for x in a), ages
        )
        steps.append(ctx.is_true(young, label="parent_of_a_dependent_child"))
        if young.value:
            applies.append(Exclusion.CAREGIVER.value)
    if not applies:
        return Criterion("Excluded", Outcome.FAIL, children=tuple(steps)), []
    named = sorted(set(applies))
    found = ctx.input(EXCLUDED_AS, named, "derived")
    passing = [s for s in steps if s.outcome is Outcome.PASS]
    return ctx.all_of("Excluded", *passing, ctx.establish("Exclusions", found)), named


def _month(ctx: RuleContext, facts: EngagementFacts, said: EngagementMonth) -> Criterion:
    """Whether one month was shown, or is deemed shown. Each way is shown; one is enough."""
    m = said.month
    tag = m.strftime("%Y-%m")
    hours_needed = ctx.parameter("magi.community_engagement.hours").number()
    wage = ctx.parameter("snap.federal_minimum_wage").number()
    floor = ctx.input(f"income_needed[{tag}]", wage * hours_needed, "derived")
    ways: list[Criterion] = []
    proof = _needs_proof(ctx, said)

    def deemed(name: str, value: bool, source: EvidenceSource | str) -> None:
        ways.append(ctx.is_true(ctx.input(f"{name}[{tag}]", value, source), label=name))

    # Deemed (435.553): under 19, Medicare or excluded for part of the month (a)(1), (2), (4);
    # an inmate in the three months ending on its first day (b); a hardship the State offers
    # (435.555).
    if facts.nineteen_on is not None and facts.nineteen_on > m:
        deemed("under_19", True, facts.source)
    if said.medicare:
        deemed("medicare", True, facts.source)
    if said.excluded:
        deemed("excluded_in_month", True, facts.source)
    span = int(ctx.parameter("magi.community_engagement.inmate_months").number())
    if any(
        Exclusion.INMATE in earlier.excluded
        for earlier in facts.months
        if add_months(m, -span) <= earlier.month < m
    ):
        deemed("recent_inmate", True, facts.source)
    if said.hardship:
        elected = ctx.parameter("magi.community_engagement.hardship_events")
        events = ctx.input(
            f"hardship[{tag}]", [h.value for h in said.hardship], said.source, verify=proof
        )
        offered = ctx.derive(
            f"hardship_offered[{tag}]", lambda e: any(elected.flag(h) for h in e), events
        )
        ways.append(ctx.is_true(offered, label="hardship_offered"))
    # Shown (435.552).
    income = _income(ctx, said.income)
    earned = ctx.input(f"income[{tag}]", income, said.source)
    ways.append(ctx.compare(earned, ">=", floor, label="income_of_80_hours"))
    if said.education is not None:
        school = ctx.input(
            f"education[{tag}]", said.education, said.source, verify=proof, fact_id=said.fact_id
        )
        half = ctx.derive(
            f"school_half_time[{tag}]", lambda e: e in ("half_time", "full_time"), school
        )
        ways.append(ctx.is_true(half, label="school_half_time"))
    seasonal = facts.seasonal_worker
    if seasonal is not None and seasonal.value and said.preceding_income:
        many = int(ctx.parameter("magi.community_engagement.seasonal_months").number())
        total = sum((_income(ctx, items) for items in said.preceding_income[:many]), Decimal(0))
        worker = ctx.input("seasonal_worker", True, seasonal.source, fact_id=seasonal.fact_id)
        mean = ctx.derive(f"average_income[{tag}]", lambda _: total / many, worker)
        ways.append(ctx.compare(mean, ">=", floor, label="seasonal_average_income"))
    ways.append(_hours(ctx, said, tag, income, wage, hours_needed, proof))
    return ctx.any_of(f"Month {tag}", *ways)


def _hours(
    ctx: RuleContext,
    said: EngagementMonth,
    tag: str,
    income: Decimal,
    wage: Decimal,
    needed: Decimal,
    proof: bool,
) -> Criterion:
    """The month's hours of work, community service and work programs, and of school taken less
    than half time, added together (435.552(a)(5), (d), (e)). Weekly hours of work are made
    monthly with the weeks in a month; with no hours of work on record, and the State's option
    taken, they are the month's income divided by the minimum wage (435.552(e)(2))."""
    conversion = ctx.parameter("magi.community_engagement.education_hours")
    weeks = conversion.number("weeks_per_month")
    parts: list[InputUse] = []
    work, told = said.work_hours, proof
    if work is None and said.weekly_work_hours is not None:
        work, told = said.weekly_work_hours * weeks, False  # from the income records
    if (
        work is None
        and income > 0
        and ctx.parameter("magi.community_engagement.hours_from_income").flag()
    ):
        work, told = income / wage, False
    if work is not None:
        parts.append(
            ctx.input(f"work_hours[{tag}]", work, said.source, verify=told, fact_id=said.fact_id)
        )
    for name, value in (
        ("community_service_hours", said.community_service_hours),
        ("work_program_hours", said.work_program_hours),
    ):
        if value is not None:
            parts.append(
                ctx.input(f"{name}[{tag}]", value, said.source, verify=proof, fact_id=said.fact_id)
            )
    if said.education == "less_than_half_time":
        school = said.class_hours
        if said.credit_hours is not None:
            per_credit = conversion.number("weekly_hours_per_credit_hour")
            school = said.credit_hours * per_credit * weeks
        if school is not None:
            parts.append(ctx.input(f"school_hours[{tag}]", school, said.source, verify=proof))
    total = ctx.derive(f"hours[{tag}]", lambda *h: sum(h, Decimal(0)), *parts)
    floor = ctx.input(f"hours_needed[{tag}]", needed, "derived")
    return ctx.compare(total, ">=", floor, label="hours_of_engagement")


def _needs_proof(ctx: RuleContext, said: EngagementMonth) -> bool:
    """Whether what the person only said about a month needs documentation: decided after the
    day their word is accepted until (42 CFR 435.557(b)(2))."""
    if said.source is not EvidenceSource.SELF_ATTESTED:
        return False
    through = ctx.parameter("magi.community_engagement.attestation_accepted_through").text()
    return ctx.date(RelevantDate.DECISION_DATE) > date.fromisoformat(through)


def _income(ctx: RuleContext, items: list[IncomeItem]) -> Decimal:
    """A person's monthly MAGI-based income from the items given (435.552(f)(2)): what MAGI
    excludes (435.603(e)) is left out, and a lump sum counts only in the month received."""
    treatment = ctx.parameter("magi.income.treatment")
    total = Decimal(0)
    for item in items:
        how = treatment.text(item.kind.value)
        if how == "excluded" or (how == "month_received" and not item.received_this_month):
            continue
        total += as_reported(ctx, item)[1]
    return total


class NoncomplianceFacts(BaseModel):
    """What follows for someone who did not show community engagement: the assessment it was
    (``kind``, ``months``), the end of the period that stood, for a renewal, and the notices of
    noncompliance they were given. ``answered``: whether what is on record settled every month
    assessed, read from version 2 on."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Kind
    months: list[date]
    period_end: date | None = None
    answered: bool | None = None
    notices: list[NoticeGiven] = Field(default_factory=list)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="magi.community_engagement_noncompliance",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.558; Social Security Act 1902(xx)(5); CMS State Medicaid Director "
        "Letter #26-006",
        url=IFR,
    ),
    effective=date(2027, 1, 1),
    until=TOLD_APART,  # version 2 tells not met from not answered
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons=REASONS,
)
def community_engagement_noncompliance(ctx: RuleContext, facts: NoncomplianceFacts) -> Criterion:
    """Noncompliance with community engagement

    Someone who did not show community engagement, or that it does not apply to them, is first
    given a notice of noncompliance. They have 30 days from receiving it, taken to be five days
    after it was given, to show either. Until then nothing is decided against them: an
    application waits, and coverage someone has continues. Decided after the 30 days with
    nothing shown, the application is denied, or the coverage ends with advance notice.

    During the hold-harmless period, through June 30, 2027 (CMS State Medicaid Director Letter
    #26-006), community engagement is assessed and its result given, but nobody is denied or
    loses coverage for not showing it: an application received in it, a renewal begun in it (60
    days before it is due), or a change decided in it.
    """
    return _follow(ctx, facts, tell_apart=False)


@rule(
    id="magi.community_engagement_noncompliance",
    version=2,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.558, 435.562(d); Social Security Act 1902(xx)(5); CMS State Medicaid "
        "Director Letter #26-006",
        url=IFR,
    ),
    effective=TOLD_APART,
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons=REASONS_V2,
)
def community_engagement_noncompliance_v2(ctx: RuleContext, facts: NoncomplianceFacts) -> Criterion:
    """Noncompliance with community engagement, not met told from not answered

    The notice of noncompliance, the 30 days to answer it and the hold-harmless period are as in
    version 1. Decided after the 30 days with nothing shown, the application is denied, or the
    coverage ends with advance notice, for one of two reasons: community engagement was not met,
    when what is on record settled every month assessed, or it was not answered, when anything
    needed to decide it never came. An answer given only in part is not answered.
    """
    return _follow(ctx, facts, tell_apart=True)


def _follow(ctx: RuleContext, facts: NoncomplianceFacts, *, tell_apart: bool) -> Criterion:
    """Both versions, as ``_assess``."""
    decided = ctx.date(RelevantDate.DECISION_DATE)
    applied = ctx.date(RelevantDate.APPLICATION_DATE)
    through = ctx.parameter("magi.community_engagement.hold_harmless_through")
    if facts.kind == "renewal":
        assert facts.period_end is not None  # noqa: S101 (a renewal has a period)
        lead = int(ctx.parameter("magi.renewal.notice_days").number())
        begun = ctx.input("renewal_begun_on", facts.period_end - timedelta(days=lead), "derived")
    elif facts.kind == "change":
        begun = ctx.input("decision_date", decided, "derived")
    else:
        begun = ctx.input("application_date", applied, "derived")
    last = ctx.input("hold_harmless_through", date.fromisoformat(through.text()), "derived")
    harmless = ctx.compare(begun, "<=", last, label="held_harmless")
    if harmless.outcome is Outcome.PASS:
        result = ctx.input(RESULT, "held_harmless", "derived")
        return ctx.all_of(
            "Noncompliance", harmless, ctx.establish("Nothing decided against anyone", result)
        )
    ruled_out = ctx.alongside("Not held harmless", harmless)
    # The clock runs from the first notice for these months: another doesn't restart it.
    given = [n.given_on for n in facts.notices if n.months == facts.months]
    first = ctx.input("noncompliance_notice_on", min(given, default=None), facts.source)
    if first.missing:
        asked = ctx.input(ASKED, True, "derived")
        return ctx.all_of(
            "Noncompliance",
            ruled_out,
            ctx.establish("A notice of noncompliance, with this decision", asked, first),
        )
    receipt = int(ctx.parameter("magi.community_engagement.notice_receipt_days").number())
    days = int(ctx.parameter("magi.community_engagement.noncompliance_days").number())
    due = ctx.derive(DUE, lambda d: d + timedelta(days=receipt + days), first)
    on = ctx.input("decision_date", decided, "derived")
    reason = NOT_SHOWN
    if tell_apart:
        answered = ctx.input(ANSWERED, facts.answered, "derived")
        reason = NOT_MET if answered.value else NOT_ANSWERED
    within = ctx.compare(on, "<=", due, label="within_days_to_answer", reason_fail=reason)
    if within.outcome is not Outcome.PASS:
        return ctx.all_of("Noncompliance", ruled_out, within)
    answer = ctx.input("community_engagement_answer", None, facts.source)
    asked = ctx.input(ASKED, True, "derived")
    return ctx.all_of(
        "Noncompliance",
        ruled_out,
        within,
        ctx.establish("Waiting for an answer to the notice", asked, due, answer),
    )
