"""Version 2 of the SNAP application contract (#125): version 1 and the questions it doesn't ask.
docs/architecture/snap-application.md.

Every new answer can be left out. That says nobody has answered it, and it is never a "no". The
names are those of the requests that record the same answers later (``snap_answers``).
"""

from collections.abc import Iterator
from typing import Literal, Self

from pydantic import Field, StrictBool, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.models.financial import IncomeType
from app.models.status import ImmigrationStatus
from app.schemas.snap_answers import AddressAnswer
from app.schemas.snap_application import (
    MAX_ITEMS,
    Hours,
    IncomeItem,
    PersonIn,
    PersonOut,
    Ref,
    SnapApplicationOut,
    _Application,
    _Model,
    _Problem,
)


def _refuse_all(problems: list[_Problem]) -> None:
    """Each problem keeps its own place in the response, and nothing that was submitted."""
    if problems:
        raise ValidationError.from_exception_data(
            "answers",
            [
                InitErrorDetails(type=PydanticCustomError(code, message), loc=loc, input=None)
                for code, loc, message in problems
            ],
            hide_input=True,
        )


class StudentIn(_Model):
    """``level``: of someone enrolled, and only then."""

    enrollment: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"]
    level: Literal["secondary", "post_secondary"] | None = None
    work_study: StrictBool | None = None
    on_the_job_training: StrictBool | None = None
    training_program_placement: StrictBool | None = None
    adequate_child_care: StrictBool | None = None

    @model_validator(mode="after")
    def _level(self) -> Self:
        enrolled = self.enrollment != "not_enrolled"
        if enrolled and self.level is None:
            message = "Say what level of school they are enrolled in"
            _refuse_all([("answer_needed", ("level",), message)])
        if not enrolled and self.level is not None:
            message = "Someone who is not enrolled has no level of school"
            _refuse_all([("answers_conflict", ("level",), message)])
        return self


class WorkIn(_Model):
    """What a person can say about themselves. Waived areas and the months already counted come
    from records, so a worker adds them. ``other_exemption``: never say which."""

    weekly_hours: Hours | None = None
    unpaid_hours: Hours | None = None
    program_hours: Hours | None = None
    workfare: StrictBool | None = None
    unfit: StrictBool | None = None
    pregnant: StrictBool | None = None
    cares_for_incapacitated: StrictBool | None = None
    complying_with_ri_works: StrictBool | None = None
    unemployment_claim: StrictBool | None = None
    other_exemption: StrictBool | None = None
    indian: StrictBool | None = None


class _PersonAnswers(_Model):
    # Why there is no number to give. That there is one can't be recorded without the number, which
    # only a worker records, so it stays open.
    ssn_status: Literal["applied", "good_cause", "refused"] | None = None
    receives_ri_works: StrictBool | None = None  # an RI Works grant covers them
    student: StudentIn | None = None
    work: WorkIn | None = None


class HomeIn(_Model):
    """Where the applicant lives. ``homeless`` covers shelters. Anyone in a facility is asked
    later, and never about the kind of place."""

    living_arrangement: Literal["private_residence", "homeless"]
    address: AddressAnswer | None = None

    @model_validator(mode="after")
    def _address(self) -> Self:
        in_a_home = self.living_arrangement == "private_residence"
        if in_a_home and self.address is None:
            _refuse_all([("answer_needed", ("address",), "Give the address of the home")])
        if not in_a_home and self.address is not None:
            message = "Someone homeless has no home address"
            _refuse_all([("answers_conflict", ("address",), message)])
        return self


# The races and ethnicities of FNS-101 (12-08), which says these are two questions. More could be
# offered only if each maps to one of these (FNS Instruction 113-1, quoted in 88 FR 86563).
# "declined": they were asked and chose not to say, which is not the same as nobody having asked.
Race = Literal[
    "american_indian_or_alaska_native",
    "asian",
    "black_or_african_american",
    "native_hawaiian_or_other_pacific_islander",
    "white",
    "declined",
]
Ethnicity = Literal["hispanic_or_latino", "not_hispanic_or_latino", "declined"]


class HouseholdIn(_Model):
    """``ethnicity`` and ``race``: the applicant's, in their own words and only if they want to say
    (7 CFR 272.6(g)). FNS-101 counts one person per household, the one who applies, so nobody else
    is asked. No rule reads them."""

    ethnicity: Ethnicity | None = None
    race: list[Race] | None = Field(default=None, min_length=1, max_length=5)
    home: HomeIn | None = None
    heating_or_cooling_billed: StrictBool | None = None
    energy_assistance_received: StrictBool | None = None
    tanf_funded_service: StrictBool | None = None
    farmworker: StrictBool | None = None

    @field_validator("race")
    @classmethod
    def _races(cls, race: list[Race] | None) -> list[Race] | None:
        if race and len(set(race)) < len(race):
            raise PydanticCustomError("answers_conflict", "Name each race once")
        if race and "declined" in race and len(race) > 1:
            raise PydanticCustomError(
                "answers_conflict", "Someone who chose not to say has no race on record"
            )
        return race


# "declined": the household chose not to give it, which it does not have to (7 CFR 273.4(b)(2)).
# The person then can't get SNAP, and the others still can.
Citizenship = ImmigrationStatus | Literal["declined"]


class PersonV2In(PersonIn, _PersonAnswers):
    citizenship_status: Citizenship  # type: ignore[assignment]  # one more answer than version 1


class IncomeV2Item(IncomeItem):
    # Whom a foster care or guardianship payment is for, and only that (7 CFR 273.9(b)(2)(ii),
    # (c)(15); RICR 1.5.3(A)(24)). ``person`` is who gets it.
    for_person: Ref | None = None


class SnapApplicationV2In(_Application[PersonV2In]):
    income: list[IncomeV2Item] = Field(max_length=MAX_ITEMS)  # type: ignore[assignment]
    household: HouseholdIn | None = None

    def _paid_for_problems(self) -> Iterator[_Problem]:
        known = {p.ref for p in self.people}
        for i, item in enumerate(self.income):
            where = ("income", i, "for_person")
            foster = item.type is IncomeType.FOSTER_CARE
            if foster and item.for_person is None:
                yield "for_person_required", where, "Say whom the payment is for"
            elif not foster and item.for_person is not None:
                yield (
                    "for_person_not_foster_care",
                    where,
                    "Only a foster care payment is for someone",
                )
            elif item.for_person is not None and item.for_person not in known:
                yield "unknown_ref", where, "Not one of the people on the application"
            elif item.for_person is not None and item.for_person == item.person:
                yield "same_person", where, "Choose someone other than who gets the payment"


class PersonV2Out(PersonOut, _PersonAnswers):
    citizenship_status: Citizenship  # type: ignore[assignment]


class SnapApplicationV2Out(SnapApplicationOut):
    people: list[PersonV2Out]  # type: ignore[assignment]  # each is a PersonOut
    income: list[IncomeV2Item]  # type: ignore[assignment]  # each is an IncomeItem
    household: HouseholdIn | None = None


class AgeRange(_Model):
    """From one age to just under another."""

    start: int
    under: int


class SnapIntakeAges(_Model):
    """The ages at which an answer can make a difference, so that nobody else is asked."""

    student: AgeRange  # the student rule
    time_limit: AgeRange  # the time limit on adults without dependents
    no_time_limit_with_child_under: int
    child_care: AgeRange  # a student's child whose care can matter
    student_earnings_under: int  # whose own earnings may not count while in school
    elderly_from: int


class SnapIntakeAgesOut(_Model):
    """``None`` when the figures can't be used yet. Then everyone is asked."""

    ages: SnapIntakeAges | None
