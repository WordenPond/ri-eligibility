"""SNAP work registration and the time limit for able-bodied adults without dependents
(7 U.S.C. 2015(d)(2), (o) as amended by P.L. 119-21 section 10102; 7 CFR 273.7(b);
218-RICR-20-00-1 sections 1.11.1, 1.11.9).

``snap.work_registration`` decides whether a person is exempt from work registration or must
register. ``snap.abawd_time_limit`` decides whether a person may take part in the benefit
month: someone 18 through 64 who is not excepted gets three countable months in Rhode Island's
fixed 36-month period unless they work or take part in a work program 20 hours a week. A person
who fails is recorded on ``snap.household`` as ``ineligibility: abawd_time_limit``.

Penalties for registrants who fail to comply, or quit a job, are separate (#108).
"""

from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.magi.household import Ref
from app.rules.programs.snap.certification import add_months

TIME_LIMIT = "SNAP-ABAWD-TIME-LIMIT"
STATUTORY = "Exempt under 7 U.S.C. 2015(d)(2)"


class SnapWorkFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    age: int | None = Field(default=None, ge=0)
    head_of_household: bool = False
    in_school_or_training_half_time: bool = False  # school, training or eligible student
    unfit: bool = False  # physically or mentally unfit for employment
    complying_with_tanf_work: bool = False  # RI Works employment plan
    responsible_for_child_ages: list[int] = Field(default_factory=list)  # dependents in care
    cares_for_incapacitated: bool = False
    unemployment_compensation: bool = False  # receiving it, or applied and complying
    treatment_program: bool = False  # drug or alcohol treatment and rehabilitation
    weekly_work_hours: Decimal = Field(default=Decimal(0), ge=0)  # paid work, weekly average
    weekly_earnings: Decimal = Field(default=Decimal(0), ge=0)
    ssi_joint_applicant: bool = False  # applying for SSI and SNAP together
    # The time limit
    household_member_ages: list[int] = Field(default_factory=list)  # every other member
    pregnant: bool = False
    indian: bool = False  # Indian, Urban Indian or California Indian (IHCIA)
    waived_area: bool = False  # lives where the time limit is waived
    work_program_hours: Decimal = Field(default=Decimal(0), ge=0)  # WIOA, Trade Act, E&T
    workfare: bool = False  # complying with workfare or E&T work experience
    # Months already counted against the limit, here or in another state.
    countable_months: list[date] = Field(default_factory=list)
    worked_80_hours_in_30_days: bool = False  # regains eligibility
    lost_regaining_work: bool = False  # lost the work that regained eligibility
    extension_months: list[date] = Field(default_factory=list)  # months already extended
    full_month: bool = True  # receives a full month's benefits (not a prorated first month)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="snap.work_registration",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 U.S.C. 2015(d)(2); 7 CFR 273.7(b)(1); 218-RICR-20-00-1 section 1.11.1",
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
    """
    limits = ctx.parameter("snap.work.registration")
    weekly = limits.number("weekly_hours")
    floor = ctx.parameter("snap.federal_minimum_wage").number() * weekly
    age = ctx.input("age", facts.age, facts.source)
    head = ctx.input("head_of_household", facts.head_of_household, facts.source)
    school = ctx.input(
        "in_school_or_training_half_time", facts.in_school_or_training_half_time, facts.source
    )
    children = ctx.input(
        "responsible_for_child_ages", sorted(facts.responsible_for_child_ages), facts.source
    )
    hours = ctx.input("weekly_work_hours", facts.weekly_work_hours, facts.source)
    earnings = ctx.input("weekly_earnings", facts.weekly_earnings, facts.source)

    def flag(name: str, value: bool, label: str) -> Criterion:
        return ctx.is_true(ctx.input(name, value, facts.source), label=label)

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
        flag("treatment_program", facts.treatment_program, "In drug or alcohol treatment"),
        ctx.is_true(
            ctx.derive("works_30_hours", lambda h, e: h >= weekly or e >= floor, hours, earnings),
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
        source="7 U.S.C. 2015(o) (P.L. 119-21 section 10102); 218-RICR-20-00-1 section 1.11.9",
        url="https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={TIME_LIMIT: "Used the three months allowed without meeting the work requirement"},
)
def snap_abawd_time_limit(ctx: RuleContext, facts: SnapWorkFacts) -> Criterion:
    """SNAP time limit for able-bodied adults without dependents

    A person 18 through 64 can get SNAP for only three months in Rhode Island's 36-month period
    unless they work, or take part in a work program, 20 hours a week. The limit does not apply
    to someone unfit to work, pregnant, living with a household member under 14, an Indian,
    living in a waived area, or exempt from work registration. Working 80 hours in 30 days
    regains eligibility; losing that work allows up to three more months in a row, once.
    """
    registration = ctx.apply(snap_work_registration, facts)
    limits = ctx.parameter("snap.abawd.limits")
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    start = date.fromisoformat(ctx.parameter("snap.abawd.clock_start").text())
    period = int(limits.number("period_months"))
    weekly = limits.number("weekly_hours")
    age = ctx.input("age", facts.age, facts.source)
    members = ctx.input("household_member_ages", sorted(facts.household_member_ages), facts.source)
    statutory = next(c for c in registration.walk() if c.label == STATUTORY)

    def flag(name: str, value: bool, label: str) -> Criterion:
        return ctx.is_true(ctx.input(name, value, facts.source), label=label)

    def in_period(months: list[date]) -> int:
        # The clock in force contains the benefit month, so earlier months from its start.
        return sum(1 for m in months if start <= m < month)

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
        flag("unfit", facts.unfit, "Physically or mentally unfit"),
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
    hours = ctx.input("weekly_work_hours", facts.weekly_work_hours, facts.source)
    program = ctx.input("work_program_hours", facts.work_program_hours, facts.source)
    workfare = ctx.input("workfare", facts.workfare, facts.source)
    meets = ctx.is_true(
        ctx.derive(
            "meets_work_requirement",
            lambda h, p, w: h + p >= weekly or w,  # any combination (273.24(a)(1)(iii))
            hours,
            program,
            workfare,
        ),
        label="Works or is in a work program 20 hours a week",
    )
    counted = ctx.input("countable_months_used", in_period(facts.countable_months), facts.source)
    first_extended = min((m for m in facts.extension_months if start <= m < month), default=month)
    extension_ends = add_months(first_extended, int(limits.number("extension_months")))
    lost = ctx.input("lost_regaining_work", facts.lost_regaining_work, facts.source)
    within = ctx.compare(
        counted, "<", limits.number("countable_months"), label="Countable months left"
    )
    allowed = ctx.any_of(
        "May take part this month",
        excepted,
        meets,
        within,
        flag(
            "worked_80_hours_in_30_days", facts.worked_80_hours_in_30_days, "Regained eligibility"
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
    countable = None
    if subject is not None:
        short = meets.outcome is Outcome.FAIL and within.outcome is Outcome.PASS
        countable = subject and short and facts.full_month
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
    return ctx.all_of("SNAP time limit", allowed, ctx.establish("Time limit", *values))
