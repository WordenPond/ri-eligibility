"""Version 2 of the SNAP application contract (#125): version 1 and the questions it doesn't ask.
docs/architecture/snap-application.md.

Every new answer can be left out. That says nobody has answered it, and it is never a "no". The
names are those of the requests that record the same answers later (``snap_answers``).
"""

from typing import Literal, Self

from pydantic import StrictBool, ValidationError, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.models.status import ImmigrationStatus
from app.schemas.snap_answers import AddressAnswer
from app.schemas.snap_application import (
    Hours,
    PersonIn,
    PersonOut,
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


class HouseholdIn(_Model):
    home: HomeIn | None = None
    heating_or_cooling_billed: StrictBool | None = None
    energy_assistance_received: StrictBool | None = None
    tanf_funded_service: StrictBool | None = None
    farmworker: StrictBool | None = None


# "declined": the household chose not to give it, which it does not have to (7 CFR 273.4(b)(2)).
# The person then can't get SNAP, and the others still can.
Citizenship = ImmigrationStatus | Literal["declined"]


class PersonV2In(PersonIn, _PersonAnswers):
    citizenship_status: Citizenship  # type: ignore[assignment]  # one more answer than version 1


class SnapApplicationV2In(_Application[PersonV2In]):
    household: HouseholdIn | None = None


class PersonV2Out(PersonOut, _PersonAnswers):
    citizenship_status: Citizenship  # type: ignore[assignment]


class SnapApplicationV2Out(SnapApplicationOut):
    people: list[PersonV2Out]  # type: ignore[assignment]  # each is a PersonOut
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
