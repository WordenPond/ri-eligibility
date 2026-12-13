"""SNAP eligibility and benefits from the facts on record (#113).

``snap.member`` decides whether one person can take part. ``snap.eligibility`` is the rule a
determination runs: it works out the household, each member's part in it, income, expenses and
resources, and then the allotment and certification period.

Its input holds facts as evidence recorded them. ``None`` means nobody has answered, and is
never read as a "no". Everything those facts mean for SNAP is worked out here, so that it is in
the trace and a replay repeats it.

Not decided here: State residency, the applicant's identity and the interview. See
docs/architecture/snap-determination.md.
"""

from collections.abc import Collection, Iterable
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.financial import IncomeType
from app.models.household import LivingArrangement
from app.models.status import ImmigrationStatus
from app.params import Citation
from app.rules import (
    Criterion,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    facts_needed,
    facts_to_verify,
    rule,
)
from app.rules.programs.magi.household import Ref
from app.rules.programs.snap.benefit import SnapBenefitFacts, snap_allotment
from app.rules.programs.snap.certification import (
    SnapCertificationFacts,
    add_months,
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
    Arrangement,
    Ineligibility,
    Institution,
    SnapHouseholdFacts,
    SnapPerson,
    SnapRelationship,
    snap_household,
)
from app.rules.programs.snap.person import (
    SnapGroup,
    SnapImmigrationFacts,
    SnapStatus,
    SnapStudentFacts,
    snap_immigration_status,
    snap_student,
)
from app.rules.programs.snap.reported import (
    IN_FORCE,
    INCOME_KINDS,
    RICR_URL,
    SOURCE,
    EnergyAssistance,
    Recorded,
    ReportedBenefit,
    ReportedDisability,
    ReportedExpense,
    ReportedIncome,
    ReportedResource,
    SnapDisabilityFacts,
    SnapExpensesFacts,
    SnapIncomeFacts,
    SnapResourceFacts,
    read,
    snap_countable_resources,
    snap_disability,
    snap_expenses,
    snap_monthly_income,
)
from app.rules.programs.snap.work import SnapWorkFacts, snap_abawd_time_limit

NO_SSN = "SNAP-SSN-REFUSED"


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
    GOOD_CAUSE = "good_cause"
    REFUSED = "refused"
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

    @model_validator(mode="after")
    def _one_person(self) -> Self:
        if len({self.immigration.person, self.student.person, self.work.person}) != 1:
            raise ValueError("the facts must be about one person")
        return self


