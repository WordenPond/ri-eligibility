"""The MAGI Medicaid application contract (#42): docs/architecture/magi-application.md.

As in the other contracts, people are named by a ``ref`` the client chooses, every list is
required (an empty one is an answer), and errors point at the field without repeating it. An
answer that may be left out stays open when it is, and is never taken for a "no".

This form takes income as an amount and how often it is paid (hourly, weekly, every two weeks,
twice a month or monthly; #94), and refuses the kinds of income whose MAGI treatment depends on
facts it does not ask (decision of 2026-12-17, in the document above).
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import Field, StrictBool, ValidationError, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.models.financial import IncomeType
from app.models.household import FilingStatus
from app.models.status import CITIZEN_STATUSES, ImmigrationStatus
from app.rules.programs.magi.income import PayFrequency
from app.rules.programs.magi.verification import Explanation
from app.schemas.msp_application import ApplicationIn, ApplyingPersonIn
from app.schemas.snap_application import MAX_AGE, MAX_ITEMS, Amount, IsoDate, Ref, _Model, _Problem

MAX_PEOPLE = 12

# The kinds of income the form takes, and those it refuses with what it would need to ask.
NOT_TAKEN: dict[IncomeType, str] = {
    IncomeType.PENSION: "a pension, whose taxable part it doesn't ask",
    IncomeType.RETIREMENT_DISTRIBUTION: "a retirement distribution, whose taxable part it "
    "doesn't ask",
    IncomeType.ALIMONY_RECEIVED: "alimony, which counts only under a divorce before 2019",
    IncomeType.RENTAL: "rental income, whose net it doesn't ask",
    IncomeType.FOSTER_CARE: "foster care payments, which may not be income for taxes",
    IncomeType.OTHER: "other income, whose kind it needs",
}


class PregnancyIn(_Model):
    due_date: IsoDate
    expected: int = Field(default=1, ge=1, le=8)


class MagiMedicareIn(_Model):
    """``part_a``: premium-free, bought, or none. Either part keeps an adult out of the adult
    group (42 CFR 435.119(b)(3))."""

    part_a: Literal["premium_free", "bought", "none"] | None = None
    part_b: StrictBool | None = None


class SchoolIn(_Model):
    """As ``student_status`` records it: the level of someone enrolled, and only then."""

    enrollment: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"]
    level: Literal["secondary", "post_secondary"] | None = None


Hours = Decimal


class EngagementMonthIn(_Model):
    """What someone did toward community engagement in one month, given by its first day (#46,
    42 CFR 435.552): hours of work, community service and a work program; whether they were in
    school, and for less than half time its credit hours or, without them, hours in class; and
    the short-term hardships they had in it (435.555(d)). Left out: not asked."""

    month: IsoDate
    work_hours: Hours | None = Field(default=None, ge=0, le=744, decimal_places=2)
    community_service_hours: Hours | None = Field(default=None, ge=0, le=744, decimal_places=2)
    work_program_hours: Hours | None = Field(default=None, ge=0, le=744, decimal_places=2)
    education: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"] | None = (
        None
    )
    credit_hours: Hours | None = Field(default=None, ge=0, le=60, decimal_places=2)
    class_hours: Hours | None = Field(default=None, ge=0, le=744, decimal_places=2)
    hardship: list[Literal["inpatient", "disaster", "high_unemployment", "medical_travel"]] = Field(
        default=[], max_length=4
    )

    @model_validator(mode="after")
    def _a_month(self) -> Self:
        if self.month.day != 1:
            raise PydanticCustomError("not_a_month", "Give a month by its first day")
        if self.education != "less_than_half_time" and (
            self.credit_hours is not None or self.class_hours is not None
        ):
            raise PydanticCustomError(
                "not_asked", "Credit and class hours count only for school less than half time"
            )
        if len(set(self.hardship)) != len(self.hardship):
            raise PydanticCustomError("repeated", "Each hardship once")
        return self


class EngagementExclusionsIn(_Model):
    """Whether someone is excluded from community engagement for a reason no other record says
    (42 CFR 435.554(c)), and whether they work seasonally (435.552(g)). Left out: not asked."""

    former_foster_youth: StrictBool | None = None
    caregiver: StrictBool | None = None
    disabled_veteran: StrictBool | None = None
    medically_frail: StrictBool | None = None
    tanf_compliant: StrictBool | None = None
    treatment_program: StrictBool | None = None
    postpartum: StrictBool | None = None
    seasonal_worker: StrictBool | None = None


class CommunityEngagementIn(_Model):
    """Community engagement (#46): what someone did in each month asked about, at most 12, each
    once, and what excludes them."""

    months: list[EngagementMonthIn] = Field(default=[], max_length=12)
    exclusions: EngagementExclusionsIn = EngagementExclusionsIn()

    @model_validator(mode="after")
    def _each_month_once(self) -> Self:
        months = [m.month for m in self.months]
        if len(set(months)) != len(months):
            raise PydanticCustomError("repeated", "Each month once")
        return self


class MagiPersonIn(ApplyingPersonIn):
    """Someone in the household. ``medicare``: the parts they have; ``school``: whether they are
    enrolled, which decides whether an 18-year-old is a dependent child (210-RICR-30-00-1
    section 1.3(A)(3)); ``taxes``:
    how they expect to file this year, or ``not_filing``; ``files_jointly_with`` the spouse,
    exactly when filing jointly; ``claimed_by`` whoever expects to claim them as a dependent.
    ``required_to_file``: whether they expect to be required to file, which decides whether a
    child's or a dependent's income counts. ``indian_health_eligible``: an American Indian or
    Alaska Native who may get services from the Indian Health Service, a tribe or an urban
    Indian organization. ``ssn`` (``ApplyingPersonIn``): their Social Security number, if
    they gave it, so that electronic data sources can be asked about their income. For someone
    who is not a citizen (#43): ``status_since``, the day they got their status, from which a
    permanent resident's five years are counted; ``prior_status``, what a permanent resident
    held before; ``military_connection``, a veteran or on active duty, or the spouse or
    unmarried dependent child of one (8 U.S.C. 1613); left out, it is unknown, never a no."""

    status_since: IsoDate | None = None
    prior_status: ImmigrationStatus | None = None
    military_connection: StrictBool | None = None
    pregnancy: PregnancyIn | None = None
    school: SchoolIn | None = None
    medicare: MagiMedicareIn = MagiMedicareIn()
    caretaker_relative: StrictBool | None = None
    taxes: FilingStatus | Literal["not_filing"] | None = None
    files_jointly_with: Ref | None = None
    claimed_by: Ref | None = None
    required_to_file: StrictBool | None = None
    indian_health_eligible: StrictBool | None = None
    community_engagement: CommunityEngagementIn | None = None


class MagiRelationship(_Model):
    """``parent``: a is the natural, adoptive or step parent of b. The others go both ways."""

    kind: Literal["spouse", "parent", "sibling"]
    a: Ref
    b: Ref


class MagiIncomeItem(_Model):
    """Gross income as paid: ``amount`` each ``frequency``, an hourly rate with
    ``hours_per_week``. ``business_expenses``: of self-employment only, for the same period."""

    person: Ref
    type: IncomeType
    amount: Amount
    frequency: PayFrequency
    hours_per_week: Decimal | None = Field(default=None, gt=0, le=168, decimal_places=2)
    business_expenses: Amount | None = None


class MagiApplicationIn(ApplicationIn):
    """``living_together``: who lives with whom, in groups; someone in none lives on their own."""

    applicant: Ref
    people: list[MagiPersonIn] = Field(min_length=1, max_length=MAX_PEOPLE)
    relationships: list[MagiRelationship] = Field(max_length=MAX_ITEMS)
    living_together: list[list[Ref]] = Field(max_length=MAX_PEOPLE)
    income: list[MagiIncomeItem] = Field(max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        """Everything that could not be stored as evidence or decided is refused here."""
        problems = [*self._people(), *self._refs(), *self._taxes(), *self._income()]
        if problems:
            raise ValidationError.from_exception_data(
                type(self).__name__,
                [
                    InitErrorDetails(type=PydanticCustomError(code, message), loc=loc, input=None)
                    for code, loc, message in problems
                ],
                hide_input=True,
            )
        return self

    def by_ref(self) -> dict[str, MagiPersonIn]:
        return {p.ref: p for p in self.people}

    def _people(self) -> Iterator[_Problem]:
        # UTC is never behind Rhode Island, so a local "today" always passes.
        if self.application_date > datetime.now(UTC).date():
            yield "date_in_future", ("application_date",), "The date cannot be in the future"
        seen: set[str] = set()
        for i, person in enumerate(self.people):
            if person.ref in seen:
                yield "duplicate_ref", ("people", i, "ref"), "Each person needs a different ref"
            seen.add(person.ref)
            where: tuple[int | str, ...] = ("people", i, "birth_date")
            if person.birth_date > self.application_date:
                yield "birth_after_application", where, "Born after the application date"
            elif self.application_date.year - person.birth_date.year > MAX_AGE:
                yield "birth_too_early", where, f"More than {MAX_AGE} years before the application"
            if person.citizenship_status in CITIZEN_STATUSES and (
                person.status_since is not None
                or person.prior_status is not None
                or person.military_connection
            ):
                message = "Only someone who is not a citizen is asked about their status"
                yield "answers_conflict", ("people", i, "citizenship_status"), message
            if person.status_since is not None and person.status_since > self.application_date:
                where = ("people", i, "status_since")
                yield "date_after_application", where, "After the application date"
            resident = ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
            if person.prior_status in {*CITIZEN_STATUSES, resident} or (
                # A citizen's is refused above.
                person.prior_status is not None
                and person.citizenship_status not in {*CITIZEN_STATUSES, resident}
            ):
                where = ("people", i, "prior_status")
                yield "answers_conflict", where, "A status held before being a permanent resident"
            if person.pregnancy is not None and person.pregnancy.due_date < self.application_date:
                where = ("people", i, "pregnancy", "due_date")
                yield "date_before_application", where, "Due before the application date"
            if (person.school is None or person.school.enrollment == "not_enrolled") != (
                person.school is None or person.school.level is None
            ):
                message = "The level of someone enrolled, and only then"
                yield "answers_conflict", ("people", i, "school", "level"), message

    def _refs(self) -> Iterator[_Problem]:
        people = self.by_ref()
        if self.applicant not in people:
            yield "unknown_ref", ("applicant",), "Not one of the people on the application"
        elif not people[self.applicant].applying:
            yield "not_applying", ("applicant",), "The applicant has to be applying"
        used: list[tuple[tuple[int | str, ...], str]] = []
        pairs: set[frozenset[str]] = set()
        for i, rel in enumerate(self.relationships):
            used += [(("relationships", i, "a"), rel.a), (("relationships", i, "b"), rel.b)]
            if rel.a == rel.b:
                yield "same_person", ("relationships", i, "b"), "Two different people"
            elif (pair := frozenset((rel.a, rel.b))) in pairs:
                message = "Two people are related one way only"
                yield "duplicate_relationship", ("relationships", i), message
            else:
                pairs.add(pair)
        placed: set[str] = set()
        for i, group in enumerate(self.living_together):
            if len(group) < 2:
                message = "A group is two people or more; someone alone is in none"
                yield "group_too_small", ("living_together", i), message
            for j, ref in enumerate(group):
                used.append((("living_together", i, j), ref))
                if ref in placed:
                    message = "Someone lives in one group only"
                    yield "in_two_groups", ("living_together", i, j), message
                placed.add(ref)
        for i, person in enumerate(self.people):
            for field in ("files_jointly_with", "claimed_by"):
                ref = getattr(person, field)
                if ref is not None:
                    used.append((("people", i, field), ref))
                    if ref == person.ref:
                        yield "same_person", ("people", i, field), "Someone else on it"
        used += [(("income", i, "person"), item.person) for i, item in enumerate(self.income)]
        for where, ref in used:
            if ref not in people:
                yield "unknown_ref", where, "Not one of the people on the application"

    def _taxes(self) -> Iterator[_Problem]:
        people = self.by_ref()
        spouses = {
            frozenset((r.a, r.b)) for r in self.relationships if r.kind == "spouse" and r.a != r.b
        }
        for i, person in enumerate(self.people):
            joint = person.taxes is FilingStatus.MARRIED_FILING_JOINTLY
            other = person.files_jointly_with
            if joint != (other is not None):
                message = "A joint return, and only that, needs the spouse it is filed with"
                yield "answers_conflict", ("people", i, "files_jointly_with"), message
            elif other is not None and other in people:
                if frozenset((person.ref, other)) not in spouses:
                    message = "Only spouses file jointly"
                    yield "not_spouses", ("people", i, "files_jointly_with"), message
                theirs = people[other]
                if theirs.taxes is not None and theirs.files_jointly_with != person.ref:
                    message = "Both spouses say they file one joint return"
                    yield "answers_conflict", ("people", i, "files_jointly_with"), message

    def _income(self) -> Iterator[_Problem]:
        for i, item in enumerate(self.income):
            if item.type in NOT_TAKEN:
                message = f"This form doesn't take {NOT_TAKEN[item.type]} yet"
                yield "not_taken_yet", ("income", i, "type"), message
            hourly = item.frequency is PayFrequency.HOURLY
            if hourly != (item.hours_per_week is not None):
                message = "Hours a week go with hourly pay, and only with it"
                yield "answers_conflict", ("income", i, "hours_per_week"), message
            expenses = item.business_expenses
            if expenses is not None and hourly:
                message = "Business expenses are for a pay period, not an hour"
                yield "answers_conflict", ("income", i, "business_expenses"), message
            elif expenses is not None and item.type is not IncomeType.SELF_EMPLOYMENT:
                message = "Only self-employment has business expenses"
                yield "answers_conflict", ("income", i, "business_expenses"), message
            elif expenses is not None and Decimal(expenses) > Decimal(item.amount):
                # A loss lowers adjusted gross income by offsetting other income (26 USC 62).
                message = "This form doesn't take a self-employment loss yet"
                yield "not_taken_yet", ("income", i, "business_expenses"), message


class IncomeCheckOut(_Model):
    """What asking the income data sources came to, in counts only (#43): how many people were
    asked, how many had a record, and how many couldn't be asked for want of a Social Security
    number. What each source found is evidence, read with the decision."""

    asked: int
    found: int
    without_ssn: int


class IncomeExplanationIn(_Model):
    """The reasonable explanation ``person_id`` gave for a difference between the income they
    reported and what electronic data found (210-RICR-30-00-5.10(B))."""

    person_id: uuid.UUID
    explanation: Explanation


class IncomeProofIn(_Model):
    """Documents prove the income ``person_id`` reported, such as pay stubs for the last four
    weeks or an employer's letter (210-RICR-30-00-5.12(A))."""

    person_id: uuid.UUID


class StatusCheckOut(_Model):
    """What asking SSA and SAVE came to, in counts only (#43): how many people were asked, how
    many statuses were confirmed, and how many couldn't be asked for want of a Social Security
    number. Someone whose status is verified already isn't asked."""

    asked: int
    confirmed: int
    without_ssn: int


class StatusProofIn(_Model):
    """Documents prove the citizenship or immigration status ``person_id`` said they have
    (42 CFR 435.407; 210-RICR-10-00-3 section 3.7(G)(1))."""

    person_id: uuid.UUID


class CommunityEngagementAnswerIn(CommunityEngagementIn):
    """Community engagement of ``person_id`` recorded after filing (#46, 42 CFR 435.557(b)(4)):
    what they said (``self_attested``), what a document shows (``document``), or what the worker
    found in another record (``caseworker``)."""

    person_id: uuid.UUID
    source: Literal["self_attested", "document", "caseworker"]
