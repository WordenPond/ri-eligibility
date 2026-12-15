"""Who among the people in a SNAP household may take part: citizenship and immigration status
(7 U.S.C. 2015(f) as rewritten by P.L. 119-21 section 10108; 8 U.S.C. 1612(a)(2);
218-RICR-20-00-1 section 1.4.2) and the student rule (7 CFR 273.5; RICR section 1.4.13).

Each rule decides one person. A person who fails is recorded on ``snap.household`` with
``ineligibility: noncitizen`` or ``student``, and the household is budgeted as that rule says.
"""

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import (
    ACCEPTED,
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
from app.rules.programs.snap.work import SHOWN_UNFIT

STATUS_INELIGIBLE = "SNAP-STATUS-INELIGIBLE"
STATUS_NOT_GIVEN = "SNAP-STATUS-NOT-GIVEN"
LPR_CONDITION = "SNAP-LPR-NO-CONDITION"
STUDENT = "SNAP-STUDENT-INELIGIBLE"


def age_on(birth: date, on: date) -> int:
    """Completed years on a date."""
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


def months_between(start: date, end: date) -> int:
    """Whole months from ``start`` to ``end``."""
    return (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)


class SnapStatus(StrEnum):
    CITIZEN = "citizen"
    NATIONAL = "national"
    LPR = "lpr"  # lawful permanent resident
    CUBAN_HAITIAN_ENTRANT = "cuban_haitian_entrant"
    COFA = "cofa"  # residing under a Compact of Free Association
    REFUGEE = "refugee"
    ASYLEE = "asylee"
    DEPORTATION_WITHHELD = "deportation_withheld"
    AMERASIAN = "amerasian"
    IRAQI_AFGHAN_SIV = "iraqi_afghan_siv"
    AFGHAN_PAROLEE = "afghan_parolee"
    UKRAINIAN_PAROLEE = "ukrainian_parolee"
    TRAFFICKING_VICTIM = "trafficking_victim"
    CONDITIONAL_ENTRANT = "conditional_entrant"
    BATTERED = "battered"
    PAROLEE = "parolee"
    OTHER_LAWFUL = "other_lawful"
    UNDOCUMENTED = "undocumented"


class SnapGroup(StrEnum):
    AMERICAN_INDIAN_BORN_ABROAD = "american_indian_born_abroad"  # 8 U.S.C. 1612(a)(2)(G)
    HMONG_OR_HIGHLAND_LAO = "hmong_or_highland_lao"  # 1612(a)(2)(K), with spouse and children


class SnapImmigrationFacts(BaseModel):
    """``None`` means nobody has answered. It is never taken for a "no"."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    status: SnapStatus | None
    # The household chose not to give or document it (7 CFR 273.4(b)(2)). Only a verified
    # status outweighs that.
    declined: bool = False
    birth_date: date | None = None
    # For a permanent resident: statuses held before adjusting, and groups belonged to.
    earlier_statuses: list[SnapStatus] | None = Field(default_factory=list)
    groups: list[SnapGroup] | None = Field(default_factory=list)
    qualified_since: date | None = None  # date of entry with a qualified-alien status
    work_quarters: int | None = Field(default=None, ge=0)  # creditable under 8 U.S.C. 1645
    disabled: bool | None = False  # as SNAP defines it, through a benefit (``snap.disability``)
    military_connection: bool | None = False  # veteran, active duty, or their spouse or child
    lawfully_residing_on_august_22_1996: bool | None = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    verification: VerificationStatus | None = None
    fact_id: uuid.UUID | None = None
    # The records behind the answers that do not come with the status, by name.
    evidence: dict[str, Recorded] = Field(default_factory=dict)


@rule(
    id="snap.immigration_status",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 U.S.C. 2015(f) (P.L. 119-21 section 10108); 8 U.S.C. 1612(a)(2); 7 CFR "
        "273.2(f)(1)(ii)(A), (f)(4)(iv), 273.4(b)(2), 273.11(c)(3)(iii); 218-RICR-20-00-1 "
        "sections 1.4.2, 1.5.6(A)(1)(a)",
        url="https://www.govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        STATUS_INELIGIBLE: "Citizenship or immigration status does not qualify for SNAP",
        LPR_CONDITION: "Permanent resident who meets none of the conditions for SNAP",
        STATUS_NOT_GIVEN: "The household chose not to give their citizenship or immigration status",
    },
)
def snap_immigration_status(ctx: RuleContext, facts: SnapImmigrationFacts) -> Criterion:
    """SNAP citizenship and immigration status

    Citizens, nationals, Cuban and Haitian entrants and people living here under a Compact of
    Free Association can take part. A lawful permanent resident can if they were a refugee,
    asylee or in a similar status before adjusting, or belong to certain groups, or meet one
    of these: five years in a qualified status, 40 quarters of work, receiving disability
    benefits, a military connection, under 18, or 65 or older and lawfully here on August
    22, 1996. Other noncitizens cannot take part, but the rest of their household can.

    A noncitizen status is verified only when it could qualify the person: citizenship is
    verified only when questionable, and nobody verifies a status that does not qualify. Once
    proof has been submitted, waiting for the answer may not hold up benefits. What makes a
    permanent resident eligible, such as a military connection, has to be verified too. Any
    status that another source contradicts is settled before it decides anything.

    A household does not have to give or document a member's status. That member then cannot
    take part, nobody asks again or verifies anything about it, and the others can still get
    SNAP. Their income counts as that of any noncitizen who cannot take part. Only a status that
    is verified already decides instead. A status the household gives after all ends the choice.
    """
    shown = facts.status is not None and facts.verification in ACCEPTED
    if facts.declined and not shown:  # 273.4(b)(2); RICR 1.4.2(D)(5)
        ctx.input("person", facts.person, facts.source)
        given = ctx.answer("status_declined", True, facts.source, facts.evidence, helps=False)
        return ctx.all_of(
            "SNAP citizenship and immigration status",
            ctx.is_true(
                ctx.derive("status_given", lambda d: not d, given),
                label="The household gave their status",
                reason_fail=STATUS_NOT_GIVEN,
            ),
        )
    treatment = ctx.parameter("snap.noncitizen.status_treatment")
    ctx.input("person", facts.person, facts.source)
    contradicted = facts.verification is VerificationStatus.DISCREPANT
    citizen = facts.status in (SnapStatus.CITIZEN, SnapStatus.NATIONAL)  # RICR 1.6.7(E)(1)
    if contradicted:  # 273.2(f)(4)(iv)
        prove = True
    elif citizen or facts.status is None or treatment.text(facts.status.value) == "ineligible":
        prove = False
    else:  # 273.2(f)(1)(ii)(A), (B)(1)
        prove = facts.verification not in (None, VerificationStatus.PENDING)
    status = ctx.input(
        "immigration_status",
        facts.status.value if facts.status else None,
        facts.source,
        verification=facts.verification,
        verify=prove,
        fact_id=facts.fact_id,
    )
    how = ctx.derive("status_treatment", treatment.text, status)
    qualifies = ctx.is_true(
        ctx.derive("status_can_qualify", lambda h: h != "ineligible", how),
        label="Status can qualify for SNAP",
        reason_fail=STATUS_INELIGIBLE,
    )
    if how.value != "lpr_conditions":
        return ctx.all_of("SNAP citizenship and immigration status", qualifies)

    free = ctx.parameter("snap.noncitizen.lpr_without_conditions")
    counts = ctx.parameter("snap.noncitizen.lpr_thresholds")
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    keys = free.value
    assert isinstance(keys, dict)  # noqa: S101 (a keyed parameter file)

    def answer(name: str, value: object, helps: bool | None) -> InputUse:
        return ctx.answer(name, value, facts.source, facts.evidence, helps=helps)

    def belongs(name: str, codes: Sequence[StrEnum] | None) -> InputUse:
        listed = None if codes is None else sorted({c.value for c in codes})
        return answer(name, listed, any(keys.get(code) is True for code in listed or []))

    held = [
        belongs("earlier_statuses", facts.earlier_statuses),
        belongs("exempt_groups", facts.groups),
    ]
    # One exempting status or group is enough, whatever else is not known: a verified one if any.
    exempting = sorted(
        (h for h in held if any(keys.get(code) is True for code in h.value or [])),
        key=lambda h: h.unverified,
    )[:1]
    birth = ctx.input("birth_date", facts.birth_date, facts.source)
    needed = ctx.parameter("snap.noncitizen.qualified_months")
    long_enough = (
        facts.qualified_since is not None
        and months_between(facts.qualified_since, month) >= needed.number()
    )
    since = answer("qualified_since", facts.qualified_since, long_enough)
    enough = counts.number("work_quarters")
    has_enough = facts.work_quarters is not None and facts.work_quarters >= enough
    quarters = answer("work_quarters", facts.work_quarters, has_enough)
    disabled = answer("disabled", facts.disabled, facts.disabled)
    military = answer("military_connection", facts.military_connection, facts.military_connection)
    in_1996 = answer(
        "lawfully_residing_on_august_22_1996",
        facts.lawfully_residing_on_august_22_1996,
        facts.lawfully_residing_on_august_22_1996,
    )
    conditions = ctx.any_of(
        "Meets a condition for permanent residents",
        ctx.is_true(
            ctx.derive(
                "exempting_status_or_group",
                lambda *_: bool(exempting),
                *(exempting or held),
            ),
            label="Was a refugee or similar before adjusting, or belongs to an exempt group",
        ),
        ctx.compare(
            ctx.derive("months_qualified", lambda s: months_between(s, month), since),
            ">=",
            needed,
            label="Five years in a qualified status",
        ),
        ctx.compare(quarters, ">=", enough, label="40 quarters of work"),
        ctx.is_true(disabled, label="Receives disability benefits"),
        ctx.is_true(military, label="Military connection"),
        ctx.compare(
            ctx.derive("age", lambda b: age_on(b, month), birth),
            "<",
            counts.number("child_under"),
            label="Under 18",
        ),
        ctx.all_of(
            "65 or older and lawfully residing here on August 22, 1996",
            ctx.compare(
                ctx.derive("age_on_august_22_1996", lambda b: age_on(b, date(1996, 8, 22)), birth),
                ">=",
                counts.number("age_on_august_22_1996"),
                label="65 or older on August 22, 1996",
            ),
            ctx.is_true(in_1996, label="Lawfully residing here on August 22, 1996"),
        ),
        reason_fail=LPR_CONDITION,
    )
    if contradicted and qualifies.outcome is not Outcome.FAIL:
        # With another status the conditions would not matter.
        conditions = ctx.resting_on("As a permanent resident", [qualifies], conditions)
    return ctx.all_of("SNAP citizenship and immigration status", qualifies, conditions)


class SnapStudentFacts(BaseModel):
    """``None`` means nobody has answered. It is never taken for a "no"."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    person: Ref
    age: int | None = Field(default=None, ge=0)
    # Enrolled at least half time in a college, university, or a trade, technical or
    # vocational school that normally requires a high school diploma (7 CFR 273.5(a)).
    enrolled_half_time: bool | None
    full_time: bool | None = False
    unfit: bool | None = False  # physically or mentally unfit
    # Receives benefits for a disability (``snap.disability``), which show it (273.2(f)(1)(xi)).
    disabled: bool | None = False
    receives_tanf: bool | None = False  # RI Works
    # Paid work, averaged over a month.
    weekly_work_hours: Decimal | None = Field(default=Decimal(0), ge=0)
    self_employed: bool = False
    weekly_earnings: Decimal | None = Field(default=Decimal(0), ge=0)  # self-employment
    work_study: bool | None = False  # approved for the term and expecting to work
    on_the_job_training: bool | None = False
    training_program_placement: bool | None = False  # WIOA, SNAP E&T, Trade Act or similar
    # Ages of the dependent household members in the student's care; empty when none.
    dependent_ages: list[int] | None = Field(default_factory=list)
    adequate_child_care: bool | None = None  # asked when the youngest is 6 to 11
    single_parent: bool | None = False  # the only parent (or parental-control adult)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED
    # The records behind the answers, by name.
    evidence: dict[str, Recorded] = Field(default_factory=dict)


@rule(
    id="snap.student",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.2(f)(4)(iv), 273.5; 218-RICR-20-00-1 section 1.4.13",
        url="https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-C/section-273.5",
    ),
    effective=date(2026, 10, 25),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={STUDENT: "Student in higher education who meets none of the exemptions"},
)
def snap_student(ctx: RuleContext, facts: SnapStudentFacts) -> Criterion:
    """SNAP student rule

    A person enrolled at least half time in higher education can take part only if they are
    under 18 or 50 or older, unfit to work, receiving RI Works, working at least 20 paid hours
    a week, in work study, on-the-job training or an employment and training placement, caring
    for a dependent under 6 (or under 12 without adequate child care), or a full-time student
    who is the single parent of a child under 12.

    An answer that another source contradicts is settled first, unless another exemption is
    enough without it.
    """
    limits = ctx.parameter("snap.student.limits")
    ctx.input("person", facts.person, facts.source)

    def answer(name: str, value: object) -> InputUse:
        return ctx.answer(name, value, facts.source, facts.evidence, helps=False)

    def flag(name: str, value: bool | None, label: str) -> Criterion:
        return ctx.is_true(answer(name, value), label=label)

    enrolled = answer("enrolled_half_time", facts.enrolled_half_time)

    def exempt_by_age() -> Criterion:
        return ctx.is_true(
            ctx.derive(
                "exempt_age",
                lambda a: a < limits.number("exempt_under") or a >= limits.number("exempt_from"),
                ctx.input("age", facts.age, facts.source),
            ),
            label="Under 18 or 50 or older",
        )

    def not_a_student() -> Criterion:
        return ctx.is_true(
            ctx.derive("not_a_student", lambda e: not e, enrolled),
            label="Not enrolled at least half time in higher education",
        )

    may_be_a_student = enrolled.value or enrolled.unverified
    if enrolled.missing or not may_be_a_student:
        if enrolled.missing:  # no need to ask someone the rule could not touch anyway
            settled = [exempt_by_age()]
            if facts.unfit:
                settled.append(flag("unfit", facts.unfit, "Physically or mentally unfit"))
            if facts.disabled:
                settled.append(flag("disabled", facts.disabled, SHOWN_UNFIT))
            if facts.receives_tanf:
                settled.append(flag("receives_tanf", facts.receives_tanf, "Receives RI Works"))
            if any(c.outcome is Outcome.PASS for c in settled):
                return ctx.any_of("SNAP student rule", not_a_student(), *settled)
        return ctx.all_of("SNAP student rule", not_a_student())

    hours = answer("weekly_work_hours", facts.weekly_work_hours)
    earnings = answer("weekly_earnings", facts.weekly_earnings)
    self_employed = ctx.input("self_employed", facts.self_employed, facts.source)
    ages = None if facts.dependent_ages is None else sorted(facts.dependent_ages)
    dependents = ctx.input("dependent_ages", ages, facts.source)
    full_time = answer("full_time", facts.full_time)
    single = ctx.input("single_parent", facts.single_parent, facts.source)
    weekly_hours = limits.number("weekly_hours")
    floor = ctx.parameter("snap.federal_minimum_wage").number() * weekly_hours
    under_care = limits.number("dependent_under")
    under_12 = limits.number("dependent_without_care_under")
    youngest = min(ages or [], default=None)

    def works(h: Decimal, e: Decimal, own: bool) -> bool:
        return h >= weekly_hours and (not own or e >= floor)

    if youngest is not None and under_care <= youngest < under_12:
        care = answer("adequate_child_care", facts.adequate_child_care)
        no_care = ctx.derive("no_adequate_child_care", lambda c: not c, care)
    else:
        no_care = ctx.derive("no_adequate_child_care", lambda _: False, dependents)
    if single.value is False:  # then it makes no difference whether they study full time
        alone = ctx.derive("full_time_single_parent", lambda _: False, single)
    else:
        alone = ctx.derive(
            "full_time_single_parent",
            lambda f, s, d: f and s and any(a < under_12 for a in d),
            full_time,
            single,
            dependents,
        )
    exemptions = ctx.any_of(
        "Meets a student exemption",
        exempt_by_age(),
        flag("unfit", facts.unfit, "Physically or mentally unfit"),
        flag("disabled", facts.disabled, SHOWN_UNFIT),
        flag("receives_tanf", facts.receives_tanf, "Receives RI Works"),
        ctx.is_true(
            ctx.derive("works_20_hours", works, hours, earnings, self_employed),
            label="Works 20 paid hours a week",
        ),
        flag("work_study", facts.work_study, "In work study"),
        flag("on_the_job_training", facts.on_the_job_training, "In on-the-job training"),
        flag(
            "training_program_placement",
            facts.training_program_placement,
            "Placed by an employment and training program",
        ),
        ctx.is_true(
            ctx.derive("dependent_under_6", lambda d: any(a < under_care for a in d), dependents),
            label="Cares for a dependent under 6",
        ),
        ctx.is_true(no_care, label="Cares for a dependent under 12 without adequate child care"),
        ctx.is_true(alone, label="Full-time student and single parent of a child under 12"),
        reason_fail=STUDENT,
    )
    if enrolled.unverified:  # they may turn out not to be one
        return ctx.any_of("SNAP student rule", not_a_student(), exemptions)
    return ctx.all_of("SNAP student rule", exemptions)
