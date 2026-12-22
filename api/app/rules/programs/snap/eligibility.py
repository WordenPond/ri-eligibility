"""SNAP eligibility and benefits from the facts on record (#113).

``snap.member`` decides whether one person can take part. ``snap.assessment`` works out the
household, each member's part in it, income, expenses and resources, and then the allotment and
certification period. ``snap.eligibility`` is the rule a determination runs: it assesses the
household on everything reported and, where some of that still has to be verified, without it.

Its input holds facts as evidence recorded them. ``None`` means nobody has answered, and is
never read as a "no". Everything those facts mean for SNAP is worked out here, so that it is in
the trace and a replay repeats it.

Not decided here: State residency and the applicant's identity. See
docs/architecture/snap-determination.md.
"""

import uuid
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import chain, combinations, product
from math import prod
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.financial import ExpenseType, IncomeType
from app.models.household import LivingArrangement
from app.models.status import DisabilitySource, ImmigrationStatus
from app.params import Citation
from app.rules import (
    DERIVED,
    Criterion,
    InputUse,
    OpenFact,
    Outcome,
    Program,
    Recorded,
    RelevantDate,
    RuleContext,
    facts_left_out,
    facts_needed,
    facts_to_verify,
    rule,
)
from app.rules.programs.magi.household import Ref
from app.rules.programs.snap.benefit import LateOnDay30, SnapBenefitFacts, snap_allotment
from app.rules.programs.snap.certification import (
    SnapCertificationFacts,
    add_months,
    adults_elderly_or_disabled,
    snap_certification,
    snap_expedited_service,
)
from app.rules.programs.snap.financial import (
    ZERO,
    SnapExpenses,
    SnapFinancialFacts,
    SnapIncomeItem,
)
from app.rules.programs.snap.household import (
    BOARDERS,
    Arrangement,
    Ineligibility,
    Institution,
    SnapHouseholdFacts,
    SnapPerson,
    SnapRelationship,
    snap_household,
)
from app.rules.programs.snap.person import (
    LPR_CONDITION,
    STUDENT,
    SnapGroup,
    SnapImmigrationFacts,
    SnapStatus,
    SnapStudentFacts,
    months_between,
    snap_immigration_status,
    snap_student,
)
from app.rules.programs.snap.reported import (
    IN_FORCE,
    INCOME_KINDS,
    RICR_URL,
    SOURCE,
    DisabilityBenefit,
    EnergyAssistance,
    HeatingOrCooling,
    ReportedBenefit,
    ReportedDisability,
    ReportedExpense,
    ReportedIncome,
    ReportedResource,
    RiWorksCoverage,
    SnapDisabilityFacts,
    SnapExpensesFacts,
    SnapIncomeFacts,
    SnapResourceFacts,
    grant_covers,
    read,
    snap_countable_resources,
    snap_disability,
    snap_expenses,
    snap_monthly_income,
)
from app.rules.programs.snap.work import (
    TIME_LIMIT,
    SnapWorkFacts,
    WorkViolation,
    snap_abawd_time_limit,
    snap_work_sanction,
)

NO_SSN = "SNAP-SSN-REFUSED"
ELSEWHERE = "SNAP-IN-ANOTHER-HOUSEHOLD"
NOT_VERIFIED = "SNAP-NOT-VERIFIED"
PROOF_NOT_GIVEN = "SNAP-PROOF-NOT-GIVEN"
INTERVIEW_MISSED = "SNAP-INTERVIEW-MISSED"
OTHER_INFORMATION = "Another source has different information"


class Disqualification(StrEnum):
    """Why a person is barred for a time, or for good (RICR 1.2.5(A)(2)(c), (d), (g), 1.9)."""

    INTENTIONAL_PROGRAM_VIOLATION = "intentional_program_violation"
    WORK_REQUIREMENT = "work_requirement"
    FLEEING_FELON = "fleeing_felon"
    FELONY_NOT_IN_COMPLIANCE = "felony_not_in_compliance"


DISQUALIFIED: dict[Disqualification, tuple[str, str]] = {  # (reason code, what it says)
    Disqualification.INTENTIONAL_PROGRAM_VIOLATION: (
        "SNAP-DISQ-IPV",
        "Disqualified for an intentional program violation",
    ),
    Disqualification.WORK_REQUIREMENT: (
        "SNAP-DISQ-WORK",
        "Disqualified for not meeting a work requirement",
    ),
    Disqualification.FLEEING_FELON: (
        "SNAP-DISQ-FLEEING",
        "Fleeing prosecution, custody or confinement, or violating probation or parole",
    ),
    Disqualification.FELONY_NOT_IN_COMPLIANCE: (
        "SNAP-DISQ-FELONY",
        "Convicted of one of the listed felonies and not complying with the sentence",
    ),
}


class SsnAnswer(StrEnum):
    PROVIDED = "provided"
    APPLIED = "applied"  # may take part until the number arrives (RICR 1.4.12(C)(5))
    GOOD_CAUSE = "good_cause"  # for not having applied: takes part for a limited time
    REFUSED = "refused"
    POSTPONED = "postponed"  # asked for after expedited service (273.2(i)(4)(i)(B))
    DEEMED = "deemed"  # given to the program that pays everyone SSI or RI Works (1.5.1(E)(1)(c))


# -- one person -------------------------------------------------------------------------------