@rule(
    id="snap.member",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.1(b)(7), 273.6, 273.11(c), (d), 273.16(i)(4)(i); 218-RICR-20-00-1 "
        "sections 1.2.4(B), 1.2.5, 1.4.12",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={
        **{code: text for code, text in DISQUALIFIED.values()},
        NO_SSN: "Would not give a Social Security number or apply for one",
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
    """
    person = facts.immigration.person
    ctx.input("person", person, SOURCE)
    found = facts.disqualifications
    checked = ctx.input(
        "disqualifications", None if found is None else sorted(d.value for d in found), SOURCE
    )
    barred = {
        kind: ctx.is_true(
            ctx.derive(f"not_{kind.value}", lambda d, k=kind.value: k not in d, checked),
            label=f"Not: {text[0].lower()}{text[1:]}",
            reason_fail=code,
        )
        for kind, (code, text) in DISQUALIFIED.items()
    }
    number = ctx.input("ssn", facts.ssn.value if facts.ssn else None, SOURCE)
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
    why = next((kind for kind, step in steps if step.outcome is Outcome.FAIL), None)
    ctx.derive("ineligibility", lambda: why.value if why else None)
    return ctx.all_of("Can take part in SNAP", *(step for _, step in steps))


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

    def in_school(self, level: str | None = None) -> bool:
        """Enrolled at least half time (at ``level``)."""
        half_time = self.enrollment in ("half_time", "full_time")
        return half_time and level in (None, self.level)


class ReportedLiving(Recorded):
    """How someone lives with the others in the home, and in what kind of place."""

    arrangement: Arrangement
    pays_reasonable_board: bool | None = None
    joins_household: bool = False  # the household asks to include them
    place: Literal["home", "institution", "exempt_facility"] | None = None


class ReportedWork(Recorded):
    """Answers the work rules need beyond the income on record."""

    unfit: bool | None = None
    complying_with_ri_works: bool | None = None
    cares_for_incapacitated: bool | None = None
    unemployment_claim: bool | None = None  # receiving it, or applied and complying
    other_exemption: bool | None = None  # for example a treatment program; never say which
    weekly_hours: Decimal | None = Field(default=None, ge=0)
    program_hours: Decimal | None = Field(default=None, ge=0)
    workfare: bool | None = None
    indian: bool | None = None
    waived_area: bool | None = None
    countable_months: list[date] | None = None
    worked_80_hours_in_30_days: bool | None = None
    lost_regaining_work: bool | None = None
    extension_months: list[date] = Field(default_factory=list)


class ReportedPerson(BaseModel):
    """One person on the application and what is on record about them."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Ref
    birth_date: date | None
    status: ReportedStatus | None
    conditions: ReportedConditions | None = None  # for a permanent resident
    living_arrangement: LivingArrangement | None = None  # of their home address
    living: ReportedLiving | None = None
    ssn: SsnAnswer | None = None
    disqualifications: list[Disqualification] | None = None
    enrollment: ReportedEnrollment | None = None
    work: ReportedWork | None = None
    pregnant: bool | None = None
    findings: list[ReportedDisability] = Field(default_factory=list)
    benefits: list[ReportedBenefit] = Field(default_factory=list)


class Circumstances(Recorded):
    """Answers about the household as a whole."""

    tanf_funded_service: bool | None = None  # authorized one (RICR 1.5.1(A)(7))
    farmworker: bool | None = None  # a member is a migrant or seasonal farmworker
    destitute: bool | None = None  # as a farmworker household (273.10(e)(3))
    average_expenses: bool | None = None  # wants bills averaged (273.10(d)(3))


class SnapEligibilityFacts(BaseModel):
    """Everything on record that SNAP eligibility turns on, for one application."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: Ref
    people: list[ReportedPerson] = Field(min_length=1)
    relationships: list[SnapRelationship]
    living_together: list[list[Ref]]
    purchase_and_prepare_together: list[list[Ref]]
    income: list[ReportedIncome]
    expenses: list[ReportedExpense]
    resources: list[ReportedResource]
    circumstances: Circumstances = Circumstances()
    energy_assistance: EnergyAssistance | None = None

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
    # AMERICAN_INDIAN_BORN_ABROAD is left out: whether P.L. 119-21 still lets this group take
    # part is an open question (#105), so the status stays unknown.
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
FACILITIES = {
    "home": Institution.NONE,
    "institution": Institution.INSTITUTION,
    "exempt_facility": Institution.EXEMPT_FACILITY,
}
JOBS = frozenset({IncomeType.WAGES, IncomeType.SELF_EMPLOYMENT})
EARNINGS = JOBS | {IncomeType.TIPS}
ASSISTANCE = frozenset({IncomeType.SSI, IncomeType.TANF})
Categorical = Literal["none", "all_assistance", "tanf_service"]


def snap_age(born: date, applied: date, elderly_from: int) -> int:
    """Age on the application date. Someone who turns 60 before the end of that month already
    counts as 60 (RICR 1.4.11(A)(1))."""

    def age_on(day: date) -> int:
        return day.year - born.year - ((day.month, day.day) < (born.month, born.day))

    month_end = add_months(applied.replace(day=1), 1) - timedelta(days=1)
    return elderly_from if age_on(month_end) == elderly_from else age_on(applied)


# Figures from the steps that are repeated at the top of the determination.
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

    def __init__(self, ctx: RuleContext, facts: SnapEligibilityFacts) -> None:
        self.ctx = ctx
        self.facts = facts
        self.people = {p.id: p for p in facts.people}
        self.applied = ctx.date(RelevantDate.APPLICATION_DATE)
        elderly_from = ctx.parameter("snap.household.ages").number("elderly_from")
        self.elderly_from = int(elderly_from)
        self.age_on_record = {
            p.id: ctx.derive(
                f"age[{p.id}]",
                lambda born: snap_age(born, self.applied, self.elderly_from),
                ctx.input(f"birth_date[{p.id}]", p.birth_date, SOURCE),
            )
            for p in facts.people
        }
        # Only those known. Every member's is, by the time anything is decided from it.
        self.ages: dict[Ref, int] = {
            p: a.value for p, a in self.age_on_record.items() if not a.missing
        }
        self.members: list[Ref] = []  # who buys and prepares food together, as listed
        self.disabled: dict[Ref, bool | None] = {}
        self.monthly: dict[int, Decimal | None] = {}  # income by its place in the list
        self.ineligible: dict[Ref, str] = {}  # who cannot take part, and why
        self.reasons: dict[Ref, list[str]] = {}

    # -- steps ----------------------------------------------------------------------------

    def known_ages(self, people: Iterable[Ref]) -> Criterion:
        ages = [self.age_on_record[p] for p in people]
        return self.ctx.establish("Ages on the application date", *ages)

    def incomes(self) -> dict[int, Criterion]:
        """The monthly amount of each income of someone in the household."""
        steps = {}
        for n, item in enumerate(self.facts.income):
            if item.person in self.members:
                steps[n] = self.ctx.apply(snap_monthly_income, self._income(item))
                found = steps[n].find("monthly_income")
                self.monthly[n] = found.value if found else None
        return steps

    def disabilities(self) -> list[Criterion]:
        """Whether each member anyone has reported as disabled is, where that could matter."""
        steps = []
        for p in self.members:
            person = self.people[p]
            ssi = next(iter(self._received(p, {IncomeType.SSI})), None)
            # From 60 on only a permanent resident's status can turn on it.
            settled = self.ages[p] >= self.elderly_from
            resident = person.status is not None and (
                person.status.status is ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
            )
            self.disabled[p] = False
            if (settled and not resident) or not (ssi or person.findings or person.benefits):
                continue
            step = self.ctx.apply(
                snap_disability,
                SnapDisabilityFacts(
                    person=p, ssi=ssi, findings=person.findings, benefits=person.benefits
                ),
            )
            steps.append(step)
            answer = step.find("disabled")
            self.disabled[p] = answer.value if answer else None
        return steps

    def taking_part(self) -> list[Criterion]:
        """Whether each member can take part. One person who cannot does not stop the others:
        what matters for them is that it is settled."""
        steps = []
        for p in self.members:
            check = self.ctx.apply(snap_member, self._member(p))
            why = check.find("ineligibility")
            if check.outcome is Outcome.FAIL and why is not None:
                self.ineligible[p], self.reasons[p] = why.value, check.reason_codes()
                settled = self.ctx.derive(f"does_not_take_part[{p}]", lambda why: why, why)
                check = self.ctx.any_of(
                    "Does not take part, which does not stop the others",
                    check,
                    self.ctx.establish("Budgeted as someone who does not take part", settled),
                )
            steps.append(check)
        return steps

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

    def _person(self, p: ReportedPerson, decided: bool) -> SnapPerson:
        living = p.living
        place = PLACES.get(p.living_arrangement) if p.living_arrangement else None
        if living is not None and living.place is not None:
            place = FACILITIES[living.place]
        elif p.living_arrangement is None and p.id != self.facts.applicant:
            place = Institution.NONE  # nothing says they live anywhere but with the applicant
        why = self.ineligible.get(p.id)
        return SnapPerson(
            id=p.id,
            age=self.ages.get(p.id),
            arrangement=living.arrangement if living else None,
            pays_reasonable_board=living.pays_reasonable_board if living else None,
            included_at_household_request=living.joins_household if living else False,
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
            age=self.ages[item.person],
            under_parental_control=bool(self._guardians(item.person)),
            in_school_half_time=None if school is None else school.in_school("secondary"),
        )

    def _received(self, person: Ref, types: Collection[IncomeType]) -> list[ReportedIncome]:
        return [
            i for i in self.facts.income if i.person == person and i.type in types and i.amount > 0
        ]

    def receives(self, person: Ref, *types: IncomeType) -> bool:
        return bool(self._received(person, types))

    def has_income(self, person: Ref) -> bool:
        """Any that counts, or whose amount is not known yet."""
        return any(
            self.monthly[n] != 0 for n, i in enumerate(self.facts.income) if i.person == person
        )

    def _weekly_hours(self, person: Ref) -> Decimal | None:
        """Paid hours a week: as recorded for the work rules, or else what the jobs add up to."""
        work = self.people[person].work
        if work is not None and work.weekly_hours is not None:
            return work.weekly_hours
        return _total([i.hours_per_week for i in self._received(person, JOBS)])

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

    def _member(self, person: Ref) -> SnapMemberFacts:
        p = self.people[person]
        work = p.work or ReportedWork()
        school = p.enrollment
        month = self.ctx.date(RelevantDate.BENEFIT_MONTH)
        hours, earnings = self._weekly_hours(person), self._weekly_earnings(person)
        # Receiving disability benefits is proof of being unfit for work (273.24(c)(2)(i)).
        unfit = True if self.disabled[person] else work.unfit
        children = [c for c in self.members if person in self._guardians(c)]
        ages = [self.ages[c] for c in children]
        young = self.ctx.parameter("snap.student.limits").number("dependent_without_care_under")
        all_assisted = all(self.receives(m, *ASSISTANCE) for m in self.members)
        return SnapMemberFacts(
            disqualifications=p.disqualifications,
            ssn=SsnAnswer.DEEMED if p.ssn is None and all_assisted else p.ssn,
            immigration=self._immigration(p),
            student=SnapStudentFacts(
                person=person,
                age=self.ages[person],
                enrolled_half_time=school.in_school("post_secondary") if school else None,
                full_time=school.enrollment == "full_time" if school else None,
                unfit=unfit,
                receives_tanf=self.receives(person, IncomeType.TANF),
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
            ),
            work=SnapWorkFacts(
                person=person,
                age=self.ages[person],
                head_of_household=person == self.facts.applicant,
                in_school_or_training_half_time=school.in_school() if school else None,
                unfit=unfit,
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
                work_program_hours=work.program_hours,
                workfare=work.workfare,
                countable_months=work.countable_months,
                worked_80_hours_in_30_days=work.worked_80_hours_in_30_days,
                lost_regaining_work=work.lost_regaining_work,
                extension_months=work.extension_months,
                # Benefits for the month of application start on the day of application.
                full_month=self.applied <= month,
            ),
        )

    def _immigration(self, p: ReportedPerson) -> SnapImmigrationFacts:
        recorded = p.status
        if recorded is None:
            return SnapImmigrationFacts(person=p.id, status=None)
        asked = p.conditions
        earlier = [recorded.prior_status] if recorded.prior_status else []
        groups = []
        since = [recorded.granted_on]
        if asked:
            earlier += asked.earlier_statuses
            groups += asked.groups
            since.append(asked.qualified_since)
        if ImmigrationStatus.AMERICAN_INDIAN_BORN_ABROAD in earlier:
            groups.append(SnapGroup.AMERICAN_INDIAN_BORN_ABROAD)
        held = [STATUSES[s] for s in earlier if s in STATUSES]
        return SnapImmigrationFacts(
            person=p.id,
            status=STATUSES.get(recorded.status),
            birth_date=p.birth_date,
            # One that exempts is enough. Without the answers, others may be missing.
            earlier_statuses=held if asked or held else None,
            groups=groups if asked or groups else None,
            qualified_since=min((d for d in since if d), default=None),
            work_quarters=recorded.qualifying_quarters,
            disabled=self.disabled[p.id],
            military_connection=recorded.military_connection
            or (asked.military_connection if asked else None),
            lawfully_residing_on_august_22_1996=asked.lawfully_residing_on_august_22_1996
            if asked
            else None,
            source=recorded.source,
            verification=recorded.verification,
            fact_id=recorded.fact_id,
        )


def _total(amounts: list[Decimal | None]) -> Decimal | None:
    """Their sum, or None when one of them is not known."""
    known = [a for a in amounts if a is not None]
    return sum(known, ZERO) if len(known) == len(amounts) else None


@rule(
    id="snap.eligibility",
    version=1,
    program=Program.SNAP,
    citation=Citation(
        source="7 CFR 273.1, 273.2(f), (j), 273.10, 273.11(c), (d); 218-RICR-20-00-1 sections "
        "1.2, 1.4, 1.5, 1.6, 1.15",
        url=RICR_URL,
    ),
    effective=IN_FORCE,
    relevant_date=RelevantDate.BENEFIT_MONTH,
)
def snap_eligibility(ctx: RuleContext, facts: SnapEligibilityFacts) -> Criterion:
    """SNAP eligibility and benefits

    Decides a new application from the facts on record. It works out who is in the household
    and who of them can take part, the monthly income, expenses and resources that count, and
    from those the allotment and the certification period.

    A person who cannot take part does not make the others ineligible. The household is denied
    when nobody can take part, when it is over a limit, or when its benefit would be zero.

    When a fact the decision turns on is not on record, the result is unknown and lists what is
    needed. When one still has to be verified, the result is provisional until it is. A
    household over the limits that may have been authorized a TANF-funded service is asked about
    it only if that would make it eligible.

    Whether the household is entitled to expedited service is worked out from what it reported,
    and never holds up the decision.
    """
    title = "SNAP eligibility"
    case = _Case(ctx, facts)

    # Who buys and prepares food together, whether or not each of them can take part.
    household = ctx.apply(snap_household, case.household())
    if household.outcome is Outcome.FAIL:
        return _concluded(ctx, ctx.all_of(title, household), case)
    together = household.find("snap_household_members")
    case.members = [p for p in case.people if together and p in together.value]
    ages = case.known_ages(case.members or case.people)
    if together is None or ages.outcome is Outcome.UNKNOWN:
        # What holds for each person depends on who is in the household and how old they are (a
        # young child can except an adult from the time limit), so these are settled first.
        return _concluded(ctx, ctx.all_of(title, household, ages), case)
    members = case.members

    # What each of them receives, whether they are disabled, and who can take part.
    incomes = case.incomes()
    basis = [household, ages, *case.disabilities(), *case.taking_part()]
    budgeted = case.household(decided=True)
    standing = ctx.apply(snap_household, budgeted)
    if standing.outcome is Outcome.FAIL:  # nobody can take part
        return _concluded(ctx, ctx.all_of(title, *basis, standing), case, standing)
    found_roles = standing.find("member_roles")
    assert found_roles is not None  # noqa: S101 (set once the household stands)
    roles: dict[Ref, str] = found_roles.value
    counted = [p for p in members if roles[p] != "nonmember"]
    takes_part = [p for p in counted if roles[p] == "member"]
    special = [p for p in counted if case.ages[p] >= case.elderly_from or case.disabled[p]]

    # What counts of the income, bills and resources of everyone in the household.
    basis += [step for n, step in incomes.items() if facts.income[n].person in counted]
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
    home = case.people[facts.applicant].living_arrangement
    expenses = ctx.apply(
        snap_expenses,
        SnapExpensesFacts(
            items=facts.expenses,
            roles=roles,
            with_own_income=[p for p in counted if case.has_income(p)],
            elderly_or_disabled=special,
            average_expenses=facts.circumstances.average_expenses,
            energy_assistance=facts.energy_assistance,
            homeless=home in (LivingArrangement.HOMELESS, LivingArrangement.SHELTER),
        ),
    )
    basis.append(expenses)
    resources = ctx.apply(
        snap_countable_resources,
        SnapResourceFacts(
            items=facts.resources,
            roles=roles,
            ages={p: case.ages[p] for p in counted},
            receives_assistance=[p for p in counted if case.receives(p, *ASSISTANCE)],
            elderly_or_disabled=any(p in special for p in takes_part),
        ),
    )
    deductible = expenses.find("deductible_expenses")
    countable = resources.find("countable_resources")
    liquid = resources.find("liquid_resources")
    assert deductible and countable and liquid  # noqa: S101 (always established)

    # Categorical eligibility (273.2(j)(2); RICR 1.5.1(A), (G)). A disqualified member rules it
    # out for everyone, but over a work requirement only the head of household does ((vii)).
    service = facts.circumstances.tanf_funded_service
    barred = any(
        kind is not Disqualification.WORK_REQUIREMENT or p == facts.applicant
        for p in members
        for kind in case.people[p].disqualifications or []
    )
    known: Categorical = "tanf_service" if service else "none"
    if barred:
        known = "none"
    elif all(case.receives(p, *ASSISTANCE) for p in takes_part):
        known = "all_assistance"

    def budget(categorical: Categorical, owned: Decimal | None) -> SnapFinancialFacts:
        return SnapFinancialFacts(
            household=budgeted,
            disabled=[p for p in counted if case.disabled[p]],
            income=items,
            expenses=SnapExpenses.model_validate(deductible.value),
            countable_resources=owned,
            categorical=categorical,
        )

    def allotment(categorical: Categorical, owned: Decimal | None) -> Criterion:
        terms = SnapBenefitFacts(financial=budget(categorical, owned), initial_month=True)
        return ctx.apply(snap_allotment, terms)

    def benefits(owned: Decimal | None) -> Criterion:
        normal = allotment(known, owned)
        if barred or service is not None or known != "none" or normal.outcome is Outcome.PASS:
            return normal
        authorized = read(ctx, "tanf_funded_service", None, facts.circumstances)
        through_service = allotment("tanf_service", owned)
        return ctx.any_of(
            "Within the limits, or eligible through a TANF-funded service",
            normal,
            ctx.all_of("Through a TANF-funded service", ctx.is_true(authorized), through_service),
        )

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
    )
    steps = [benefit]
    if benefit.outcome is not Outcome.FAIL:
        certification = ctx.apply(snap_certification, terms)
        steps.append(certification)
        kind = certification.find("certification_type")
        if kind is None or kind.value != "esap":  # it would change the period
            asked = read(ctx, "migrant_or_seasonal_farmworker", farmworker, facts.circumstances)
            steps.append(ctx.establish("Migrant or seasonal farm work", asked))
    screening = ctx.apply(snap_expedited_service, terms)
    result = ctx.all_of(
        title,
        *basis,
        ctx.resting_on("Benefit and certification", basis, *steps),
        ctx.alongside("Expedited service", screening),
        *([] if limited else [ctx.alongside("Resources, which do not decide it", resources)]),
    )
    return _concluded(ctx, result, case, standing, steps, screening)


def _concluded(
    ctx: RuleContext,
    result: Criterion,
    case: _Case,
    standing: Criterion | None = None,
    benefit: Iterable[Criterion] = (),
    screening: Criterion | None = None,
) -> Criterion:
    """Repeat the conclusions at the top of the determination: who takes part, the figures and
    what is still needed. While facts are missing, only what does not rest on them is given."""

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
        repeat(benefit, "gross_income", "net_income")
    if result.outcome in (Outcome.PASS, Outcome.PENDING_VERIFICATION):
        repeat(benefit, *BENEFIT, *PERIOD)
    needed = facts_needed(result)
    if result.outcome is not Outcome.FAIL and screening is not None:
        repeat([screening], "expedited", "benefits_due_by")
        needed += [f for f in facts_needed(screening) if f not in needed]
    ctx.derive("facts_needed", lambda: [f.to_dict() for f in needed])
    ctx.derive("facts_to_verify", lambda: [f.to_dict() for f in facts_to_verify(result)])
    return result
