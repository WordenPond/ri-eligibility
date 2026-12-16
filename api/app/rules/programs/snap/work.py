"""SNAP work registration and the time limit for able-bodied adults without dependents
(7 U.S.C. 2015(d)(2), (o) as amended by P.L. 119-21 section 10102; 7 CFR 273.7(b);
218-RICR-20-00-1 sections 1.11.1, 1.11.9).

``snap.work_registration`` decides whether a person is exempt from work registration or must
register. ``snap.abawd_time_limit`` decides whether a person may take part in the benefit
month: someone 18 through 64 who is not excepted gets three countable months in Rhode Island's
fixed 36-month period unless they work or take part in a work program 20 hours a week. A person
who fails is recorded on ``snap.household`` as ``ineligibility: abawd_time_limit``.

``snap.work_sanction`` decides whether a registrant is presently disqualified for refusing or
failing without good cause to comply with a work requirement, or for voluntarily quitting a job
of 30 hours a week or more, or reducing hours below that, without good cause (7 CFR 273.7(f),
(j); 218-RICR-20-00-1 sections 1.11.5, 1.11.7, 1.11.8). A person who fails is recorded on
``snap.household`` as ``ineligibility: work_requirement``, the same as a disqualification found
on a records check.

Whether Rhode Island disqualifies the rest of the household when its head is sanctioned is open
(#219); this rule decides the sanctioned person only.
"""

from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import (
    Criterion,
    InputUse,
    Outcome,
    Program,
    Recorded,
    RelevantDate,
    RuleContext,
    rule,
)
from app.rules.programs.magi.household import Ref
from app.rules.programs.snap.certification import add_months

TIME_LIMIT = "SNAP-ABAWD-TIME-LIMIT"
WORK_SANCTION = "SNAP-DISQ-WORK"
STATUTORY = "Exempt under 7 U.S.C. 2015(d)(2)"
SHOWN_UNFIT = "Unfit, as disability benefits show"