class SnapMemberFacts(BaseModel):
    """What decides whether one household member can take part."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    disqualifications: list[Disqualification] | None  # None: nobody has checked
    ssn: SsnAnswer | None
    immigration: SnapImmigrationFacts
    student: SnapStudentFacts
    work: SnapWorkFacts
    work_sanction: WorkViolation
    # The records behind ``disqualifications`` and, when it isn't a number, ``ssn``, by name.
    evidence: dict[str, Recorded] = Field(default_factory=dict)
    # Certified in another household for this month, as this system granted it (273.3(a); #182).
    takes_part_elsewhere: bool = False
    # The last day they can take part before a number has to be given: a newborn's, or after
    # expedited service (273.6(b)(4), 273.2(i)(4)(i)(B); RICR 1.3.9(D)(2); #185).
    ssn_due: date | None = None

    @model_validator(mode="after")
    def _one_person(self) -> Self:
        people = {self.immigration.person, self.student.person, self.work.person}
        people.add(self.work_sanction.person)
        if len(people) != 1:
            raise ValueError("the facts must be about one person")
        return self


@rule(
    id="snap.member",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.1(b)(7), 273.2(f)(4)(iv), (11), (o), 273.3(a), 273.6, 273.11(c), (d), "
        "(n), 273.16(i)(4)(i); 218-RICR-20-00-1 sections 1.2.4(B), 1.2.5, 1.4.12",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        **{code: text for code, text in DISQUALIFIED.values()},
        NO_SSN: "Would not give a Social Security number or apply for one",
        ELSEWHERE: "Takes part in SNAP in another household this month",
    },
)
def snap_member(ctx: RuleContext, facts: SnapMemberFacts) -> Criterion:
    """SNAP household member

    A person can take part unless they are disqualified, have an immigration status that does
    not qualify, refuse to give or apply for a Social Security number, have used up the time
    limit for adults without dependents, or are a student in higher education who meets no
    exemption. Before anyone is certified, the national disqualification records have to be
    checked.

    One of these is enough, so the others are not asked about. When more than one is known,
    the first in the order above decides how the person's income counts. Students come last
    because the regulations leave a student's income out only if nothing else bars them.

    A disqualification counts only once it is verified, whether it comes from a match in the
    records, a warrant or what someone said. Until then it bars nobody. What else another source
    contradicts is settled first, even if the person is a student who cannot take part anyway:
    their income counts if something before that bars them.

    Someone without a number can take part once there is proof that they applied for one. With
    good cause for not having applied yet, which has to be shown too, they can take part in the
    month of application and one more. For a later month they have to be asked again. After
    expedited service, someone can take part without a number up to the second full month, and a
    baby until six months after the month of birth or the next recertification if that is later.

    Nobody takes part in two households in the same month. Someone who joined the household and
    is still certified in another one for that month doesn't take part here, and nothing of
    theirs counts here, until the month after. Nor does someone who gets SNAP in another State
    that month by a match from the National Accuracy Clearinghouse, once a worker has verified
    it and the household has had its days to answer the notice of match results.
    """
    person = facts.immigration.person
    ctx.input("person", person, SOURCE)
    if facts.takes_part_elsewhere:  # 273.3(a): nothing else matters this month
        elsewhere = ctx.input("takes_part_elsewhere", True, EvidenceSource.CASEWORKER)
        here = ctx.derive("ineligibility", lambda _: Ineligibility.ELSEWHERE.value, elsewhere)
        return ctx.all_of(
            "Can take part in SNAP",
            ctx.is_true(
                ctx.derive("only_here", lambda _: False, here),
                label="Not taking part in another household this month",
                reason_fail=ELSEWHERE,
            ),
        )
    found = facts.disqualifications
    checked = ctx.answer(
        "disqualifications",
        None if found is None else sorted(d.value for d in found),
        SOURCE,
        facts.evidence,
        helps=bool(found),  # it counts against them, and that has to be verified as well
    )
    barred = {
        kind: ctx.is_true(
            ctx.derive(f"not_{kind.value}", lambda d, k=kind.value: k not in d, checked),
            label=f"Not: {text[0].lower()}{text[1:]}",
            reason_fail=code,
        )
        for kind, (code, text) in DISQUALIFIED.items()
    }
    sanction = ctx.apply(snap_work_sanction, facts.work_sanction)
    if Disqualification.WORK_REQUIREMENT in barred:
        barred[Disqualification.WORK_REQUIREMENT] = ctx.all_of(
            "Not: disqualified for not meeting a work requirement",
            barred[Disqualification.WORK_REQUIREMENT],
            sanction,
        )
    doubtful = []
    if checked.unverified and not checked.missing:  # 273.2(f)(11)(ii), (o)(4), 273.11(n)
        on_record = ctx.all_of("Not disqualified", *barred.values())
        doubtful = [ctx.until_verified("Not disqualified until it is verified", on_record)]
        barred = {}
    until = None
    ssn = facts.ssn
    if ssn is SsnAnswer.GOOD_CAUSE:
        more = int(ctx.parameter("snap.ssn_good_cause_months").number())
        applied = ctx.date(RelevantDate.APPLICATION_DATE)
        until = add_months(applied, 1 + more) - timedelta(days=1)
    elif ssn in (None, SsnAnswer.POSTPONED) and facts.ssn_due is not None:
        until = ctx.input("ssn_due", facts.ssn_due, SOURCE).value
        ssn = SsnAnswer.POSTPONED
    over = until is not None and until < ctx.date(RelevantDate.BENEFIT_MONTH)
    number = ctx.answer(
        "ssn",
        ssn.value if ssn and not over else None,
        SOURCE,
        facts.evidence,
        helps=facts.ssn in (SsnAnswer.APPLIED, SsnAnswer.GOOD_CAUSE),  # 273.6(b)(2)(ii), (d)
    )
    steps: list[tuple[Ineligibility, Criterion]] = [
        *((Ineligibility(kind.value), step) for kind, step in barred.items()),
        (Ineligibility.NONCITIZEN, ctx.apply(snap_immigration_status, facts.immigration)),
        (
            Ineligibility.NO_SSN,
            ctx.is_true(
                ctx.derive("number_or_good_reason", lambda s: s != "refused", number),
                label="Gave a Social Security number, applied for one or has good cause",
                reason_fail=NO_SSN,
            ),
        ),
        (Ineligibility.ABAWD_TIME_LIMIT, ctx.apply(snap_abawd_time_limit, facts.work)),
        (Ineligibility.STUDENT, ctx.apply(snap_student, facts.student)),
    ]

    first = next((kind for kind, step in steps if step.outcome is Outcome.FAIL), None)
    before = [step for kind, step in steps if kind is not first]
    in_doubt = _to_settle(before) if first is Ineligibility.STUDENT else []
    ctx.derive("ineligibility", lambda *_: first.value if first else None, *in_doubt)
    if until and not over:
        ctx.derive("takes_part_until", lambda _: until, number)
    return ctx.all_of("Can take part in SNAP", *doubtful, *(step for _, step in steps))


def _to_settle(steps: Iterable[Criterion], *, claims: bool = False) -> list[InputUse]:
    """What another source contradicts in the steps that could still turn out either way. With
    ``claims``, whatever else has to be verified there as well."""

    def is_open(used: InputUse) -> bool:
        contradicted = used.verification is VerificationStatus.DISCREPANT
        return contradicted or (claims and not used.derived_from and used.unverified)

    def rests_on(used: InputUse) -> Iterator[InputUse]:
        yield used
        for source in used.derived_from:
            yield from rests_on(source)

    found = {
        used.name: used
        for step in steps
        if step.outcome in (Outcome.PENDING_VERIFICATION, Outcome.UNKNOWN)
        for node in step.walk()
        for reading in node.inputs
        for used in rests_on(reading)
        if is_open(used) and not used.missing
    }
    return list(found.values())


# -- what is on record ------------------------------------------------------------------------


class ReportedStatus(Recorded):
    """Citizenship or immigration status. ``None`` details were not recorded."""

    status: ImmigrationStatus
    granted_on: date | None = None
    prior_status: ImmigrationStatus | None = None  # before becoming a permanent resident
    qualifying_quarters: int | None = Field(default=None, ge=0)
    military_connection: bool | None = None


class ReportedConditions(Recorded):
    """What a permanent resident answered about the conditions for SNAP (RICR 1.4.2(D)). An
    empty list, ``False`` or no date means they were asked and it does not apply."""

    earlier_statuses: list[ImmigrationStatus] = Field(default_factory=list)
    qualified_since: date | None = None  # in a qualified status before permanent residence
    groups: list[SnapGroup] = Field(default_factory=list)
    military_connection: bool = False
    lawfully_residing_on_august_22_1996: bool = False


class ReportedEnrollment(Recorded):
    """School, college or training."""

    level: Literal["secondary", "post_secondary"] | None = None
    enrollment: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"]
    work_study: bool | None = None
    on_the_job_training: bool | None = None
    training_program_placement: bool | None = None
    adequate_child_care: bool | None = None

    @model_validator(mode="after")
    def _level_when_enrolled(self) -> Self:
        if (self.level is None) != (self.enrollment == "not_enrolled"):
            raise ValueError("give the level of someone enrolled, and only then")
        return self

    def attends(self, level: str) -> bool:
        """Enrolled at ``level``, however many hours. A child's earnings are left out then: 7
        CFR 273.9(c)(7) asks for no half time, and RICR 1.5.3(A)(14)(a) does, which brings
        less (C15, #152). GED classes are recorded as ``secondary``."""
        return self.enrollment != "not_enrolled" and self.level == level

    def in_school(self, level: str | None = None) -> bool:
        """Enrolled at least half time (at ``level``)."""
        half_time = self.enrollment in ("half_time", "full_time")
        return half_time and level in (None, self.level)


class ReportedLiving(Recorded):
    """How someone lives with the others in the home, and in what kind of place."""

    arrangement: Arrangement
    pays_reasonable_board: bool | None = None
    joins_household: bool | None = None  # whether the household asks to include them
    place: Literal["home", "institution", "exempt_facility"] | None = None


class ReportedWork(Recorded):
    """Answers the work rules need beyond the income on record."""

    unfit: bool | None = None
    complying_with_ri_works: bool | None = None
    cares_for_incapacitated: bool | None = None
    unemployment_claim: bool | None = None  # receiving it, or applied and complying
    other_exemption: bool | None = None  # for example a treatment program; never say which
    weekly_hours: Decimal | None = Field(default=None, ge=0)  # of paid work
    unpaid_hours: Decimal | None = Field(default=None, ge=0)  # of other work
    program_hours: Decimal | None = Field(default=None, ge=0)
    workfare: bool | None = None
    indian: bool | None = None
    waived_area: bool | None = None
    countable_months: list[date] | None = None
    worked_80_hours_in_30_days: bool | None = None
    lost_regaining_work: bool | None = None
    extension_months: list[date] = Field(default_factory=list)
    # A work sanction found on checking (7 CFR 273.7(f), (j); RICR 1.11.5, 1.11.8). ``None``:
    # nobody has checked.
    sanctioned: bool | None = None
    sanction_kind: Literal["noncompliance", "voluntary_quit", "reduced_hours"] | None = None
    sanction_occurrence: int | None = None
    sanction_violation_date: date | None = None
    sanction_compliance_date: date | None = None
    sanction_good_cause: bool | None = None
    sanction_exempt: bool | None = None


class ReportedRelationship(SnapRelationship, Recorded):
    """Who is whose spouse or parent, or has parental control of whom."""


class ReportedPerson(BaseModel):
    """One person on the application and what is on record about them."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Ref
    birth_date: date | None
    status: ReportedStatus | None
    # That the household chose not to give their status, which counts only without one.
    status_declined: Recorded | None = None
    conditions: ReportedConditions | None = None  # for a permanent resident
    living_arrangement: LivingArrangement | None = None  # of their home address
    stay: LivingArrangement | None = None  # what the facility they are staying in is like
    living: ReportedLiving | None = None
    ssn: SsnAnswer | None = None
    ssn_record: Recorded | None = None  # behind an answer that isn't a number
    disqualifications: list[Disqualification] | None = None
    disqualification_record: Recorded | None = None  # behind that answer
    enrollment: ReportedEnrollment | None = None
    work: ReportedWork | None = None
    pregnant: bool | None = None
    ri_works: RiWorksCoverage | None = None
    findings: list[ReportedDisability] = Field(default_factory=list)
    benefits: list[ReportedBenefit] = Field(default_factory=list)
    # The records behind the birth date, the place they stay in or else their home address, and
    # whom they live and eat with. Everything else rests on these.
    birth_record: Recorded | None = None
    place_record: Recorded | None = None
    lives_with_record: Recorded | None = None
    eats_with_record: Recorded | None = None
    pregnancy_record: Recorded | None = None
    # Certified in another household for the month decided (273.3(a); #182).
    takes_part_elsewhere: bool = False

    @property
    def disqualified(self) -> list[Disqualification]:
        """What bars them. Nothing does before it is verified (273.2(f)(11)(ii))."""
        record = self.disqualification_record
        return (self.disqualifications or []) if record is None or record.accepted else []


class Circumstances(Recorded):
    """Answers about the household as a whole."""

    tanf_funded_service: bool | None = None  # authorized one (RICR 1.5.1(A)(7))
    farmworker: bool | None = None  # a member is a migrant or seasonal farmworker
    destitute: bool | None = None  # as a farmworker household (273.10(e)(3))
    average_expenses: bool | None = None  # wants bills averaged (273.10(d)(3))


class NotGiven(BaseModel):
    """Something the household was asked for in writing, with an offer of help, and had not given
    when its days to answer and day 60 were over (#159). Named by the fact and the person id, as
    the determination that asked for it listed it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fact: str
    person: Ref | None
    fact_id: uuid.UUID | None = None
    asked_on: date
    due_on: date


class InterviewMissed(BaseModel):
    """The household missed its interview, was given the notice of missed interview, and did
    not get in touch after (#45): a worker confirmed it, on or after day 30 (7 CFR 273.2(g)(3);
    218-RICR-20-00-1 section 1.3.7(B))."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    missed_on: date
    notice_given_on: date


class Interview(BaseModel):
    """The household's interview for this application, from the records of it (#45)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # The day one was held, if one was, and the record of it.
    held_on: date | None = None
    held: Recorded = Recorded()
    # The day of the latest one missed since, if one was.
    missed_on: date | None = None
    # Its certification period was for the Elderly Simplified Application Project: it was told
    # then that no interview would be needed when it applied again (RICR 1.24.4(A)).
    esap_renewed: bool = False


class SnapEligibilityFacts(BaseModel):
    """Everything on record that SNAP eligibility turns on, for one application."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    people: list[ReportedPerson] = Field(min_length=1)
    relationships: list[ReportedRelationship]
    living_together: list[list[Ref]]
    purchase_and_prepare_together: list[list[Ref]]
    income: list[ReportedIncome]
    expenses: list[ReportedExpense]
    resources: list[ReportedResource]
    circumstances: Circumstances = Circumstances()
    heating_or_cooling: HeatingOrCooling | None = None
    energy_assistance: EnergyAssistance | None = None
    # Decide without what still has to be verified: the household was told that it can be, or
    # had its 30 days (273.2(f)(3)(ii); RICR 1.4.2(D)(6)(b)).
    leave_out_unverified: bool = False
    # The record that the applicant is who they say they are, if there is one.
    identity: Recorded | None = None
    # Whether the household got expedited service before and still owes the proof that was
    # postponed then (273.2(i)(4)(iv); RICR 1.3.9(G)(1)).
    owes_postponed_proof: bool = False
    # Whether this application got expedited service: then whoever has no Social Security number
    # yet can take part up to the second full month without it (273.2(i)(4)(i)(B); #185).
    number_postponed: bool = False
    # The last day of a certification period the household is in when it applies: then this is
    # a recertification, with no expedited service (273.2(i)(4)(iv); RICR 1.3.9(B)(1)).
    certified_until: date | None = None
    # The last day of the certification period this application renews, when it is decided as a
    # recertification: for the month after that period, which is not an initial month, with the
    # new period starting then (7 CFR 273.14; RICR 1.7(A)(1)(b)(2), (B); #45). None: decided as
    # an application of its own, as decisions made before #45 were.
    recertifies: date | None = None
    # The interview, needed before certification (273.2(e)(1), 273.14(b)(3); RICR 1.3.4(A),
    # 1.7(D)(1); #45). None: not considered, as for decisions made before it was recorded.
    interview: Interview | None = None
    # A worker confirmed that the household caused the delay: what it was asked for and did not
    # give (218-RICR-20-00-1 section 1.3.8(A)(1)(b), (B)(1)(c); 7 CFR 273.2(h)(1), (2)).
    not_given: list[NotGiven] = Field(default_factory=list)
    # A worker confirmed that the household missed its interview and did not get in touch after
    # (7 CFR 273.2(g)(3); RICR 1.3.7(B); #45). None: not considered.
    interview_missed: InterviewMissed | None = None
    # Why it could not be decided by day 30, when that was the household's doing: then the month
    # of application is not paid (RICR 1.3.8(C)(1)(b), (d); 7 CFR 273.2(h)(2)(ii); #132).
    late_on_day_30: list[LateOnDay30] = Field(default_factory=list)
    # Deciding the first month of a recertification's new period: what the household had not
    # done by the end of the period it renews, when that was its doing. That month is then paid
    # from the day it did it (7 CFR 273.14(e)(2); RICR 1.7(D)(3)(c); #45).
    late_after_period: list[LateOnDay30] = Field(default_factory=list)
    # Filed after the household's certification period ended, the application delayed by the
    # agency's fault: the day the new period should have begun, from which the month of
    # application is paid (7 CFR 273.14(e)(3); RICR 1.7(D)(3)(d); #45). None: from the day it
    # applied.
    restored_from: date | None = None

    @model_validator(mode="after")
    def _known_people(self) -> Self:
        known = [p.id for p in self.people]
        if len(set(known)) != len(known):
            raise ValueError("each person is listed once")
        used = {
            self.applicant,
            *(i.person for i in self.income),
            *(e.paid_by for e in self.expenses),
        }
        used |= {o.person for r in self.resources for o in r.owners}
        if not used <= set(known):
            raise ValueError("every fact must be about someone on the application")
        return self


# Status categories in the terms of ``snap.noncitizen.status_treatment``.
STATUSES: dict[ImmigrationStatus, SnapStatus] = {
    ImmigrationStatus.US_CITIZEN: SnapStatus.CITIZEN,
    ImmigrationStatus.US_NATIONAL: SnapStatus.NATIONAL,
    ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT: SnapStatus.LPR,
    ImmigrationStatus.REFUGEE: SnapStatus.REFUGEE,
    ImmigrationStatus.ASYLEE: SnapStatus.ASYLEE,
    ImmigrationStatus.WITHHOLDING_OF_REMOVAL: SnapStatus.DEPORTATION_WITHHELD,
    ImmigrationStatus.CUBAN_HAITIAN_ENTRANT: SnapStatus.CUBAN_HAITIAN_ENTRANT,
    ImmigrationStatus.COFA_MIGRANT: SnapStatus.COFA,
    ImmigrationStatus.PAROLEE: SnapStatus.PAROLEE,
    ImmigrationStatus.CONDITIONAL_ENTRANT: SnapStatus.CONDITIONAL_ENTRANT,
    ImmigrationStatus.BATTERED_NONCITIZEN: SnapStatus.BATTERED,
    ImmigrationStatus.TRAFFICKING_VICTIM: SnapStatus.TRAFFICKING_VICTIM,
    ImmigrationStatus.AMERASIAN: SnapStatus.AMERASIAN,
    ImmigrationStatus.SPECIAL_IMMIGRANT_VISA: SnapStatus.IRAQI_AFGHAN_SIV,
    ImmigrationStatus.TEMPORARY_PROTECTED_STATUS: SnapStatus.OTHER_LAWFUL,
    ImmigrationStatus.DEFERRED_ACTION: SnapStatus.OTHER_LAWFUL,
    ImmigrationStatus.NONIMMIGRANT: SnapStatus.OTHER_LAWFUL,
    ImmigrationStatus.OTHER_LAWFULLY_PRESENT: SnapStatus.OTHER_LAWFUL,
    ImmigrationStatus.UNDOCUMENTED: SnapStatus.UNDOCUMENTED,
    # AMERICAN_INDIAN_BORN_ABROAD is left out: since P.L. 119-21 this group takes part only as
    # permanent residents (7 U.S.C. 2015(f)(2); RICR 1.4.2(D)(2)(a); 8 CFR 289.2), so the status
    # alone stays unknown until a permanent residence is recorded (#105).
}
# What an address says about living in an institution. The others can be either kind.
PLACES: dict[LivingArrangement, Institution] = {
    LivingArrangement.PRIVATE_RESIDENCE: Institution.NONE,
    LivingArrangement.HOMELESS: Institution.NONE,
    LivingArrangement.SHELTER: Institution.HOMELESS_SHELTER,
    LivingArrangement.NURSING_FACILITY: Institution.INSTITUTION,
    LivingArrangement.ICF_IID: Institution.INSTITUTION,
    LivingArrangement.INCARCERATED: Institution.INSTITUTION,
}
HOMELESS = frozenset({LivingArrangement.HOMELESS, LivingArrangement.SHELTER})  # 7 CFR 271.2
FACILITIES = {
    "home": Institution.NONE,
    "institution": Institution.INSTITUTION,
    "exempt_facility": Institution.EXEMPT_FACILITY,
}
# What the second person of a relationship is to the first.
RELATED_AS = {"spouse": "spouse", "parent": "child", "parental_control": "child_in_care"}
JOBS = frozenset({IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT})
# Kinds that can be one of the benefits that make someone disabled (RICR 1.4.11(A)(2), (5)-(9)).
MAY_BE_FOR_DISABILITY = frozenset(
    {IncomeType.SOCIAL_SECURITY, IncomeType.VETERANS_BENEFITS, IncomeType.PENSION}
)
EARNINGS = JOBS | {IncomeType.TIPS}
# The answers on the records of school and work, by the names the rules about members use.
# The answers on the records of school and work, by the names the rules about members use, each
# with the answers on the record it comes from. Each can be proved by itself (#155).
SCHOOL_ANSWERS = {
    "enrolled_half_time": ("level", "enrollment"),
    "full_time": ("enrollment",),
    "work_study": ("work_study",),
    "on_the_job_training": ("on_the_job_training",),
    "training_program_placement": ("training_program_placement",),
    "adequate_child_care": ("adequate_child_care",),
    "in_school_or_training_half_time": ("enrollment",),
}
WORK_ANSWERS = {
    "unfit": ("unfit",),
    "complying_with_tanf_work": ("complying_with_ri_works",),
    "cares_for_incapacitated": ("cares_for_incapacitated",),
    "unemployment_compensation": ("unemployment_claim",),
    "treatment_program": ("other_exemption",),
    "indian": ("indian",),
    "waived_area": ("waived_area",),
    "unpaid_work_hours": ("unpaid_hours",),
    "work_program_hours": ("program_hours",),
    "workfare": ("workfare",),
    "countable_months_used": ("countable_months",),
    "worked_80_hours_in_30_days": ("worked_80_hours_in_30_days",),
    "lost_regaining_work": ("lost_regaining_work", "extension_months"),
    "kind": ("sanctioned", "sanction_kind", "sanction_occurrence", "sanction_violation_date"),
}
WITHOUT = "Without what is not verified"  # the label of that step
# Whose income counts, but who need not receive assistance for the household to be eligible because
# everyone does (273.2(j)(2)(ix); RICR 1.5.1(J)(1)). So is anyone one of these rules bars as well,
# and someone out for not giving or applying for a Social Security number: FNS Handbook 310 (Change
# 1, October 27, 2025) section 846 names them among those left out of the question (C17, #143).
LEFT_ASIDE = frozenset(
    {Ineligibility.NONCITIZEN, Ineligibility.WORK_REQUIREMENT, Ineligibility.NO_SSN}
)
LEFT_ASIDE_BY = (snap_immigration_status.id, snap_student.id)
# Reasons for which someone is out, but might not be with another income: earnings and unemployment
# compensation except them from the time limit, for example, and SSI shows a disability.
TURN_ON_INCOME = frozenset({LPR_CONDITION, TIME_LIMIT, STUDENT})
Categorical = Literal["none", "all_assistance", "tanf_service"]


def snap_age(born: date, applied: date, elderly_from: int) -> int:
    """Age on the application date, or on the first day of a later month that is decided. Someone
    who turns 60 before the end of that month already counts as 60 (RICR 1.4.11(A)(1))."""

    def age_on(day: date) -> int:
        return day.year - born.year - ((day.month, day.day) < (born.month, born.day))

    month_end = add_months(applied, 1) - timedelta(days=1)
    return elderly_from if age_on(month_end) == elderly_from else age_on(applied)


# Figures from the steps that are repeated at the top of the determination.
FIGURES = ("gross_income", "net_income")
BENEFIT = ("monthly_allotment", "initial_month_allotment", "issued_with_next_month")
PERIOD = (
    "certification_type",
    "reporting",
    "certification_months",
    "certification_start",
    "certification_end",
    "interim_report_month",
    "report_income_over",
)


class _Case:
    """One application while it is being decided: its facts in the terms the SNAP rules take,
    and what the steps so far have worked out."""

    def __init__(self, ctx: RuleContext, given: "SnapAssessmentFacts") -> None:
        self.ctx = ctx
        self.facts = facts = given.on_record
        self.verified_only, self.ask_first = given.verified_only, given.ask_first
        self.people = {p.id: p for p in facts.people}
        self.applied = ctx.date(RelevantDate.APPLICATION_DATE)
        on = max(self.applied, ctx.date(RelevantDate.BENEFIT_MONTH))
        self.later_month = on > self.applied
        elderly_from = ctx.parameter("snap.household.ages").number("elderly_from")
        self.elderly_from = int(elderly_from)
        self.age_on_record = {
            p.id: ctx.derive(
                f"age[{p.id}]",
                lambda born: snap_age(born, on, self.elderly_from),
                read(ctx, f"birth_date[{p.id}]", p.birth_date, p.birth_record or Recorded()),
            )
            for p in facts.people
        }
        # Only those known. Every member's is, by the time anything is decided from it.
        self.ages: dict[Ref, int] = {
            p: a.value for p, a in self.age_on_record.items() if not a.missing
        }
        self.members: list[Ref] = []  # who buys and prepares food together, as listed
        self.disabled: dict[Ref, bool | None] = {}  # as reported
        self.disability: dict[Ref, Criterion] = {}  # how that was worked out
        self.not_shown: dict[Ref, Recorded] = {}  # disabilities left out until verified
        self.in_doubt: dict[Ref, Recorded] = {}  # what another source contradicts about one
        self.monthly: dict[int, Decimal | None] = {}  # income by its place in the list
        self.ineligible: dict[Ref, str] = {}  # who cannot take part, and why
        self.out: dict[Ref, Criterion] = {}  # what was checked about them, as reported
        self.reasons: dict[Ref, list[str]] = {}
        self.until: dict[Ref, date] = {}  # who can take part for a limited time only
        self.newborns: set[Ref] = set()  # whose number can wait for the next recertification

    # -- steps ----------------------------------------------------------------------------

    def doubts(self) -> list[InputUse]:
        """What another source contradicts about who lives in the home, how they live there and
        how old they are. All the rest depends on that."""
        facts = self.facts
        groups = (group for group in facts.living_together if facts.applicant in group)
        home = next(groups, [facts.applicant])
        meals = facts.purchase_and_prepare_together
        eat_together = {p for group in meals if len(group) > 1 for p in group}
        said: list[tuple[str, Ref, object, Recorded | None]] = []
        for p in facts.people:
            said.append(("lives_together", p.id, p.id in home, p.lives_with_record))
            if p.id in home:
                arrangement = p.living.arrangement if p.living else None
                said += [
                    ("birth_date", p.id, p.birth_date, p.birth_record),
                    ("living_arrangement", p.id, self._place(p), p.place_record),
                    ("arrangement", p.id, arrangement, p.living),
                    ("eats_together", p.id, p.id in eat_together, p.eats_with_record),
                ]
        said += [
            ("relationship", r.b, RELATED_AS[r.kind], r)
            for r in facts.relationships
            if r.a in home and r.b in home
        ]
        # Not ``read``: a child can have two relationships, and so two values of the same name.
        return [
            InputUse(
                f"{fact}[{p}]",
                value,
                str(record.source),
                record.verification,
                verify=True,
                fact_id=record.fact_id,
            )
            for fact, p, value, record in said  # without a value it is asked anyway
            if value is not None and record is not None and record.contradicted
        ]

    def known_ages(self, people: Iterable[Ref]) -> Criterion:
        ages = [self.age_on_record[p] for p in people]
        day = "first day of the month" if self.later_month else "application date"
        return self.ctx.establish(f"Ages on the {day}", *ages)

    def incomes(self) -> dict[int, Criterion]:
        """The monthly amount of each income of someone in the household."""
        steps = {}
        for n, item in enumerate(self.facts.income):
            if item.person in self.members:
                steps[n] = self.ctx.apply(snap_monthly_income, self._income(item))
                found = steps[n].find("monthly_income")
                assert found is not None  # noqa: S101 (always derived)
                self.monthly[n] = found.value
        return steps

    def disabilities(self) -> None:
        """Whether each member is disabled, where something on record says they could be and it
        could matter."""
        adult = self.ctx.parameter("snap.disability_income_from_age").number()
        for p in self.members:
            person = self.people[p]
            ssi = next(iter(self._received(p, {IncomeType.SSI})), None)
            paid = self._received(p, MAY_BE_FOR_DISABILITY) if self.ages[p] >= adult else []
            self.disabled[p] = False
            on_record = ssi or paid or person.findings or person.benefits
            if not on_record or self._elderly_is_enough(p):
                continue
            step = self.ctx.apply(
                snap_disability,
                SnapDisabilityFacts(
                    person=p,
                    ssi=ssi,
                    other_income=next(iter(paid), None),
                    findings=person.findings,
                    benefits=person.benefits,
                ),
            )
            answer = step.find("disabled")
            assert answer is not None  # noqa: S101 (always established)
            self.disabled[p] = answer.value
            (shown_by,) = answer.derived_from
            record = Recorded(
                fact_id=shown_by.fact_id,
                source=EvidenceSource(shown_by.source),
                verification=shown_by.verification or VerificationStatus.UNVERIFIED,
            )
            if record.contradicted:
                self.in_doubt[p] = record
            if self.verified_only and step.outcome is Outcome.PENDING_VERIFICATION:
                step = self._until_shown(p, step, record)
            self.disability[p] = step

    def _elderly_is_enough(self, person: Ref) -> bool:
        """Whether it makes no difference that someone is disabled, because they are elderly. It
        can let them take part all the same: the time limit goes on until they are 65, and a
        permanent resident can qualify through it."""
        if self.ages[person] < self.elderly_from:
            return False
        status, about = self.people[person].status, self._member(person)
        steps = [self.ctx.apply(snap_abawd_time_limit, about.work)]
        if status and status.status is ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT:
            steps.append(self.ctx.apply(snap_immigration_status, about.immigration))
        return all(step.outcome is Outcome.PASS for step in steps)

    def _until_shown(self, person: Ref, claimed: Criterion, claim: Recorded) -> Criterion:
        """Go on without a disability that still has to be verified. Another benefit could show
        it, so with ``ask_first`` they are asked which ones they receive, if nobody has."""
        step = self.ctx.until_verified("Not disabled until it is verified", claimed)
        # SSI is an income too, and that has to be verified before anything is decided.
        asked = self.people[person].benefits or self.receives(person, IncomeType.SSI)
        if asked or not self.ask_first:
            self.not_shown[person] = claim
            return step
        self.disabled[person] = None
        said = ReportedDisability(
            determined_by=DisabilitySource.SELF_REPORTED, **claim.model_dump()
        )
        ask = self.ctx.apply(snap_disability, SnapDisabilityFacts(person=person, findings=[said]))
        return self.ctx.all_of("Without what is not verified", step, ask)

    def taking_part(self) -> list[Criterion]:
        """Whether each member can take part. One person who cannot does not stop the others:
        what matters for them is that it is settled."""
        steps = []
        for p in self.members:
            about = self._member(p)
            reported = check = self.ctx.apply(snap_member, about)
            why, last = check.find("ineligibility"), check.find("takes_part_until")
            if last is not None:
                self.until[p] = last.value
            if self.verified_only and check.outcome is not Outcome.FAIL and facts_to_verify(check):
                check, why = self._without_claims(p, about, check)
            if check.outcome is Outcome.FAIL:
                assert why is not None  # noqa: S101 (always derived)
                self.ineligible[p], self.reasons[p] = why.value, check.reason_codes()
                self.out[p] = reported
                settled = self.ctx.derive(f"does_not_take_part[{p}]", lambda why: why, why)
                check = self.ctx.any_of(
                    "Does not take part, which does not stop the others",
                    check,
                    self.ctx.establish("Budgeted as someone who does not take part", settled),
                )
            steps.append(check)
        return steps

    def incomes_that_could_let_in(self) -> list[int]:
        """The incomes another source contradicts of those who might not be out with another one:
        of another kind, say. By their place in the list."""
        return [
            n
            for n, item in enumerate(self.facts.income)
            if item.contradicted and TURN_ON_INCOME.issuperset(self.reasons.get(item.person, [""]))
        ]

    def _without_claims(
        self, person: Ref, about: SnapMemberFacts, reported: Criterion
    ) -> tuple[Criterion, InputUse | None]:
        """Whether someone can take part without what still has to be verified about them, and
        why not. They cannot until it is verified, unless an answer nobody has given yet could
        let them take part without it. Then that is asked first.

        Whether they are a student who cannot take part is not left open: none of a student's
        income counts, so it has to be settled."""
        claims = self.ctx.until_verified("What they reported", reported)
        shown = self.ctx.apply_verified_only(snap_member, about)
        why = shown.find("ineligibility")
        if why is not None and why.value == Ineligibility.STUDENT.value:
            return reported, why
        if shown.outcome is not Outcome.FAIL or why is None:
            return self.ctx.all_of("Without what is not verified", claims, shown), why
        verified = self.ctx.derive(f"verified[{person}]", lambda _: False, why)
        return self.ctx.all_of(
            "Cannot take part until it is verified",
            claims,
            self.ctx.is_true(verified, label="It is verified", reason_fail=NOT_VERIFIED),
        ), why

    # -- the household --------------------------------------------------------------------

    def household(self, *, decided: bool = False) -> SnapHouseholdFacts:
        """Who cannot take part is worked out from the household, so at first it is left out.
        ``decided``: with it, for budgeting. Where the applicant lives is then taken for a home
        if nobody has said: the first household step still asks."""
        return SnapHouseholdFacts(
            applicant=self.facts.applicant,
            people=[self._person(p, decided) for p in self.facts.people],
            relationships=self.facts.relationships,
            living_together=self.facts.living_together,
            purchase_and_prepare_together=self.facts.purchase_and_prepare_together,
        )

    def _place(self, p: ReportedPerson) -> Institution | None:
        """What kind of place they live in, as far as living in an institution goes."""
        if p.living is not None and p.living.place is not None:
            return FACILITIES[p.living.place]
        where = p.stay or p.living_arrangement
        if where is None and p.id != self.facts.applicant:
            return Institution.NONE  # nothing says they live anywhere but with the applicant
        return PLACES.get(where) if where else None

    def _person(self, p: ReportedPerson, decided: bool) -> SnapPerson:
        living, place = p.living, self._place(p)
        why = self.ineligible.get(p.id)
        return SnapPerson(
            id=p.id,
            age=self.ages.get(p.id),
            arrangement=living.arrangement if living else None,
            pays_reasonable_board=living.pays_reasonable_board if living else None,
            included_at_household_request=living.joins_household if living else None,
            institution=Institution.NONE if place is None and decided else place,
            ineligibility=Ineligibility(why) if why else None,
        )

    def _with(self, kind: str, child: Ref) -> list[Ref]:
        """Who in the household is the parent of, or has parental control of, ``child``."""
        return [
            r.a
            for r in self.facts.relationships
            if r.kind == kind and r.b == child and r.a in self.members
        ]

    def _guardians(self, child: Ref) -> list[Ref]:
        return self._with("parent", child) or self._with("parental_control", child)

    def _single_parent(self, person: Ref, child: Ref) -> bool:
        """Of one of their children: the only parent living with the child, whether married or
        not, or, where no parent does, not living with a spouse (7 CFR 273.5(b)(10))."""
        parents = self._with("parent", child)
        spouses = {
            q
            for r in self.facts.relationships
            if r.kind == "spouse" and person in (r.a, r.b)
            for q in (r.a, r.b)
            if q != person
        }
        return parents == [person] if parents else spouses.isdisjoint(self.members)

    # -- income and work ------------------------------------------------------------------

    def _income(self, item: ReportedIncome) -> SnapIncomeFacts:
        school = self.people[item.person].enrollment
        return SnapIncomeFacts(
            item=item,
            for_member=item.for_person in self.members,
            age=self.ages[item.person],
            under_parental_control=bool(self._guardians(item.person)),
            in_elementary_or_high_school=None if school is None else school.attends("secondary"),
            school_record=school,
        )

    def _received(self, person: Ref, types: Collection[IncomeType]) -> list[ReportedIncome]:
        return [
            i for i in self.facts.income if i.person == person and i.type in types and i.amount > 0
        ]

    def receives(self, person: Ref, *types: IncomeType) -> bool:
        return bool(self._received(person, types))

    def has_own_income(self, person: Ref) -> bool:
        """Any that counts, or whose amount is not known yet. An RI Works grant is the family's
        (RICR 1.5.6(A)(1)(a)(2)(BB))."""
        return any(
            self.monthly[n] != 0
            for n, i in enumerate(self.facts.income)
            if i.person == person and i.type is not IncomeType.TANF
        )

    def _income_in_doubt(self, person: Ref, types: Collection[IncomeType]) -> Recorded | None:
        """One of their incomes of these kinds that another source contradicts."""
        return next((i for i in self._received(person, types) if i.contradicted), None)

    def in_grant(self, person: Ref) -> bool | None:
        """Whether an RI Works grant covers them, or None when nobody has said. The grant is on
        record for the person it is paid to, and does not say whom it is for. That person need
        not share their meals or, as far as anyone knows, their home. One that is not paid out,
        because it is suspended or too small, is on record for those it covers. If another source
        contradicts that someone has none, the others may be covered too."""
        answers = {p: about.ri_works for p, about in self.people.items()}
        if (answer := answers[person]) is not None:
            return answer.covered
        granted = any(
            self.receives(p, IncomeType.TANF) or (a is not None and (a.covered or a.contradicted))
            for p, a in answers.items()
        )
        return None if granted else False

    def assisted(self, person: Ref) -> bool | None:
        """Whether they receive SSI or RI Works, or None when nobody has said or another source
        contradicts what was said about the grant."""
        if self.receives(person, IncomeType.SSI):
            return True
        answer = self.people[person].ri_works
        return None if answer and answer.contradicted else self.in_grant(person)

    def _left_aside(self, person: Ref) -> tuple[bool, list[InputUse]]:
        """Whether someone is out for a reason, even a second one, for which they need not receive
        assistance (``LEFT_ASIDE``). If not, what could still show it: answers that nobody has
        given or that still have to be verified, and a disqualification."""
        if person not in self.out:
            return False, []
        check = self.out[person]
        by_rule = [step for step in check.walk() if step.rule and step.rule.id in LEFT_ASIDE_BY]
        if self.ineligible[person] in LEFT_ASIDE or any(s.outcome is Outcome.FAIL for s in by_rule):
            return True, []
        unsaid = dict.fromkeys(fact.fact for step in by_rule for fact in facts_needed(step))
        open_facts = [InputUse(f"{fact}[{person}]", None, SOURCE) for fact in unsaid]
        open_facts += _to_settle(by_rule, claims=True)
        found = check.find("disqualifications")
        assert found is not None  # noqa: S101 (always read)
        contradicted = found.verification is VerificationStatus.DISCREPANT
        if found.missing or (
            found.unverified and (contradicted or Ineligibility.WORK_REQUIREMENT in found.value)
        ):
            open_facts.append(found)
        return False, open_facts

    def no_obstacle(self, person: Ref) -> bool | None:
        """Whether the household can be eligible because everyone in it receives assistance, as
        far as they go. None while that is open."""
        receives = self.assisted(person)
        left_aside, open_facts = self._left_aside(person)
        if receives or left_aside:
            return True
        return None if receives is None or open_facts else False

    def open_obstacle(self, person: Ref) -> Criterion:
        """What would show it, while it is open."""
        ctx, ways = self.ctx, []
        if self.assisted(person) is None:
            covered = grant_covers(ctx, person, self.people[person].ri_works)
            ways.append(ctx.is_true(covered, label=f"{person}: the RI Works grant covers them"))
        _, open_facts = self._left_aside(person)
        if open_facts:
            left_aside = ctx.derive(f"left_aside[{person}]", lambda *_: False, *open_facts)
            label = f"{person}: out over their status, as a student or over a work requirement"
            way = ctx.is_true(left_aside, label=label)
            if any(used.name.startswith("disabled") for used in open_facts):
                way = ctx.all_of(label, self.disability[person], way)  # what is open about that
            ways.append(way)
        return ways[0] if len(ways) == 1 else ctx.any_of(f"{person}: either is enough", *ways)

    def is_disabled(self, person: Ref) -> bool:
        """For the budget: as reported, unless it is left out until it is verified."""
        return bool(self.disabled[person]) and person not in self.not_shown

    def _weekly_hours(self, person: Ref) -> tuple[Decimal | None, Recorded | None]:
        """Paid hours a week, and the record that shows them: as recorded for the work rules, or
        else what the jobs add up to."""
        work = self.people[person].work
        if work is not None and work.weekly_hours is not None:
            return work.weekly_hours, work.of("weekly_hours")
        jobs = self._received(person, JOBS)
        records = [job.hours_record or job for job in jobs]
        # One that has to be settled or else verified, if there is any.
        shown_by = min(records, key=lambda r: (not r.contradicted, r.accepted), default=None)
        return _total([job.hours_per_week for job in jobs]), shown_by

    def _weekly_earnings(self, person: Ref) -> Decimal | None:
        weeks = self.ctx.parameter("snap.income_conversion").number("weekly")
        earned = _total(
            [
                self.monthly[n]
                for n, i in enumerate(self.facts.income)
                if i.person == person and i.type in EARNINGS
            ]
        )
        return None if earned is None else earned / weeks

    # -- one member -----------------------------------------------------------------------

    def _ssn_due(self, p: ReportedPerson) -> date | None:
        """The last day someone without a number can take part before it has to be given, if
        that is later than the decision. After expedited service, up to the second full month
        (273.2(i)(4)(i)(B); RICR 1.3.9(D)(2)). For a baby, six months after the month of birth,
        or the next recertification if that is later (273.6(b)(4); see ``_concluded``)."""
        ends = []
        if self.facts.number_postponed:
            applied = self.ctx.date(RelevantDate.APPLICATION_DATE)
            months = int(self.ctx.parameter("snap.expedited.ssn_months").number())
            ends.append(add_months(applied, 1 + months) - timedelta(days=1))
        if p.birth_date is not None:
            months = int(self.ctx.parameter("snap.ssn_newborn_months").number())
            newborn = add_months(p.birth_date, 1 + months) - timedelta(days=1)
            if newborn >= self.ctx.date(RelevantDate.BENEFIT_MONTH):
                self.newborns.add(p.id)
                ends.append(newborn)
        return max(ends, default=None)

    def _member(self, person: Ref) -> SnapMemberFacts:
        p = self.people[person]
        work = p.work or ReportedWork()
        school = p.enrollment
        month = self.ctx.date(RelevantDate.BENEFIT_MONTH)
        hours, hours_shown_by = self._weekly_hours(person)
        earnings = self._weekly_earnings(person)
        unemployment = next(iter(self._received(person, {IncomeType.UNEMPLOYMENT})), None)
        # Whatever another source contradicts is settled first (273.2(f)(4)(iv)).
        records: dict[str, Recorded | None] = {
            **{name: school and school.of(*on) for name, on in SCHOOL_ANSWERS.items()},
            **{name: p.work and p.work.of(*on) for name, on in WORK_ANSWERS.items()},
            "weekly_work_hours": hours_shown_by,
            "weekly_earnings": self._income_in_doubt(person, EARNINGS),
            "unemployment_compensation": unemployment
            or (p.work and p.work.of(*WORK_ANSWERS["unemployment_compensation"])),
            "pregnant": p.pregnancy_record,
            "receives_tanf": p.ri_works,
            "disabled": self._disability_record(person),
        }
        evidence = {name: record for name, record in records.items() if record}
        children = [c for c in self.members if person in self._guardians(c)]
        ages = [self.ages[c] for c in children]
        young = self.ctx.parameter("snap.student.limits").number("dependent_without_care_under")
        all_assisted = all(self.assisted(m) for m in self.members)
        return SnapMemberFacts(
            takes_part_elsewhere=p.takes_part_elsewhere,
            disqualifications=p.disqualifications,
            ssn=SsnAnswer.DEEMED if p.ssn is None and all_assisted else p.ssn,
            ssn_due=self._ssn_due(p) if p.ssn in (None, SsnAnswer.POSTPONED) else None,
            immigration=self._immigration(p),
            student=SnapStudentFacts(
                person=person,
                age=self.ages[person],
                enrolled_half_time=school.in_school("post_secondary") if school else None,
                full_time=school.enrollment == "full_time" if school else None,
                unfit=work.unfit,
                disabled=self.disabled[person],
                receives_tanf=self.in_grant(person),
                weekly_work_hours=hours,
                self_employed=self.receives(person, IncomeType.SELF_EMPLOYMENT),
                weekly_earnings=earnings,
                work_study=school.work_study if school else None,
                on_the_job_training=school.on_the_job_training if school else None,
                training_program_placement=school.training_program_placement if school else None,
                dependent_ages=ages,
                adequate_child_care=school.adequate_child_care if school else None,
                single_parent=any(
                    self.ages[c] < young and self._single_parent(person, c) for c in children
                ),
                evidence=evidence,
            ),
            work=SnapWorkFacts(
                person=person,
                age=self.ages[person],
                head_of_household=person == self.facts.applicant,
                in_school_or_training_half_time=school.in_school() if school else None,
                unfit=work.unfit,
                disabled=self.disabled[person],
                complying_with_tanf_work=work.complying_with_ri_works,
                responsible_for_child_ages=ages,
                cares_for_incapacitated=work.cares_for_incapacitated,
                unemployment_compensation=self.receives(person, IncomeType.UNEMPLOYMENT)
                or work.unemployment_claim,
                treatment_program=work.other_exemption,
                weekly_work_hours=hours,
                weekly_earnings=earnings,
                ssi_joint_applicant=None,  # exempts from registering only, never the time limit
                household_member_ages=[self.ages[m] for m in self.members if m != person],
                pregnant=p.pregnant,
                indian=work.indian,
                waived_area=work.waived_area,
                unpaid_work_hours=work.unpaid_hours,
                work_program_hours=work.program_hours,
                workfare=work.workfare,
                countable_months=work.countable_months,
                worked_80_hours_in_30_days=work.worked_80_hours_in_30_days,
                lost_regaining_work=work.lost_regaining_work,
                extension_months=work.extension_months,
                # Benefits for the month of application start on the day of application.
                full_month=self.applied <= month,
                evidence=evidence,
            ),
            work_sanction=WorkViolation(
                person=person,
                kind=work.sanction_kind if work.sanctioned else None,
                occurrence=work.sanction_occurrence,
                violation_date=work.sanction_violation_date,
                compliance_date=work.sanction_compliance_date,
                good_cause=work.sanction_good_cause,
                exempt=work.sanction_exempt,
                evidence=evidence,
            ),
            evidence={
                name: record
                for name, record in (
                    ("disqualifications", p.disqualification_record),
                    ("ssn", p.ssn_record),
                )
                if record
            },
        )

    def _disability_record(self, person: Ref) -> Recorded | None:
        """The record behind whether they are disabled, if the rules about members have to know
        it. Otherwise a disability is verified in a step of its own."""
        return self.not_shown.get(person) or self.in_doubt.get(person)

    def _immigration(self, p: ReportedPerson) -> SnapImmigrationFacts:
        """Their status, and what a permanent resident answered about the conditions. What is on
        the status record is verified with it, unless one of them is proved by itself (#155).
        The rest has to be verified too, unless the status record is enough without it."""
        recorded, declined = p.status, p.status_declined
        if recorded is None and declined:
            return SnapImmigrationFacts(
                person=p.id,
                status=None,
                declined=True,
                source=declined.source,
                evidence={"status_declined": declined},
            )
        if recorded is None:
            return SnapImmigrationFacts(person=p.id, status=None)
        asked = p.conditions
        before = [recorded.prior_status] if recorded.prior_status else []
        earlier = before + (asked.earlier_statuses if asked else [])
        groups = list(asked.groups) if asked else []
        if ImmigrationStatus.AMERICAN_INDIAN_BORN_ABROAD in earlier:
            groups.append(SnapGroup.AMERICAN_INDIAN_BORN_ABROAD)
        held = [STATUSES[s] for s in earlier if s in STATUSES]
        military, since = recorded.military_connection, recorded.granted_on
        # The status is verified by its own proof. The other answers on its record go with it,
        # unless one of them is proved and the other not (#155).
        shown_by = recorded.of("status")
        evidence: dict[str, Recorded] = {
            name: own
            for name, answer in (
                ("earlier_statuses", "prior_status"),
                ("military_connection", "military_connection"),
                ("qualified_since", "granted_on"),
                ("work_quarters", "qualifying_quarters"),
            )
            if (own := recorded.of(answer)) != shown_by
        }
        if claim := self._disability_record(p.id):
            evidence["disabled"] = claim
        if asked:
            if not any(self._exempts(s) for s in before):
                evidence |= {"earlier_statuses": asked, "exempt_groups": asked}
            if not military:
                military, evidence["military_connection"] = asked.military_connection, asked
            if not self._long_enough(since) and (told := asked.qualified_since):
                since = min(since or told, told)
                evidence["qualified_since"] = asked
            evidence["lawfully_residing_on_august_22_1996"] = asked
        return SnapImmigrationFacts(
            person=p.id,
            status=STATUSES.get(recorded.status),
            birth_date=p.birth_date,
            # One that exempts is enough. Without the answers, others may be missing.
            earlier_statuses=held if asked or held else None,
            groups=groups if asked or groups else None,
            qualified_since=since,
            work_quarters=recorded.qualifying_quarters,
            disabled=self.disabled[p.id],
            military_connection=military,
            lawfully_residing_on_august_22_1996=asked.lawfully_residing_on_august_22_1996
            if asked
            else None,
            # A status that is not verified yet: they may choose not to document it.
            declined=declined is not None,
            source=shown_by.source,
            verification=shown_by.verification,
            fact_id=recorded.fact_id,
            evidence=evidence | ({"status_declined": declined} if declined else {}),
        )

    def _exempts(self, status: ImmigrationStatus) -> bool:
        """Whether having had ``status`` frees a permanent resident from the conditions."""
        free = self.ctx.parameter("snap.noncitizen.lpr_without_conditions").value
        assert isinstance(free, dict)  # noqa: S101 (a keyed parameter file)
        known = STATUSES.get(status, SnapGroup.AMERICAN_INDIAN_BORN_ABROAD)
        return free.get(known.value) is True

    def _long_enough(self, since: date | None) -> bool:
        """Whether five years in a qualified status have passed since then."""
        needed = self.ctx.parameter("snap.noncitizen.qualified_months").number()
        month = self.ctx.date(RelevantDate.BENEFIT_MONTH)
        return since is not None and months_between(since, month) >= needed


def _total(amounts: list[Decimal | None]) -> Decimal | None:
    """Their sum, or None when one of them is not known."""
    known = [a for a in amounts if a is not None]
    return sum(known, ZERO) if len(known) == len(amounts) else None


class SnapAssessmentFacts(BaseModel):
    """What is on record, and whether to go without what still has to be verified."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    on_record: SnapEligibilityFacts
    verified_only: bool = False
    ask_first: bool = False  # then ask about other benefits before leaving out a disability


@rule(
    id="snap.assessment",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.1, 273.2(f), (j), 273.10, 273.11(c), (d); 218-RICR-20-00-1 sections "
        "1.2, 1.4, 1.5, 1.6, 1.15",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={NOT_VERIFIED: "Cannot take part until something they reported is verified"},
)
def snap_assessment(ctx: RuleContext, given: SnapAssessmentFacts) -> Criterion:
    """SNAP household, income and benefit

    Works out who is in the household and who of them can take part, the monthly income,
    expenses and resources that count, and from those the allotment and the certification
    period.

    A person who cannot take part does not make the others ineligible. The household is denied
    when nobody can take part, when it is over a limit, or when its benefit would be zero.

    A household over the limits is asked whether it has been authorized a TANF-funded service,
    or whether its RI Works grant covers everyone, only if that would make it eligible.

    It is assessed on everything it reported, or only on what has been verified. Then a bill
    that still has to be verified is not deducted, a disability that has not been shown does
    not count, and a person who could take part only once something is verified is left out,
    with their income counted like that of others who cannot. Income and resources are not
    left out: they have to be verified first.

    What another source contradicts about the people in the home is settled before anything is
    decided: whether they live there, how they are related, how old they are, and whether they
    buy and prepare food with the others. Until then the rest goes by what was reported.
    """
    title = "SNAP household, income and benefit"
    facts, verified_only = given.on_record, given.verified_only
    case = _Case(ctx, given)

    # What another source contradicts about the people in the home is settled before anything is
    # decided: the rest, worked out from what they reported, could turn out otherwise.
    doubts = case.doubts()
    first = [ctx.establish(OTHER_INFORMATION, *doubts)] if doubts else []

    # Who buys and prepares food together, whether or not each of them can take part.
    household = ctx.apply(snap_household, case.household())
    if household.outcome is Outcome.FAIL:
        return _concluded(ctx, ctx.resting_on(title, first, *first, household), case)
    together = household.find("snap_household_members")
    case.members = [p for p in case.people if together and p in together.value]
    ages = case.known_ages(case.members or case.people)
    if together is None or ages.outcome is Outcome.UNKNOWN:
        # What holds for each person depends on who is in the household and how old they are (a
        # young child can except an adult from the time limit), so these are settled first.
        return _concluded(ctx, ctx.all_of(title, *first, household, ages), case)
    members = case.members

    # What each of them receives, whether they are disabled, and who can take part.
    incomes = case.incomes()
    case.disabilities()
    basis = [*first, household, ages, *case.taking_part()]
    open_incomes = case.incomes_that_could_let_in()
    in_doubt = [incomes[n] for n in open_incomes]
    budgeted = case.household(decided=True)
    standing = ctx.apply(snap_household, budgeted)
    if standing.outcome is Outcome.FAIL:  # nobody can take part
        unsettled = [*first, *in_doubt]
        result = ctx.resting_on(title, unsettled, *basis, *in_doubt, standing)
        return _concluded(ctx, result, case, standing)
    found_roles = standing.find("member_roles")
    assert found_roles is not None  # noqa: S101 (set once the household stands)
    roles: dict[Ref, str] = found_roles.value
    counted = [p for p in members if roles[p] != "nonmember"]
    takes_part = [p for p in counted if roles[p] == "member"]
    special = [p for p in counted if case.ages[p] >= case.elderly_from or case.is_disabled(p)]
    # A disability counts for those who take part, or whose deductions go on without them.
    whole = [p for p in counted if roles[p] in ("member", "excluded_full")]
    basis += [step for p, step in case.disability.items() if p in whole]
    beside = [
        ctx.alongside(f"{p}: disability, which changes nothing while they do not take part", step)
        for p, step in case.disability.items()
        if p not in whole
    ]

    # What counts of the income, bills and resources of everyone in the household.
    basis += [
        step
        for n, step in incomes.items()
        if facts.income[n].person in counted or n in open_incomes
    ]
    items = [
        SnapIncomeItem(
            person=item.person,
            kind=INCOME_KINDS[item.type],
            monthly_amount=amount,
            source=item.source,
            fact_id=item.fact_id,
        )
        for n, item in enumerate(facts.income)
        if item.person in counted and (amount := case.monthly[n])
    ]
    # With no earnings and only elderly or disabled adults, the household's word is enough for
    # its utility costs (the Elderly Simplified Application Project, RICR 1.24.2, 1.24.5(B)(1)).
    treatment = ctx.parameter("snap.income_treatment")
    earns = any(
        item.person in counted
        and treatment.text(INCOME_KINDS[item.type].value) == "earned"
        and case.monthly[n] != ZERO
        for n, item in enumerate(facts.income)
    )
    simplified = adults_elderly_or_disabled(
        ((case.ages[p], case.is_disabled(p)) for p in takes_part),
        ctx.parameter("snap.certification.periods").number("adult_from"),
        case.elderly_from,
    )
    home = case.people[facts.applicant].living_arrangement
    expenses = ctx.apply(
        snap_expenses,
        SnapExpensesFacts(
            items=facts.expenses,
            roles=roles,
            with_own_income=[p for p in counted if case.has_own_income(p)],
            elderly_or_disabled=special,
            average_expenses=facts.circumstances.average_expenses,
            heating_or_cooling=facts.heating_or_cooling,
            energy_assistance=facts.energy_assistance,
            homeless=home in HOMELESS if home else None,
            utilities_attested=bool(simplified) and not earns,
            verified_only=verified_only,
        ),
    )
    basis.append(expenses)
    resources = ctx.apply(
        snap_countable_resources,
        SnapResourceFacts(
            items=facts.resources,
            roles=roles,
            ages={p: case.ages[p] for p in counted},
            receives_assistance=[p for p in counted if case.assisted(p)],
            may_receive_assistance=[p for p in counted if case.assisted(p) is None],
            coverage={p: answer for p in counted if (answer := case.people[p].ri_works)},
            elderly_or_disabled=any(p in special for p in takes_part),
            disabled=[p for p in counted if case.is_disabled(p)],
        ),
    )
    deductible = expenses.find("deductible_expenses")
    countable = resources.find("countable_resources")
    liquid = resources.find("liquid_resources")
    assert deductible and countable and liquid  # noqa: S101 (always established)

    # Categorical eligibility (273.2(j)(2); RICR 1.5.1(A), (G)). A disqualified member rules it
    # out for everyone, but over a work requirement only the head of household does ((vii)).
    # Every household has the TANF-funded service, DHS's information publication: who may have it
    # goes by income alone (RICR 1.5.1(A)(7), (H)(1)(a)), and USDA's chart of November 2026 says
    # "All households are eligible (publication)" (C19). So nobody is asked; its own limits on
    # gross income apply (snap.income_limit.bbce, bbce_200).
    barred = any(
        kind is not Disqualification.WORK_REQUIREMENT or p == facts.applicant
        for p in members
        for kind in case.people[p].disqualified
    )
    known: Categorical = "tanf_service"
    obstacles = {p: free for p in counted if not (free := case.no_obstacle(p))}
    if barred:
        known = "none"
    elif not obstacles:
        known = "all_assistance"

    def budget(categorical: Categorical, owned: Decimal | None) -> SnapFinancialFacts:
        return SnapFinancialFacts(
            household=budgeted,
            disabled=[p for p in counted if case.is_disabled(p)],
            income=items,
            expenses=SnapExpenses.model_validate(deductible.value),
            countable_resources=owned,
            categorical=categorical,
        )

    def allotment(categorical: Categorical, owned: Decimal | None) -> Criterion:
        initial = not case.later_month
        terms = SnapBenefitFacts(
            financial=budget(categorical, owned),
            initial_month=initial,
            late_on_day_30=case.facts.late_on_day_30 if initial else [],
            late_after_period=case.facts.late_after_period,
            restored_from=case.facts.restored_from if initial else None,
        )
        return ctx.apply(snap_allotment, terms)

    def benefits(owned: Decimal | None) -> Criterion:
        normal = allotment(known, owned)
        if barred or known == "all_assistance" or normal.outcome is Outcome.PASS:
            return normal
        ways = [normal]
        if False not in obstacles.values():
            asked = [case.open_obstacle(p) for p in obstacles]
            through_grant = allotment("all_assistance", owned)
            ways.append(ctx.all_of("Everyone receives SSI or RI Works", *asked, through_grant))
        if len(ways) == 1:
            return normal
        return ctx.any_of("Within the limits, or eligible through assistance", *ways)

    benefit = benefits(countable.value)
    limited = benefit.find("countable_resources") is not None
    if resources.outcome is not Outcome.PASS:
        whatever_it_owns = benefits(None)
        if whatever_it_owns.outcome is Outcome.FAIL:  # over an income limit in any case
            benefit, limited = whatever_it_owns, False
    if limited:
        basis.append(resources)

    # Certification, and expedited service from what was reported.
    farmworker = facts.circumstances.farmworker
    terms = SnapCertificationFacts(
        financial=budget(known, countable.value),
        migrant_farmworker=bool(farmworker),
        liquid_resources=liquid.value,
        destitute_migrant=False if farmworker is False else facts.circumstances.destitute,
        starts_next_month=bool(facts.late_on_day_30),
        renews_until=facts.recertifies,
    )
    steps = [benefit]
    if benefit.outcome is not Outcome.FAIL:
        certification = ctx.apply(snap_certification, terms)
        steps.append(certification)
        kind = certification.find("certification_type")
        if kind is None or kind.value != "esap":  # it would change the period
            asked = read(ctx, "migrant_or_seasonal_farmworker", farmworker, facts.circumstances)
            steps.append(ctx.establish("Migrant or seasonal farm work", asked))
    # Expedited service goes by what was reported, and is for new applications only: not for a
    # household that applies again before its certification period ends (273.2(i)(4)(iv)).
    applied = ctx.date(RelevantDate.APPLICATION_DATE)
    until = facts.certified_until
    if not verified_only and not case.later_month and until is not None and until >= applied:
        certified = ctx.input("certified_until", until, SOURCE)
        ended = ctx.derive("certification_period_over", lambda end: end < applied, certified)
        over = ctx.is_true(ended, label="Applied after the certification period ended")
        beside.append(ctx.alongside("Expedited service", over))
    elif not verified_only and not case.later_month:
        screening = ctx.apply(snap_expedited_service, terms)
        beside.append(ctx.alongside("Expedited service", screening))
    if not limited:
        beside.append(ctx.alongside("Resources, which do not decide it", resources))
    result = ctx.all_of(
        title,
        *basis,
        ctx.resting_on("Benefit and certification", basis, *steps),
        *beside,
    )
    return _concluded(ctx, result, case, standing, steps)


def _concluded(
    ctx: RuleContext,
    result: Criterion,
    case: _Case,
    standing: Criterion | None = None,
    benefit: Iterable[Criterion] = (),
) -> Criterion:
    """Repeat the conclusions at the top of the assessment: who takes part and the figures.
    While facts are missing, only what does not rest on them is given."""
    benefit = list(benefit)

    def repeat(steps: Iterable[Criterion], *names: str) -> None:
        for name in names:
            found = next((f for s in steps if (f := s.find(name)) and not f.missing), None)
            if found is not None:
                ctx.derive(name, lambda value=found.value: value)

    if case.members:
        ctx.derive("household", lambda: case.members)  # everyone who eats together
    if standing is not None and result.outcome is not Outcome.UNKNOWN:
        repeat([standing], "member_roles", "snap_household_size")
        ctx.derive("ineligible_members", lambda: case.reasons)
        repeat(benefit, *FIGURES)
    if result.outcome in (Outcome.PASS, Outcome.PENDING_VERIFICATION):
        repeat(benefit, *BENEFIT, *PERIOD)
        # A baby's number can wait for the next recertification if that is later (273.6(b)(4)).
        found = next((f for s in benefit if (f := s.find("certification_end"))), None)
        end = found.value if found is not None and not found.missing else None
        limited = {
            p: (max(day, end) if p in case.newborns and end else day).isoformat()
            for p, day in case.until.items()
            if p not in case.ineligible
        }
        ctx.derive("members_until", lambda: limited)
    return result


def _disqualifications_to_verify(assessment: Criterion) -> list[InputUse]:
    """The disqualifications on record in the household that still have to be verified."""
    checks = (c for c in assessment.walk() if c.rule and c.rule.id == snap_member.id)
    answers = ((check.find("person"), check.find("disqualifications")) for check in checks)
    return [
        replace(answer, name=f"disqualifications[{person.value}]")
        for person, answer in answers
        if person and answer and not answer.missing and answer.unverified
    ]


# What ``snap.expenses`` takes on its word in the Elderly Simplified Application Project.
UTILITY_BILLS = frozenset({"expense", "heating_or_cooling_billed"})
DEDUCTIONS = UTILITY_BILLS | {"energy_assistance_received"}


def _proof_could_not_help(facts: SnapEligibilityFacts, unsettled: set[OpenFact]) -> bool:
    """Whether a household that gets nothing with all of its bills allowed, or with none, gets
    nothing with some of them either. ``unsettled`` is all that has to be verified.

    That is certain of one bill, and of medical and child support bills, because each takes more
    off the income. What brings the utility allowance also takes the place of other bills, which
    can be more than the allowance. And if anything but bills is unsettled, such as what the
    household owns, settling it could help together with the bills."""
    heat = {bill.fact_id for bill in facts.expenses if bill.type is ExpenseType.HEATING_COOLING}
    allowance = any(f.fact != "expense" or f.fact_id in heat for f in unsettled)
    only_bills = all(f.fact in DEDUCTIONS for f in unsettled)
    return only_bills and (len(unsettled) == 1 or not allowance)


def _conclusions(assessment: Criterion) -> dict[str, Any]:
    """What an assessment concluded, by name."""
    return {
        used.name: used.value
        for used in assessment.inputs
        if used.source == DERIVED and not used.derived_from
    }


@dataclass
class _Decision:
    """What a household gets, apart from any disqualification that is not verified."""

    result: Criterion
    concluded: dict[str, Any]
    to_verify: list[OpenFact]
    reported: Criterion  # the assessment of everything on record
    beside: list[Criterion] = field(default_factory=list)  # what else the explanation shows
    # Not verified and not counted, because it makes no difference.
    without_effect: list[OpenFact] = field(default_factory=list)


def _decide(ctx: RuleContext, facts: SnapEligibilityFacts) -> _Decision:
    """Assess a household on everything it reported and, if that leaves something to verify, on
    what is verified. Then see whether it can be decided yet, and on which of the two."""

    def assess(**how: bool) -> Criterion:
        return ctx.apply(snap_assessment, SnapAssessmentFacts(on_record=facts, **how))

    reported = assess()
    found = _Decision(reported, _conclusions(reported), facts_to_verify(reported), reported)
    if reported.outcome not in (Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION):
        return found
    without = assess(verified_only=True)
    # A disqualification is left out of both, so it makes no difference between them.
    left_out = [f for f in facts_left_out(without) if f.fact != "disqualifications"]
    if not left_out:
        return found

    less = _conclusions(without)
    unsettled = {*left_out, *found.to_verify}
    if any(f.contradicted for f in unsettled):
        same = False  # the household can settle that first (273.2(f)(4)(iv))
    elif reported.outcome is Outcome.PENDING_VERIFICATION and without.outcome is Outcome.FAIL:
        # Would it be eligible if the bills were allowed (273.2(f)(3)(ii), last sentence)?
        nothing = not found.concluded.get("monthly_allotment")
        same = nothing and _proof_could_not_help(facts, unsettled)
    else:
        same = without.outcome is Outcome.PASS and _same_benefit(found.concluded, less)
    if same:
        label = "What was reported, which makes no difference"
        return _Decision(without, less, [], reported, [ctx.alongside(label, reported)], left_out)

    # It makes a difference, so an answer that could do without the proof comes first.
    without = assess(verified_only=True, ask_first=True)
    less, more = _conclusions(without), found.concluded.get("monthly_allotment")
    if facts.leave_out_unverified and without.outcome is not Outcome.FAIL:
        # Its word is not enough for its bills when a disability is left out.
        bills = [f for f in facts_left_out(without) if f.fact in UTILITY_BILLS]
        to_verify = found.to_verify + [f for f in bills if f not in found.to_verify]
        concluded = less | ({"monthly_allotment_if_verified": more} if more else {})
        label = "What was reported, if it is verified"
        return _Decision(without, concluded, to_verify, reported, [ctx.alongside(label, reported)])
    if without.outcome is Outcome.PASS:
        found.concluded["monthly_allotment_without_unverified"] = less["monthly_allotment"]
    found.beside.append(ctx.alongside(WITHOUT, without))
    return found


def _makes_no_difference(
    ctx: RuleContext,
    facts: SnapEligibilityFacts,
    found: _Decision,
    to_verify: list[InputUse],
) -> bool:
    """Whether the household is decided the same way once its one open disqualification is
    verified: it is over a limit either way, say, or that person cannot take part for another
    reason and has no income.

    Being verified can even help. All the bills of someone who is disqualified count
    (273.11(c)(1)). And someone out over a work requirement need not receive assistance for the
    household to count as receiving it (273.2(j)(2)(ix)).

    With more than one to verify, one that another source contradicts, or something else that is
    still open, nobody can say yet."""
    kinds = [kind for answer in to_verify for kind in answer.value]
    contradicted = any(a.verification is VerificationStatus.DISCREPANT for a in to_verify)
    if len(kinds) != 1 or contradicted or found.result.outcome not in (Outcome.PASS, Outcome.FAIL):
        return False
    people = [p.model_copy(update={"disqualification_record": None}) for p in facts.people]
    verified = _decide(ctx, facts.model_copy(update={"people": people}))
    if verified.result.outcome is not found.result.outcome:
        return False
    denied = found.result.outcome is Outcome.FAIL
    return denied or _same_benefit(found.concluded, verified.concluded)


# Every age that makes a difference to a rule. Over 65 only that of someone who was 65 in 1996
# does (8 U.S.C. 1612(a)(2)(I)).
AGES = (*range(67), 100)


def _ways_to_turn_out(
    ctx: RuleContext, facts: SnapEligibilityFacts, doubt: str
) -> Iterator[SnapEligibilityFacts]:
    """The application once one of the facts of ``_Case.doubts`` is settled: first as it was
    reported, then in every other way it could turn out."""
    fact, _, id = doubt.rstrip("]").partition("[")
    settled = {"verification": VerificationStatus.VERIFIED}
    # Ages are those on the application date, or on the first day of a later month.
    on = max(ctx.date(RelevantDate.APPLICATION_DATE), ctx.date(RelevantDate.BENEFIT_MONTH))
    who = next(p for p in facts.people if p.id == id)

    def about(**said: object) -> SnapEligibilityFacts:
        people = [p.model_copy(update=said) if p is who else p for p in facts.people]
        return facts.model_copy(update={"people": people})

    def elsewhere(groups: list[list[Ref]]) -> list[list[Ref]]:
        return [[p for p in group if p != id] for group in groups]

    def joins(groups: list[list[Ref]], group: int) -> list[list[Ref]]:
        return [[*g, id] if n == group else g for n, g in enumerate(elsewhere(groups))]

    if fact == "birth_date":
        yield about(birth_record=None)
        # The rules read ages on the first and last day of the month as well.
        month = on.replace(day=1)
        days = {month, on, add_months(month, 1) - timedelta(days=1)}
        for age, day in product(AGES, sorted(days)):
            born = add_months(day, -12 * age) + timedelta(days=day.day - 1)
            if born <= on:
                yield about(birth_record=None, birth_date=born)
    elif fact == "living_arrangement":
        yield about(place_record=None)
        for where in PLACES:
            yield about(place_record=None, stay=None, living_arrangement=where)
        living = who.living or ReportedLiving(arrangement=Arrangement.NONE)
        if living.place is None:
            there = living.model_copy(update={"place": "exempt_facility"})
            yield about(place_record=None, living=there)
    elif fact == "arrangement":
        living = who.living or ReportedLiving(arrangement=Arrangement.NONE)
        yield about(living=living.model_copy(update=settled))
        for arrangement, board, joined, place in product(
            Arrangement, (True, False), (True, False), (None, *FACILITIES)
        ):
            said = {"arrangement": arrangement, "pays_reasonable_board": board}
            said |= {"joins_household": joined, "place": place}
            yield about(living=living.model_copy(update=settled | said))
    elif fact == "lives_together":
        given = about(lives_with_record=None)
        yield given
        homes, meals = facts.living_together, facts.purchase_and_prepare_together
        theirs = next((n for n, g in enumerate(homes) if facts.applicant in g), None)
        if theirs is None or id in homes[theirs]:
            yield given.model_copy(update={"living_together": elsewhere(homes)})
        else:
            moved = {"living_together": joins(homes, theirs)}
            for group in range(-1, len(meals)):
                eats = {"purchase_and_prepare_together": joins(meals, group)}
                yield given.model_copy(update=moved | eats)
    elif fact == "eats_together":
        given = about(eats_with_record=None)
        yield given
        meals = facts.purchase_and_prepare_together
        for group in range(-1, len(meals)):
            yield given.model_copy(update={"purchase_and_prepare_together": joins(meals, group)})
    else:
        home = next(group for group in facts.living_together if facts.applicant in group)
        at_home = (r for r in facts.relationships if r.b == id and r.a in home)
        related = next(r for r in at_home if r.contradicted)
        others = [r for r in facts.relationships if r is not related]
        a, b = related.a, related.b
        kinds = product(RELATED_AS, ((a, b), (b, a)))
        ties = [ReportedRelationship(kind=kind, a=x, b=y) for kind, (x, y) in kinds]
        for tie in ([related.model_copy(update=settled)], [], *([t] for t in ties)):
            yield facts.model_copy(update={"relationships": [*others, *tie]})


# An amount no household reaches: above it, more income, costs or resources change nothing.
BEYOND_ANY_LIMIT = Decimal(10_000_000)
# The most combinations of incomes, bills, resources and answers in doubt that are tried, alone
# and beside a fact about the people in the home. With more, the household waits for them.
MOST_WAYS, MOST_WAYS_BESIDE_PEOPLE = 64, 3

type _Change = Callable[[SnapEligibilityFacts], SnapEligibilityFacts]


def _in_doubt(name: str, value: object, record: Recorded) -> InputUse:
    """A fact another source contradicts, as the explanation shows it. Not recorded as an input
    of the rule, because only some of them make no difference."""
    return InputUse(name, value, str(record.source), record.verification, True, record.fact_id)


def _amounts_in_doubt(
    ctx: RuleContext, facts: SnapEligibilityFacts
) -> list[tuple[InputUse, list[_Change]]]:
    """The incomes, bills, resources and answers about energy costs that another source
    contradicts, each with the ways it could turn out: first as reported, then with nothing and
    with more than any limit. What a household gets only goes one way as an amount grows, so if
    those agree, no amount in between can differ (#153). An income can also turn out to be of
    another kind, so every kind is tried."""
    settled = {"verification": VerificationStatus.VERIFIED}
    found: list[tuple[InputUse, list[_Change]]] = []

    def change(kind: str, n: int, **said: object) -> _Change:
        def apply(f: SnapEligibilityFacts) -> SnapEligibilityFacts:
            items = list(getattr(f, kind))
            items[n] = items[n].model_copy(update=settled | said)
            return f.model_copy(update={kind: items})

        return apply

    for n, income in enumerate(facts.income):
        if income.contradicted:
            kinds: list[tuple[IncomeType, Ref | None]] = [
                (t, None) for t in IncomeType if t is not IncomeType.FOSTER_CARE
            ]
            if income.for_person is not None:
                kinds.append((IncomeType.FOSTER_CARE, income.for_person))
            ways = [change("income", n)] + [
                change("income", n, type=t, for_person=whom, amount=amount)
                for t, whom in kinds
                for amount in (ZERO, BEYOND_ANY_LIMIT)
            ]
            found.append((_in_doubt(f"income[{n}]", income.amount, income), ways))
    for n, bill in enumerate(facts.expenses):
        if bill.contradicted:
            ways = [change("expenses", n, amount=a) for a in (bill.amount, ZERO, BEYOND_ANY_LIMIT)]
            found.append((_in_doubt(f"expense[{n}]", bill.amount, bill), ways))
    for n, owned in enumerate(facts.resources):
        if owned.contradicted or any(o.contradicted for o in owned.owners):
            owners = [o.model_copy(update=settled) for o in owned.owners]
            ways = [
                change("resources", n, owners=owners, value=v)
                for v in (owned.value, ZERO, BEYOND_ANY_LIMIT)
            ]
            found.append((_in_doubt(f"resource[{n}]", owned.value, owned), ways))
    for name, (holder, answer) in {
        "energy_assistance_received": ("energy_assistance", "received"),
        "heating_or_cooling_billed": ("heating_or_cooling", "billed"),
    }.items():
        record = getattr(facts, holder)
        if record is not None and record.contradicted:
            said = getattr(record, answer)

            def answered(
                value: bool, h: str = holder, r: Recorded = record, a: str = answer
            ) -> _Change:
                new = r.model_copy(update=settled | {a: value})
                return lambda f: f.model_copy(update={h: new})

            found.append((_in_doubt(name, said, record), [answered(said), answered(not said)]))
    return found + _people_in_doubt(ctx, facts)


# A permanent resident's conditions only decide whether they can take part, so a citizen and
# someone who can't take part stand for every way they could turn out.
CAN_TAKE_PART = ReportedStatus(status=ImmigrationStatus.US_CITIZEN)
CANNOT_TAKE_PART = ReportedStatus(status=ImmigrationStatus.UNDOCUMENTED)
# Every load at each level, with no student exemption or with one, and not enrolled.
ENROLLMENTS: list[dict[str, Any]] = [
    {"enrollment": "not_enrolled"},
    *(
        {"level": level, "enrollment": load} | exempt
        for level in ("secondary", "post_secondary")
        for load in ("less_than_half_time", "half_time", "full_time")
        for exempt in ({}, {"work_study": True})
    ),
]
NO_EXEMPTION = {
    name: False
    for name in (
        "unfit",
        "complying_with_ri_works",
        "cares_for_incapacitated",
        "unemployment_claim",
        "other_exemption",
        "workfare",
        "indian",
        "waived_area",
        "worked_80_hours_in_30_days",
        "lost_regaining_work",
    )
}
CIRCUMSTANCES = ("tanf_funded_service", "farmworker", "destitute", "average_expenses")


def _people_in_doubt(
    ctx: RuleContext, facts: SnapEligibilityFacts
) -> list[tuple[InputUse, list[_Change]]]:
    """What another source contradicts about someone's status, number, disqualification, school,
    work, pregnancy, RI Works or disability, and the answers about the household, each with the
    ways it could turn out: first as reported, then each that can lead somewhere else (#204). A
    status or the answers about school or work stand for what they decide, such as whether
    someone can take part or is exempt as a student.

    Not the hours of a job: they are added to other hours and their pay is set against a floor,
    so where they make a difference depends on the rest. The household waits for those."""
    settled = {"verification": VerificationStatus.VERIFIED}
    found: list[tuple[InputUse, list[_Change]]] = []
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    used_up = [add_months(month, -n) for n in (1, 2, 3)]  # the three months of the time limit

    def about(id: Ref, **said: object) -> _Change:
        def apply(f: SnapEligibilityFacts) -> SnapEligibilityFacts:
            people = [p.model_copy(update=said) if p.id == id else p for p in f.people]
            return f.model_copy(update={"people": people})

        return apply

    def doubt(name: str, value: object, record: Recorded, ways: list[_Change]) -> None:
        found.append((_in_doubt(name, value, record), ways))

    for p in facts.people:
        id = p.id
        if (p.status and p.status.contradicted) or (p.conditions and p.conditions.contradicted):
            reported = {
                "status": p.status and p.status.model_copy(update=settled),
                "conditions": p.conditions and p.conditions.model_copy(update=settled),
            }
            ways = [about(id, **reported)] + [
                about(id, status=s.model_copy(update=settled), conditions=None)
                for s in (CAN_TAKE_PART, CANNOT_TAKE_PART)
            ]
            behind: Recorded | None = (
                p.status if p.status and p.status.contradicted else p.conditions
            )
            assert behind is not None  # noqa: S101
            doubt(f"immigration_status[{id}]", p.status and p.status.status, behind, ways)
        if p.ssn_record and p.ssn_record.contradicted:
            record = p.ssn_record.model_copy(update=settled)
            ways = [about(id, ssn_record=record)]
            ways += [about(id, ssn=answer, ssn_record=record) for answer in SsnAnswer]
            doubt(f"ssn[{id}]", p.ssn, p.ssn_record, ways)
        if p.disqualification_record and p.disqualification_record.contradicted:
            record = p.disqualification_record.model_copy(update=settled)
            kinds: list[list[Disqualification]] = [[], *([kind] for kind in Disqualification)]
            # Shown without it: a match that is not verified is never named (273.2(f)(11)).
            ways = [about(id, disqualifications=k, disqualification_record=record) for k in kinds]
            doubt(f"disqualifications[{id}]", p.disqualifications, p.disqualification_record, ways)
        if p.enrollment and p.enrollment.contradicted:
            ways = [about(id, enrollment=p.enrollment.model_copy(update=settled))]
            ways += [
                about(id, enrollment=ReportedEnrollment.model_validate(e | settled))
                for e in ENROLLMENTS
            ]
            doubt(f"enrolled_half_time[{id}]", p.enrollment.enrollment, p.enrollment, ways)
        if p.work and p.work.contradicted:
            given: dict[str, Any] = NO_EXEMPTION | settled
            given |= {"weekly_hours": ZERO, "unpaid_hours": ZERO, "program_hours": ZERO}
            ways = [about(id, work=p.work.model_copy(update=settled))] + [
                about(id, work=ReportedWork.model_validate(given | said))
                for said in (
                    {"unfit": True, "countable_months": []},  # exempt from everything
                    {"cares_for_incapacitated": True, "countable_months": []},  # not as a student
                    {"countable_months": used_up},  # out over the time limit
                )
            ]
            doubt(f"weekly_work_hours[{id}]", p.work.weekly_hours, p.work, ways)
        if p.pregnancy_record and p.pregnancy_record.contradicted:
            record = p.pregnancy_record.model_copy(update=settled)
            ways = [about(id, pregnancy_record=record)]
            ways += [about(id, pregnant=said, pregnancy_record=record) for said in (True, False)]
            doubt(f"pregnant[{id}]", p.pregnant, p.pregnancy_record, ways)
        if p.ri_works and p.ri_works.contradicted:
            ways = [
                about(id, ri_works=p.ri_works.model_copy(update=settled | {"covered": said}))
                for said in (p.ri_works.covered, not p.ri_works.covered)
            ]
            doubt(f"receives_tanf[{id}]", p.ri_works.covered, p.ri_works, ways)
        for n, benefit in enumerate(p.benefits):
            if benefit.contradicted:

                def with_benefit(
                    kind: DisabilityBenefit, p: ReportedPerson = p, n: int = n
                ) -> _Change:
                    benefits = list(p.benefits)
                    benefits[n] = benefits[n].model_copy(update=settled | {"benefit": kind})
                    return about(p.id, benefits=benefits)

                ways = [with_benefit(benefit.benefit)] + [
                    with_benefit(k) for k in DisabilityBenefit
                ]
                doubt(f"disability_benefit[{id}:{n}]", benefit.benefit, benefit, ways)
        for n, finding in enumerate(p.findings):
            if finding.contradicted:

                def found_by(
                    source: DisabilitySource | None, p: ReportedPerson = p, n: int = n
                ) -> _Change:
                    findings = list(p.findings)
                    if source is None:
                        del findings[n]
                    else:
                        # A higher VA rating can only make someone disabled, not less so.
                        update = settled | {"determined_by": source, "va_rating_percent": 100}
                        findings[n] = findings[n].model_copy(update=update)
                    return about(p.id, findings=findings)

                findings_settled = list(p.findings)
                findings_settled[n] = finding.model_copy(update=settled)
                ways = [about(id, findings=findings_settled), found_by(None)]
                ways += [found_by(source) for source in DisabilitySource]
                doubt(f"disability_finding[{id}:{n}]", finding.determined_by, finding, ways)
    household = facts.circumstances
    if household.contradicted:
        told: list[dict[str, Any]] = [
            dict(zip(CIRCUMSTANCES, said, strict=True)) for said in product((True, False), repeat=4)
        ]

        def answered_all(said: dict[str, Any]) -> _Change:
            new = household.model_copy(update=settled | said)
            return lambda f: f.model_copy(update={"circumstances": new})

        ways = [answered_all(said) for said in [{}, *told]]
        doubt("tanf_funded_service", household.tanf_funded_service, household, ways)
    return found


def _whatever_turns_out(
    ctx: RuleContext, facts: SnapEligibilityFacts, found: _Decision
) -> _Decision | None:
    """The decision about a household, if it only waits because another source has different
    information, and it is the same however that turns out. The information can be about who
    lives in the home, how old they are or how they are related, about incomes, bills, resources
    and energy assistance (#153), or about anything else on a person or the household (#204), a
    few at once. Otherwise None."""
    steps = (c for c in found.reported.walk() if c.label == OTHER_INFORMATION)
    doubts = list(next((step.inputs for step in steps), ()))
    # A disqualification is not tried: it counts against nobody until it is verified, and can
    # only hold up the decision (_weigh). Tried, it would make every other doubt seem to matter.
    amounts = [
        (used, ways)
        for used, ways in _amounts_in_doubt(ctx, facts)
        if not used.name.startswith("disqualifications[")
    ]
    others = prod(len(ways) for _, ways in amounts)
    barred = any(
        p.disqualification_record and p.disqualification_record.contradicted for p in facts.people
    )
    if not (doubts or amounts):
        return None
    if not doubts and not barred and found.result.outcome in (Outcome.PASS, Outcome.FAIL):
        return None  # nothing waits for them
    if len(doubts) == 1:
        if others > MOST_WAYS_BESIDE_PEOPLE:
            return None
    else:  # with several, every way is counted
        ways_each = [sum(1 for _ in _ways_to_turn_out(ctx, facts, d.name)) for d in doubts]
        if prod(ways_each) * others > MOST_WAYS:
            return None

    def people(f: SnapEligibilityFacts, rest: list[InputUse]) -> Iterator[SnapEligibilityFacts]:
        if not rest:
            yield f
            return
        for way in _ways_to_turn_out(ctx, f, rest[0].name):
            yield from people(way, rest[1:])

    changes = list(product(*(ways for _, ways in amounts)))
    decision: _Decision | None = None
    for base, change in product(people(facts, doubts), changes):
        way = base
        for apply in change:
            way = apply(way)
        other = _decide(ctx, way)
        if other.result.outcome not in (Outcome.PASS, Outcome.FAIL):
            return None
        if decision is None:
            decision = other
        elif other.result.outcome is not decision.result.outcome or (
            other.result.outcome is Outcome.PASS
            and not _same_benefit(decision.concluded, other.concluded)
        ):
            return None
    assert decision is not None  # noqa: S101 (there is always the way it was reported)
    label = "Different information, which makes no difference"
    doubts += [used for used, _ in amounts]
    decision.beside.append(ctx.alongside(label, ctx.establish(OTHER_INFORMATION, *doubts)))
    return decision


@dataclass
class _Weighed:
    """A decision with whatever else holds it up."""

    decision: _Decision
    steps: list[Criterion]
    needed: list[OpenFact]
    waiting: list[OpenFact]
    outcome: Outcome


def _weigh(ctx: RuleContext, facts: SnapEligibilityFacts) -> _Weighed:
    """Decide about a household, whatever another source says if that makes no difference. The
    decision waits for a disqualification that is not verified if it could change it."""
    found = _decide(ctx, facts)
    found = _whatever_turns_out(ctx, facts, found) or found
    steps, beside, waiting = [found.result], found.beside, found.to_verify
    if open_ones := _disqualifications_to_verify(found.reported):
        on_record = ctx.establish("Disqualifications on record", *open_ones)
        to_verify = facts_to_verify(on_record)
        if _makes_no_difference(ctx, facts, found, open_ones):
            beside.append(ctx.alongside("Disqualifications, which make no difference", on_record))
        elif found.result.outcome is Outcome.FAIL:
            label = "As it stands, or once a disqualification is verified"
            steps, waiting = [ctx.any_of(label, found.result, on_record)], to_verify
        elif facts.leave_out_unverified:  # its time is up (273.2(o)(4), 273.11(n)(5))
            label = "Decided without a disqualification that is not verified"
            steps.append(ctx.until_verified(label, on_record))
            waiting = waiting + [f for f in to_verify if f not in waiting]
        else:
            steps.append(on_record)
            waiting = waiting + [f for f in to_verify if f not in waiting]
            if found.result.outcome is Outcome.PASS:
                amount = found.concluded["monthly_allotment"]
                found.concluded["monthly_allotment_without_unverified"] = amount
    outcome = ctx.all_of("SNAP eligibility", *steps).outcome
    return _Weighed(found, steps, facts_needed(found.result), waiting, outcome)


# The most people for whom every combination is tried, and the same while another source has
# different information, because every way that could turn out is tried for each of them. With
# more, the household is asked about all of them.
MOST_TRIED, MOST_TRIED_IN_DOUBT = 4, 1


def _with_choices(ctx: RuleContext, facts: SnapEligibilityFacts) -> _Weighed:
    """Decide about a household that can include a foster child or a boarder if it asks to
    (273.1(b)(3)(ii), (4); RICR 1.2.6(A)(1)(a), (b)).

    If nobody has asked what it wants, it is decided with and without them. When that makes no
    difference, there is nothing to ask. Otherwise the household chooses before anything is
    decided, and ``household_choices`` says what each choice would bring as far as is known."""
    people = [p.id for p in facts.people if _not_asked(p)]
    if not people:
        return _weigh(ctx, facts)
    found = _weigh(ctx, facts)
    shown = [found.decision.reported, *found.decision.beside]
    in_doubt = any(c.label == OTHER_INFORMATION for step in shown for c in step.walk())
    every = len(people) <= (MOST_TRIED_IN_DOUBT if in_doubt else MOST_TRIED)
    sizes = range(1, len(people) + 1) if every else [len(people)]
    others = chain.from_iterable(combinations(people, size) for size in sizes)
    ways = {frozenset[Ref](): found}
    ways |= {frozenset(w): _weigh(ctx, _including(facts, w)) for w in others}

    def matters(person: Ref) -> bool:
        pairs = ((ways[w], ways.get(w | {person})) for w in ways if person not in w)
        return any(with_them is None or not _same(way, with_them) for way, with_them in pairs)

    asked = [p for p in people if matters(p)]
    nothing_known = found.decision.concluded.get("household") is None
    if not asked and found.outcome is Outcome.UNKNOWN and nothing_known:
        return found  # other answers come first, and only then is it known what this one changes
    label = "Whether the household wants to include a foster child or a boarder"
    unsaid = [ctx.input(f"joins_household[{p}]", None, SOURCE) for p in asked or people]
    question = ctx.establish(label, *unsaid)
    if not asked:
        found.decision.beside.append(ctx.alongside(f"{label}, which makes no difference", question))
        return found
    if found.outcome is Outcome.FAIL:
        either = "As it stands, or if the household includes them"
        found.steps = [ctx.any_of(either, *found.steps, question)]
    else:
        found.steps = [*found.steps, question]
    found.needed = facts_needed(question) + found.needed
    found.decision.concluded = {
        "household_choices": [
            {
                "included": [p for p in people if p in way],
                "outcome": weighed.outcome.value,
                "monthly_allotment": None if amount is None else str(amount),
            }
            for way, weighed in ways.items()
            if way.issubset(asked)
            for amount in [weighed.decision.concluded.get("monthly_allotment")]
        ]
    }
    return found


def _not_asked(person: ReportedPerson) -> bool:
    """Whether a household could include them if it asked to, and nobody has asked it. One who
    pays less than a reasonable amount for board is a member anyway."""
    living = person.living
    if living is None or living.joins_household is not None or living.arrangement not in BOARDERS:
        return False
    return living.arrangement is Arrangement.FOSTER or living.pays_reasonable_board is True


def _including(facts: SnapEligibilityFacts, chosen: Collection[Ref]) -> SnapEligibilityFacts:
    """The application once the household has asked to include ``chosen``."""

    def asked_for(p: ReportedPerson) -> ReportedPerson:
        if p.living is None or p.id not in chosen:
            return p
        living = p.living.model_copy(update={"joins_household": True})
        return p.model_copy(update={"living": living})

    return facts.model_copy(update={"people": [asked_for(p) for p in facts.people]})


def _same(a: _Weighed, b: _Weighed) -> bool:
    """Whether a household has nothing to choose between two decisions. While both are open they
    can still turn out otherwise if different people are in the household."""
    if a.outcome is not b.outcome:
        return False
    one, other = a.decision.concluded, b.decision.concluded
    if a.outcome is Outcome.PASS:
        later = "monthly_allotment_if_verified"
        return _same_benefit(one, other) and one.get(later) == other.get(later)
    return a.outcome is Outcome.FAIL or one.get("household") == other.get("household")


def _before_proof(
    ctx: RuleContext, facts: SnapEligibilityFacts, found: _Weighed, screening: Criterion | None
) -> _Weighed | None:
    """Decide a household that is entitled to expedited service on what it reported. Benefits are
    not delayed only because something other than the applicant's identity is not verified
    (273.2(i)(4)(i); RICR 1.3.9(D)). None if that does not help it.

    What another source contradicts can wait as well: settling it is part of the verification in
    273.2(f). It is certified only for the months that may be paid before the proof."""
    open_still = found.outcome in (Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION)
    if not open_still or not _entitled(screening):
        return None
    sooner = _with_choices(ctx, _on_its_word(facts))
    concluded = sooner.decision.concluded
    if sooner.outcome not in (Outcome.PASS, Outcome.PENDING_VERIFICATION):
        return None  # an answer is missing, and not only proof
    if not Decimal(concluded.get("monthly_allotment") or 0):
        return None
    late = bool(concluded["issued_with_next_month"])
    if not (late or Decimal(concluded["initial_month_allotment"])):
        return None  # the one month is worth too little to be paid, so nothing would come sooner

    postponed = ctx.before_verified(
        "Everything else, which can be verified later", ctx.all_of("As reported", *sooner.steps)
    )
    label = "Expedited service before everything is verified"
    if facts.owes_postponed_proof:
        owed = ctx.input("owes_postponed_proof", facts.owes_postponed_proof, SOURCE)
        found.decision.beside.append(ctx.alongside(label, ctx.establish("Proof owed", owed)))
        return None
    shown = facts.identity or Recorded()
    identity = ctx.establish(
        "Identity of the applicant",
        read(
            ctx,
            f"identity[{facts.applicant}]",
            True if facts.identity else None,
            shown,
            proof=True,
        ),
    )
    if identity.outcome is not Outcome.PASS:
        # Once it is verified, the household does not have to wait for the rest.
        found.decision.beside.append(ctx.alongside(label, identity))
        found.needed = facts_needed(identity) + found.needed
        found.waiting = facts_to_verify(identity) + found.waiting
        return None

    months = ctx.parameter("snap.expedited.postponed_months")
    count = int(months.number("applied_late" if late else "applied_early"))
    applied = ctx.date(RelevantDate.APPLICATION_DATE)
    days = int(ctx.parameter("snap.expedited.postponed_proof_days").number())
    sooner.decision.concluded = {
        **{k: v for k, v in concluded.items() if k != "interim_report_month"},
        "certification_months": count,
        "certification_end": add_months(applied, count) - timedelta(days=1),
        "postponed_proof_due_by": applied + timedelta(days=days),
    }
    sooner.decision.concluded.pop("monthly_allotment_without_unverified", None)
    sooner.steps, sooner.outcome = [identity, postponed], Outcome.PASS
    # What has to be verified, or given, is what it was: this only lets it come later.
    sooner.needed, sooner.waiting = found.needed, found.waiting
    sooner.decision.without_effect = []  # whether proof matters is for the next decision to say
    return sooner


def _on_its_word(facts: SnapEligibilityFacts) -> SnapEligibilityFacts:
    """The application as it was reported, with any Social Security number still to come. Nothing
    has to be left out, because the proof only comes later."""
    said = _as_said(facts)
    people = [
        p.model_copy(update={"ssn": SsnAnswer.POSTPONED}) if p.ssn is None else p
        for p in said.people
    ]
    update = {"people": people, "leave_out_unverified": False, "number_postponed": True}
    return said.model_copy(update=update)


@rule(
    id="snap.eligibility",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.1(b)(3)(ii), (4), 273.2(f)(1)(ii), (2)(ii), (3)(ii), (4)(iv), "
        "(9)(iv), (11), (h), (i), (o)(4), 273.11(n)(5); 218-RICR-20-00-1 sections 1.2.6, "
        "1.3.8, 1.3.9, 1.4.2(D)(6), 1.5.7(C), 1.6.3(A)(1)(b), 1.6.7",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        PROOF_NOT_GIVEN: "The household did not give what it was asked for in writing in time",
        INTERVIEW_MISSED: "The household missed its interview and did not get in touch after",
    },
)
def snap_eligibility(ctx: RuleContext, facts: SnapEligibilityFacts) -> Criterion:
    """SNAP eligibility and benefits

    Decides a new application from the facts on record. When a fact the decision turns on is
    not on record, the result is unknown and lists what is needed. When one still has to be
    verified, the result is provisional until it is.

    Some of what has to be verified only adds to what the household gets: a bill, a disability,
    or a member whose immigration status, hours of work or the like are not shown yet. The
    household can be decided without it, once it has been told so or its 30 days are over, and
    then again when it is verified. So the result also says what the household would get
    without it. If it would get nothing, the application waits. Questions whose answers could
    make the proof unnecessary are asked first. What would make no difference does not hold up
    the decision: a household that is over a limit even with its bills allowed is denied at once.
    But what another source contradicts does, so that the household can settle it first.

    A disqualification that is not verified counts against nobody. The household is assessed as if
    it was not there, and only the decision waits for it, if it makes a difference. When it cannot
    be verified in time, the household is decided without it.

    If another source has different information, such as about someone's age, whether they share
    the meals, an income, a status or school, the household is decided with every way that could
    turn out, for a few such facts at once. An amount is tried as reported, as nothing and as more
    than any limit, and an income as every kind of income. It only waits if they differ, or over
    the hours of a job. A disqualification that another source disputes is not one of them: it
    can hold up the decision, but it doesn't make anything else matter that would not otherwise.

    A household can include a foster child or a boarder if it asks to. Nobody is denied, or gets
    less, without having been asked: if nobody has, the household is decided with and without them,
    and the result says what each choice would bring. It is only asked if that differs.

    Whether the household is entitled to expedited service is worked out from what it reported,
    even if another source has different information, and never holds up the decision. A household
    that applies again before its certification period ends is not screened at all: that is a
    recertification.

    A household that is entitled to it does not wait for proof, except of the identity of the
    person who applies. It is approved on what it reported, for the month of application, and for
    the next one too if it applied after the 15th. What was postponed stays on the list. Nothing
    more is paid until that is verified, and it cannot be postponed again in a later application
    before it is complete.

    A household is certified only once it has been interviewed, when it applies and when it
    applies again. Until then a decision that would approve it waits for the interview. Expedited
    service does not. A household of the Elderly Simplified Application Project is not
    interviewed when it applies again, unless it would be denied: that waits for an interview
    to be tried.

    A household that was approved can be decided again for a later month of its certification
    period, on the facts and ages of the first day of that month. Expedited service and the amount
    for the first month are only worked out for the month of application.

    An application that still waits can be denied only for what the household was asked for in
    writing, with an offer of help, and did not give by the day it was due and by day 60. A
    worker confirms that. Nothing else it lacks counts, and an application that can be decided
    otherwise is decided so.
    """
    found = _with_choices(ctx, facts)
    screening = _screening(found.decision.reported)
    beside = found.decision.beside
    if not _entitled(screening) and (said := _as_said(facts)) != facts:
        # Nor may different information from another source slow it down (273.2(i)(4)(i)(B)).
        as_said = _screening(ctx.apply(snap_assessment, SnapAssessmentFacts(on_record=said)))
        if as_said is not None and _entitled(as_said):
            screening = as_said
            beside.append(ctx.alongside("Expedited service, by what was reported", as_said))
    if sooner := _before_proof(ctx, facts, found, screening):
        # What it would get without the rest says nothing here: nothing is left out.
        others = [*sooner.decision.beside, *beside]
        found, beside = sooner, [step for step in others if step.label != WITHOUT]
    steps, waiting, concluded = found.steps, found.waiting, found.decision.concluded
    result = ctx.all_of("SNAP eligibility", *steps, *beside)
    interview = _interview(ctx, facts, result)
    if interview is not None and sooner is not None:
        # Expedited service doesn't wait for it, but the full period does (273.2(i)(3)(iii)).
        later = ctx.alongside("Interview, before the household is certified in full", interview)
        result = ctx.all_of("SNAP eligibility", *steps, *beside, later)
    elif interview is not None and interview.outcome is Outcome.PASS:
        result = ctx.all_of("SNAP eligibility", *steps, *beside, interview)
    elif interview is not None:
        result = ctx.resting_on("SNAP eligibility", [interview], *steps, *beside, interview)
        result = _unless_interview_missed(ctx, facts, result)

    for name, value in concluded.items():
        ctx.derive(name, lambda value=value: value)
    needed = found.needed
    if screening is not None and result.outcome is not Outcome.FAIL:
        needed += [f for f in facts_needed(screening) if f not in needed]
        for name in ("expedited", "benefits_due_by"):
            screened = screening.find(name)
            if screened is not None and not screened.missing:
                ctx.derive(name, lambda value=screened.value: value)
    if interview is not None:
        needed = [*needed, *(f for f in facts_needed(interview) if f not in needed)]
    ctx.derive("facts_needed", lambda: [f.to_dict() for f in needed])
    ctx.derive("facts_to_verify", lambda: [f.to_dict() for f in waiting])
    without_effect = [f for f in found.decision.without_effect if f not in waiting]
    # Whom the household still has to choose to include could change that.
    if without_effect and "household_choices" not in concluded:
        ctx.derive("facts_without_effect", lambda: [f.to_dict() for f in without_effect])
    return _unless_not_given(ctx, facts, result, [*needed, *waiting])


def _interview(
    ctx: RuleContext, facts: SnapEligibilityFacts, result: Criterion
) -> Criterion | None:
    """The household's interview, when the decision needs one: before it is certified, at
    application and when it applies again (7 CFR 273.2(e)(1), 273.14(b)(3); 218-RICR-20-00-1
    sections 1.3.4(A), 1.7(D)(1)). None when it doesn't.

    Not for a later month of a period it was certified for, nor for a denial: what is on record
    decides that. Expedited service doesn't wait for it, when the household cannot be reached
    (273.2(i)(3)(iii); RICR 1.3.9(C)), but it stays owed. A household of the Elderly
    Simplified Application Project is not interviewed when it applies again, unless it would be
    denied: then an interview is tried first (RICR 1.24.4(A)(3)(a))."""
    asked = facts.interview
    if asked is None:
        return None
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    applied = ctx.date(RelevantDate.APPLICATION_DATE)
    renews = facts.recertifies
    first = renews + timedelta(days=1) if renews is not None else applied.replace(day=1)
    if month > first:
        return None
    waived = asked.esap_renewed and renews is not None
    if result.outcome is Outcome.FAIL:
        if not waived or asked.held_on is not None or asked.missed_on is not None:
            return None
    elif waived:
        return None
    held = read(ctx, f"interview[{facts.applicant}]", asked.held_on, asked.held)
    return ctx.establish("Interview", held)


def _unless_interview_missed(
    ctx: RuleContext, facts: SnapEligibilityFacts, result: Criterion
) -> Criterion:
    """A denial for the interview the household missed, while it still waits for one: the
    household was told that it missed it and that rescheduling is its to do, and did not get in
    touch after (7 CFR 273.2(e)(3), (g)(3); 218-RICR-20-00-1 sections 1.3.4(A)(1), 1.3.7(B))."""
    if facts.interview_missed is None:
        return result
    said = ctx.input(
        "interview_missed",
        facts.interview_missed.model_dump(mode="json"),
        EvidenceSource.CASEWORKER,
    )
    came = ctx.derive("household_came_or_got_in_touch", lambda _: False, said)
    return ctx.all_of(
        "SNAP eligibility, and the interview the household missed",
        result,
        ctx.is_true(
            came,
            label="The household came to its interview, or got in touch after missing it",
            reason_fail=INTERVIEW_MISSED,
        ),
    )


def _unless_not_given(
    ctx: RuleContext, facts: SnapEligibilityFacts, result: Criterion, open_facts: list[OpenFact]
) -> Criterion:
    """A denial for what the household did not give, if that is what it still waits for. Only
    what it was asked for counts, and only while the application can't be decided otherwise
    (218-RICR-20-00-1 section 1.3.8(A)(1)(b), (B)(1)(c), (C)(2))."""
    if not facts.not_given or result.outcome in (Outcome.PASS, Outcome.FAIL):
        return result
    still_open = {(f.fact, f.person) for f in open_facts}
    owed = [n for n in facts.not_given if (n.fact, n.person) in still_open]
    if not owed:
        return result
    listed = ctx.input(
        "not_given", [n.model_dump(mode="json") for n in owed], EvidenceSource.CASEWORKER
    )
    given = ctx.derive("asked_for_was_given", lambda _: False, listed)
    return ctx.all_of(
        "SNAP eligibility, and what the household did not give",
        result,
        ctx.is_true(
            given,
            label="What the household was asked for in writing was given in time",
            reason_fail=PROOF_NOT_GIVEN,
        ),
    )


def _screening(assessment: Criterion) -> Criterion | None:
    """The step that screens for expedited service, if it got that far."""
    steps = (c for c in assessment.walk() if c.rule and c.rule.id == snap_expedited_service.id)
    return next(steps, None)


def _entitled(screening: Criterion | None) -> bool:
    """Whether the household is entitled to expedited service, as far as is known."""
    found = screening.find("expedited") if screening else None
    return bool(found and found.value)


def _as_said(facts: SnapEligibilityFacts) -> SnapEligibilityFacts:
    """The application as it was reported, whatever another source says. Wages that only wage
    data found were not reported, and count against nobody yet (273.2(f)(9)(iv))."""

    def plain(value: Any) -> Any:
        if isinstance(value, dict):
            return {name: plain(part) for name, part in value.items()}
        if isinstance(value, list):
            return [plain(part) for part in value]
        return VerificationStatus.UNVERIFIED if value is VerificationStatus.DISCREPANT else value

    said = plain(facts.model_dump())
    said["income"] = [item for item in said["income"] if not item.get("lead")]
    return SnapEligibilityFacts.model_validate(said)


def _same_benefit(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two assessments come to the same benefit, for the same people and months. Why
    anyone else cannot take part, and how their income counts, can differ."""

    def members(concluded: dict[str, Any]) -> list[Ref]:
        return [p for p, role in concluded.get("member_roles", {}).items() if role == "member"]

    names = (*BENEFIT, *PERIOD, "members_until")
    return members(a) == members(b) and all(a.get(name) == b.get(name) for name in names)