class SnapWorkFacts(BaseModel):
    """``None`` means nobody has answered. It is never taken for a "no"."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    age: int | None = Field(default=None, ge=0)
    head_of_household: bool = False
    # School, training or eligible student
    in_school_or_training_half_time: bool | None = False
    unfit: bool | None = False  # physically or mentally unfit for employment
    disabled: bool | None = False  # receives benefits for a disability (``snap.disability``)
    complying_with_tanf_work: bool | None = False  # RI Works employment plan
    # Ages of the dependents in this person's care
    responsible_for_child_ages: list[int] | None = Field(default_factory=list)
    cares_for_incapacitated: bool | None = False
    unemployment_compensation: bool | None = False  # receiving it, or applied and complying
    treatment_program: bool | None = False  # drug or alcohol treatment and rehabilitation
    # Paid work, weekly average
    weekly_work_hours: Decimal | None = Field(default=Decimal(0), ge=0)
    weekly_earnings: Decimal | None = Field(default=Decimal(0), ge=0)
    ssi_joint_applicant: bool | None = False  # applying for SSI and SNAP together
    # The time limit
    household_member_ages: list[int] = Field(default_factory=list)  # every other member
    pregnant: bool | None = False
    indian: bool | None = False  # Indian, Urban Indian or California Indian (IHCIA)
    waived_area: bool | None = False  # lives where the time limit is waived
    # Work without pay, or for goods or services: it counts for the time limit only
    unpaid_work_hours: Decimal | None = Field(default=Decimal(0), ge=0)
    # WIOA, Trade Act, E&T
    work_program_hours: Decimal | None = Field(default=Decimal(0), ge=0)
    workfare: bool | None = False  # complying with workfare or E&T work experience
    # Months already counted against the limit, here or in another state.
    countable_months: list[date] | None = Field(default_factory=list)
    worked_80_hours_in_30_days: bool | None = False  # regains eligibility
    lost_regaining_work: bool | None = False  # lost the work that regained eligibility
    extension_months: list[date] = Field(default_factory=list)  # months already extended
    full_month: bool = True  # receives a full month's benefits (not a prorated first month)
    # The records behind the answers, by name. The time limit wants some of them verified.
    evidence: dict[str, Recorded] = Field(default_factory=dict)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="snap.work_registration",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 U.S.C. 2015(d)(2); 7 CFR 273.2(f)(4)(iv), 273.7(b)(1); 218-RICR-20-00-1 "
        "section 1.11.1",
        url="https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.7",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_work_registration(ctx: RuleContext, facts: SnapWorkFacts) -> Criterion:
    """SNAP work registration

    Everyone must register for work unless exempt: under 16 or 60 or older; 16 or 17 and not
    the head of household, or in school or training half time; unfit to work; complying with
    RI Works work rules; caring for a child under 6 or an incapacitated person; receiving
    unemployment compensation; in drug or alcohol treatment; working 30 hours a week or
    earning the federal minimum wage for 30 hours; a student; or applying for SSI and SNAP
    together.

    An answer that another source contradicts is settled first, unless another exemption is
    enough without it.
    """
    limits = ctx.parameter("snap.work.registration")
    weekly = limits.number("weekly_hours")
    floor = ctx.parameter("snap.federal_minimum_wage").number() * weekly
    ctx.input("person", facts.person, facts.source)
    age = ctx.input("age", facts.age, facts.source)
    head = ctx.input("head_of_household", facts.head_of_household, facts.source)

    def answer(name: str, value: object) -> InputUse:
        return ctx.answer(name, value, facts.source, facts.evidence, helps=False)

    school = answer("in_school_or_training_half_time", facts.in_school_or_training_half_time)
    in_care = facts.responsible_for_child_ages
    children = ctx.input(
        "responsible_for_child_ages", None if in_care is None else sorted(in_care), facts.source
    )
    hours = answer("weekly_work_hours", facts.weekly_work_hours)
    earnings = answer("weekly_earnings", facts.weekly_earnings)
    # Enough hours or enough earnings will do, so the other need not be known or settled.
    enough = [
        used
        for used, least in ((hours, weekly), (earnings, floor))
        if not used.missing and used.value >= least
    ]
    enough = [used for used in enough if not used.unverified] or enough

    def flag(name: str, value: bool | None, label: str) -> Criterion:
        return ctx.is_true(answer(name, value), label=label)

    def age_exempt(a: int, h: bool) -> bool:
        # 16 or 17 in school or training half time is exempt as a student (below).
        if a < limits.number("exempt_under") or a >= limits.number("exempt_from"):
            return True
        return a < limits.number("conditional_under") and not h

    # The exemptions of 7 U.S.C. 2015(d)(2), which also except a person from the time limit.
    statutory = ctx.any_of(
        STATUTORY,
        flag(
            "complying_with_tanf_work",
            facts.complying_with_tanf_work,
            "Complying with RI Works work rules",
        ),
        flag(
            "unemployment_compensation",
            facts.unemployment_compensation,
            "Receiving unemployment compensation",
        ),
        ctx.is_true(
            ctx.derive(
                "cares_for_child_under_6",
                lambda c: any(a < limits.number("child_under") for a in c),
                children,
            ),
            label="Caring for a child under 6",
        ),
        flag(
            "cares_for_incapacitated",
            facts.cares_for_incapacitated,
            "Caring for an incapacitated person",
        ),
        ctx.is_true(school, label="Student or trainee at least half time"),
        # The label covers both, because a trace is no place to reveal substance use treatment.
        flag(
            "treatment_program",
            facts.treatment_program,
            "In a treatment program, or exempt for another reason not recorded here",
        ),
        ctx.is_true(
            ctx.derive("works_30_hours", lambda *_: bool(enough), *(enough or (hours, earnings))),
            label="Working 30 hours a week or earning the minimum wage for 30",
        ),
    )
    exempt = ctx.any_of(
        "Exempt from work registration",
        ctx.is_true(
            ctx.derive("exempt_by_age", age_exempt, age, head),
            label="Under 16, 60 or older, or 16 or 17 and not the head or in school",
        ),
        flag("unfit", facts.unfit, "Physically or mentally unfit"),
        flag("disabled", facts.disabled, SHOWN_UNFIT),
        flag(
            "ssi_joint_applicant", facts.ssi_joint_applicant, "Applying for SSI and SNAP together"
        ),
        statutory,
    )
    decided = exempt.outcome is not Outcome.UNKNOWN
    registrant = ctx.derive(
        "work_registrant", lambda *_: exempt.outcome is Outcome.FAIL if decided else None
    )
    return ctx.any_of(
        "SNAP work registration", exempt, ctx.is_true(registrant, label="Registers for work")
    )


@rule(
    id="snap.abawd_time_limit",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 U.S.C. 2015(o) (P.L. 119-21 section 10102); 7 CFR 273.2(f)(1)(xiv)(A), "
        "(4)(iv); 218-RICR-20-00-1 section 1.11.9",
        url="https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={TIME_LIMIT: "Used the three months allowed without meeting the work requirement"},
)
def snap_abawd_time_limit(ctx: RuleContext, facts: SnapWorkFacts) -> Criterion:
    """SNAP time limit for able-bodied adults without dependents

    A person 18 through 64 can get SNAP for only three months in Rhode Island's 36-month period
    unless they work, for pay or not, or take part in a work program, 20 hours a week. Those
    hours have to be verified, and so does being unfit to work. The limit does not apply
    to someone unfit to work, pregnant, living with a household member under 14, an Indian,
    living in a waived area, or exempt from work registration. Working 80 hours in 30 days
    regains eligibility; losing that work allows up to three more months in a row, once.

    An answer that another source contradicts is settled first, unless something else is enough
    without it. That goes for the months already used as well.
    """
    registration = ctx.apply(snap_work_registration, facts)
    limits = ctx.parameter("snap.abawd.limits")
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    start = date.fromisoformat(ctx.parameter("snap.abawd.clock_start").text())
    period = int(limits.number("period_months"))
    weekly = limits.number("weekly_hours")
    ctx.input("person", facts.person, facts.source)
    age = ctx.input("age", facts.age, facts.source)
    members = ctx.input("household_member_ages", sorted(facts.household_member_ages), facts.source)
    statutory = next(c for c in registration.walk() if c.label == STATUTORY)

    def answer(name: str, value: object, *, proof: bool = False) -> InputUse:
        """``proof``: an answer that lifts the time limit only once it is verified."""
        return ctx.answer(name, value, facts.source, facts.evidence, helps=proof and bool(value))

    def flag(name: str, value: bool | None, label: str, *, proof: bool = False) -> Criterion:
        return ctx.is_true(answer(name, value, proof=proof), label=label)

    def in_period(months: list[date] | None) -> Any:  # None when nobody has said
        if months is None:
            return None
        # The clock in force contains the benefit month, so earlier months from its start. A
        # month counts once, even if two States report it.
        return len({(m.year, m.month) for m in months if start <= m < month})

    excepted = ctx.any_of(
        "Excepted from the time limit",
        ctx.is_true(
            ctx.derive(
                "outside_abawd_ages",
                lambda a: a < limits.number("subject_from") or a >= limits.number("subject_under"),
                age,
            ),
            label="Under 18 or 65 or older",
        ),
        flag("unfit", facts.unfit, "Physically or mentally unfit", proof=True),
        flag("disabled", facts.disabled, SHOWN_UNFIT, proof=True),  # 273.24(c)(2)(i)
        ctx.is_true(
            ctx.derive(
                "household_member_under_14",
                lambda m: any(a < limits.number("child_under") for a in m),
                members,
            ),
            label="A household member is under 14",
        ),
        flag("pregnant", facts.pregnant, "Pregnant"),
        flag("indian", facts.indian, "Indian, Urban Indian or California Indian"),
        flag("waived_area", facts.waived_area, "Lives in a waived area"),
        # Under 7 U.S.C. 2015(d)(2) only: being 60 or older, unfit (excepted above) or an SSI
        # joint applicant exempts from work registration but not from the time limit.
        statutory,
    )
    # Any combination of work, paid or not, and a work program (273.24(a)(1)(iii), (2)), or
    # workfare alone. Hours have to be verified (273.2(f)(1)(xiv)(A)), so verified ones are used
    # when they are enough.
    worked = {
        "weekly_work_hours": facts.weekly_work_hours,
        "unpaid_work_hours": facts.unpaid_work_hours,
        "work_program_hours": facts.work_program_hours,
    }
    unverified = {name for name, record in facts.evidence.items() if not record.accepted}
    ways = [
        way
        for count in range(1, len(worked) + 1)  # either alone if it is enough
        for way in combinations(worked, count)
        if sum(worked[name] or 0 for name in way) >= weekly
    ]
    if facts.workfare:
        ways.append(("workfare",))
    way = min(ways, key=lambda way: not unverified.isdisjoint(way), default=())
    answers = {
        name: ctx.answer(name, value, facts.source, facts.evidence, helps=name in way)
        for name, value in (worked | {"workfare": facts.workfare}).items()
    }
    unanswered = [answer for answer in answers.values() if answer.missing]
    used = [answers[name] for name in way] or [a for a in answers.values() if not a.missing]
    meets = ctx.any_of(
        "Works or is in a work program 20 hours a week",
        ctx.is_true(
            ctx.derive("meets_work_requirement", lambda *_: bool(way), *used),
            label="Enough hours, or workfare, on record",
        ),
        *(ctx.is_true(answer) for answer in unanswered),
    )
    counted = answer("countable_months_used", in_period(facts.countable_months))
    first_extended = min((m for m in facts.extension_months if start <= m < month), default=month)
    extension_ends = add_months(first_extended, int(limits.number("extension_months")))
    lost = answer("lost_regaining_work", facts.lost_regaining_work)
    if counted.missing or counted.unverified:
        # No more months can have been used than the period has had.
        elapsed = (month.year - start.year) * 12 + month.month - start.month
        if elapsed < limits.number("countable_months"):
            counted = ctx.derive("countable_months_at_most", lambda: elapsed)
    within = ctx.compare(
        counted, "<", limits.number("countable_months"), label="Countable months left"
    )
    allowed = ctx.any_of(
        "May take part this month",
        excepted,
        meets,
        within,
        flag(
            "worked_80_hours_in_30_days",
            facts.worked_80_hours_in_30_days,
            "Regained eligibility",
            proof=True,
        ),
        ctx.is_true(
            ctx.derive(
                "extension_month",
                lambda lw: lw and month < extension_ends,  # consecutive (273.24(e))
                lost,
            ),
            label="Extension after losing the work that regained eligibility",
        ),
        reason_fail=TIME_LIMIT,
    )
    # A month counts when the person is subject, falls short of the work requirement and gets
    # a full month's benefits (RICR 1.11.9(A)(2)).
    subject = None if excepted.outcome is Outcome.UNKNOWN else excepted.outcome is Outcome.FAIL
    conditions = [
        subject,
        {Outcome.PASS: False, Outcome.FAIL: True}.get(meets.outcome),  # falls short
        {Outcome.PASS: True, Outcome.FAIL: False}.get(within.outcome),
        facts.full_month,
    ]
    countable = False if False in conditions else None if None in conditions else True
    end = date(
        start.year + (start.month - 1 + period) // 12, (start.month - 1 + period) % 12 + 1, 1
    )
    values = [
        ctx.derive("subject_to_time_limit", lambda: subject),
        ctx.derive("countable_month", lambda: countable),
        ctx.derive(
            "time_limit_period",
            lambda: f"{start.isoformat()} to {(end - timedelta(days=1)).isoformat()}",
        ),
    ]
    # Whether this month will count matters for later months, not for taking part in this one,
    # so an open answer stays visible above without holding up the decision.
    known = [v for v in values if not v.missing]
    return ctx.all_of("SNAP time limit", allowed, ctx.establish("Time limit", *known))


class WorkViolation(BaseModel):
    """What a registrant did, if anything, that a work sanction can rest on. ``kind=None``
    means no violation is on record, never that nobody has checked: like the rest of SNAP's
    work rules, a registrant is not held to answer every exemption until something puts them
    in question. ``occurrence`` counts this kind of violation, including ones already served
    (273.7(f)(2), (j)(3)(vi)-(viii); RICR 1.11.5(B))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    kind: Literal["noncompliance", "voluntary_quit", "reduced_hours"] | None = None
    good_cause: bool | None = False
    occurrence: int | None = Field(default=None, ge=1)
    violation_date: date | None = None
    compliance_date: date | None = None  # cured by complying, or by the equivalent act (1.11.7)
    exempt: bool | None = False  # exempt from the work requirement when it happened (1.11.8(A))
    evidence: dict[str, Recorded] = Field(default_factory=dict)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="snap.work_sanction",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.7(f), (j); 218-RICR-20-00-1 sections 1.11.5, 1.11.7, 1.11.8",
        url="https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.7",
    ),
    effective=date(2026, 10, 27),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={WORK_SANCTION: "Disqualified for not meeting a work requirement"},
)
def snap_work_sanction(ctx: RuleContext, facts: WorkViolation) -> Criterion:
    """SNAP work sanction

    A registrant who refuses or fails without good cause to comply with a work requirement, or
    who voluntarily quits a job of 30 hours a week or more, or cuts hours below that, without
    good cause, is disqualified: one month for the first time, three months for the second, six
    months for the third or later (218-RICR-20-00-1 section 1.11.5(B), applied to voluntary quit
    by section 1.11.8(A)). The disqualification runs from the first day of the month of the
    violation, and lasts through the later of that period or the month compliance is shown.

    Someone exempt from the work requirement when it happened is not sanctioned. Good cause, like
    the disqualification period, has to be settled before anyone is barred over it.
    """
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    periods = ctx.parameter("snap.work.sanction_periods")
    ctx.input("person", facts.person, facts.source)

    def answer(name: str, value: object, *, helps: bool) -> InputUse:
        return ctx.answer(name, value, facts.source, facts.evidence, helps=helps)

    # A violation is a fact to find, not a "no" to assume missing: unlike the rest of this
    # input, ``kind is None`` on its own means none is on record, so it is not routed through
    # ``ctx.derive`` (which would treat that ``None`` as nobody having answered).
    kind = answer("kind", facts.kind, helps=True)
    not_violated_outcome = Outcome.PASS if facts.kind is None else Outcome.FAIL
    not_violated = Criterion("No violation on record", not_violated_outcome, inputs=(kind,))
    exempt = answer("exempt", facts.exempt, helps=False)
    good_cause = answer("good_cause", facts.good_cause, helps=False)
    excused = ctx.any_of(
        "Not sanctioned",
        not_violated,
        ctx.is_true(exempt, label="Exempt from the work requirement"),
        ctx.is_true(good_cause, label="Good cause"),
    )
    if facts.kind is None:
        empty = ctx.derive("disqualified_until", lambda _: None, kind)
        shown = Criterion("Disqualified until", Outcome.PASS, inputs=(empty,))
        return ctx.all_of("SNAP work sanction", excused, shown)

    def months_for(count: int) -> Decimal:
        tier = "first" if count <= 1 else "second" if count == 2 else "third"
        return periods.number(f"{tier}_months")

    occurrence = answer("occurrence", facts.occurrence, helps=True)
    minimum = ctx.derive(
        "minimum_months", lambda n: months_for(n) if n is not None else None, occurrence
    )
    start = answer("violation_date", facts.violation_date, helps=True)
    start_month = ctx.derive("violation_month", lambda s: date(s.year, s.month, 1), start)
    cleared_after_minimum = ctx.derive(
        "cleared_after_minimum", lambda s, n: add_months(s, int(n)), start_month, minimum
    )
    compliance = answer("compliance_date", facts.compliance_date, helps=False)
    comply = compliance.value
    cleared_after_compliance = add_months(date(comply.year, comply.month, 1), 1) if comply else None
    cleared = ctx.derive(
        "cleared",
        lambda minimum_end: (
            max(minimum_end, cleared_after_compliance) if cleared_after_compliance else minimum_end
        ),
        cleared_after_minimum,
    )
    served = ctx.compare(cleared, "<=", month, label="The disqualification has ended")
    decided = ctx.any_of("SNAP work sanction", excused, served, reason_fail=WORK_SANCTION)
    sanctioned = ctx.derive(
        "disqualified_until", lambda cleared_from: cleared_from - timedelta(days=1), cleared
    )
    shown = Criterion("Disqualified until", Outcome.PASS, inputs=(sanctioned,))
    whole = ctx.all_of("SNAP work sanction", decided, shown)
    if kind.unverified:  # 7 CFR 273.2(f)(11)(ii), (o)(4): bars nobody until it is verified
        return ctx.until_verified("Not sanctioned until it is verified", whole)
    return whole
