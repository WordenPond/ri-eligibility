"""The SNAP application contract (#112): docs/architecture/snap-application.md.

People are named by a ``ref`` the client chooses. Every list is required, so an empty one is an
answer ("no income"), never a question that was skipped. Errors point at the exact field and
never repeat what was submitted.
"""

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    ValidationError,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.models.application import ApplicationStatus
from app.models.financial import ExpenseType, Frequency, IncomeType, ResourceType
from app.models.status import ImmigrationStatus
from app.rules import Outcome
from app.rules.programs.snap.reported import ResourceUse

MAX_AGE = 130  # as in the SNAP rule inputs: an older birth date is a typing mistake
MAX_PEOPLE = 50
MAX_ITEMS = 200  # per list; bounds the work one request can ask for
MAX_HOURS = 168  # in a week


def _iso_date(value: Any) -> Any:
    """Only ``YYYY-MM-DD``: Pydantic would also read a number as a Unix timestamp."""
    if isinstance(value, date) or (
        isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)
    ):
        return value
    raise PydanticCustomError("date_format", "Enter a date as YYYY-MM-DD")


def _hours(value: str) -> str:
    if Decimal(value) > MAX_HOURS:
        raise PydanticCustomError("too_many_hours", "A week has 168 hours")
    return format(Decimal(value).normalize(), "f")  # as it is compared: 20, not 20.0


IsoDate = Annotated[date, BeforeValidator(_iso_date)]
Ref = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
# No control characters (PostgreSQL cannot store NUL).
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
# A decimal string, never a JSON number, so no amount passes through binary floating point.
Amount = Annotated[
    str, StringConstraints(pattern=r"^[0-9]{1,10}(\.[0-9]{1,2})?$"), Field(examples=["520.00"])
]
Hours = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9]{1,3}(\.[0-9]{1,2})?$"),
    AfterValidator(_hours),
    Field(examples=["25"]),
]


class _Model(BaseModel):
    # hide_input_in_errors: a validation error that reaches a log has no values in it.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class PersonIn(_Model):
    ref: Ref
    given_name: Name
    family_name: Name
    birth_date: IsoDate
    citizenship_status: ImmigrationStatus
    disabled: StrictBool


class RelationshipItem(_Model):
    """``parent``: a is the natural, adoptive or step parent of b. ``parental_control``: a, who is
    not b's parent, has parental control of b. Same direction as ``SnapRelationship``."""

    kind: Literal["spouse", "parent", "parental_control"]
    a: Ref
    b: Ref


class IncomeItem(_Model):
    person: Ref
    type: IncomeType
    amount: Amount  # for one hour when the frequency is hourly
    frequency: Frequency
    # Exactly for hourly pay. Only then is it in a response.
    hours_per_week: Hours | None = None


class ExpenseItem(_Model):
    type: ExpenseType
    amount: Amount
    frequency: Frequency
    paid_by: Ref


class ResourceWorth(_Model):
    type: ResourceType
    value: Amount
    # What it is used for, and whether a vehicle is licensed (#183). Left out: nobody has said.
    # Which uses go with which kind is the parameter snap.resource_use, so the service checks.
    use: ResourceUse | None = None
    licensed: StrictBool | None = None


class ResourceItem(ResourceWorth):
    owner: Ref


class _ReportedFacts(_Model):
    application_date: IsoDate
    applicant: Ref
    relationships: list[RelationshipItem] = Field(max_length=MAX_ITEMS)
    living_together: list[list[Ref]] = Field(max_length=MAX_PEOPLE)
    purchase_and_prepare_together: list[list[Ref]] = Field(max_length=MAX_PEOPLE)
    income: list[IncomeItem] = Field(max_length=MAX_ITEMS)
    expenses: list[ExpenseItem] = Field(max_length=MAX_ITEMS)
    resources: list[ResourceItem] = Field(max_length=MAX_ITEMS)


# (error code, where, plain message)
_Problem = tuple[str, tuple[int | str, ...], str]


class _Application[P: PersonIn](_ReportedFacts):
    """What every version of the contract has."""

    people: list[P] = Field(min_length=1, max_length=MAX_PEOPLE)
    # A random key the form makes once per draft and resends on every attempt, so a retry after a
    # dropped connection is safe (#127). It is not part of the reported facts and never echoed back.
    submission_key: uuid.UUID | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        """Everything that could not be stored as evidence is refused here, before any write."""
        problems = [
            *self._people_problems(),
            *self._ref_problems(),
            *self._relationship_problems(),
            *self._group_problems(),
            *self._hourly_problems(),
            *self._paid_for_problems(),
        ]
        if problems:
            # Nested line errors keep their own location in FastAPI's 422 response.
            raise ValidationError.from_exception_data(
                "SnapApplicationIn",
                [
                    InitErrorDetails(type=PydanticCustomError(code, message), loc=loc, input=None)
                    for code, loc, message in problems
                ],
                hide_input=True,
            )
        return self

    def _people_problems(self) -> Iterator[_Problem]:
        # UTC is never behind Rhode Island, so a local "today" always passes.
        if self.application_date > datetime.now(UTC).date():
            yield "date_in_future", ("application_date",), "The date cannot be in the future"
        seen: set[str] = set()
        for i, person in enumerate(self.people):
            if person.ref in seen:
                yield "duplicate_ref", ("people", i, "ref"), "Each person needs a different ref"
            seen.add(person.ref)
            where = ("people", i, "birth_date")
            if person.birth_date > self.application_date:
                yield "birth_after_application", where, "Born after the application date"
            elif self.application_date.year - person.birth_date.year > MAX_AGE:
                yield "birth_too_early", where, f"More than {MAX_AGE} years before the application"

    def _ref_problems(self) -> Iterator[_Problem]:
        known = {p.ref for p in self.people}
        used: list[tuple[tuple[int | str, ...], str]] = [(("applicant",), self.applicant)]
        for i, rel in enumerate(self.relationships):
            used += [(("relationships", i, "a"), rel.a), (("relationships", i, "b"), rel.b)]
        for field, groups in self._groups():
            used += [((field, i, j), r) for i, g in enumerate(groups) for j, r in enumerate(g)]
        used += [(("income", i, "person"), item.person) for i, item in enumerate(self.income)]
        used += [(("expenses", i, "paid_by"), e.paid_by) for i, e in enumerate(self.expenses)]
        used += [(("resources", i, "owner"), r.owner) for i, r in enumerate(self.resources)]
        for where, ref in used:
            if ref not in known:
                yield "unknown_ref", where, "Not one of the people on the application"

    def _relationship_problems(self) -> Iterator[_Problem]:
        seen: set[tuple[bool, frozenset[str]]] = set()
        for i, rel in enumerate(self.relationships):
            if rel.a == rel.b:
                yield "same_person", ("relationships", i, "b"), "Choose two different people"
                continue
            # Spouse and parent are one fact per pair; parental control is a separate fact.
            key = (rel.kind == "parental_control", frozenset({rel.a, rel.b}))
            if key in seen:
                message = "These two people already have a relationship of this kind"
                yield "duplicate_relationship", ("relationships", i), message
            seen.add(key)

    def _group_problems(self) -> Iterator[_Problem]:
        for field, groups in self._groups():
            seen: set[str] = set()
            for i, group in enumerate(groups):
                if not group:
                    yield "empty_group", (field, i), "A group needs at least one person"
                for j, ref in enumerate(group):
                    if ref in seen:
                        yield "already_in_group", (field, i, j), "A person can be listed only once"
                    seen.add(ref)

    def _hourly_problems(self) -> Iterator[_Problem]:
        # A rate for an hour says nothing without the hours, and the rules never guess them.
        for i, item in enumerate(self.income):
            where = ("income", i, "hours_per_week")
            if item.frequency is Frequency.HOURLY and item.hours_per_week is None:
                yield "hours_required", where, "Enter how many hours a week are paid"
            elif item.frequency is not Frequency.HOURLY and item.hours_per_week is not None:
                yield "hours_not_hourly", where, "Hours go only with pay by the hour"
        for i, expense in enumerate(self.expenses):
            if expense.frequency is Frequency.HOURLY:
                message = "Enter the amount for a day, week, month or other period"
                yield "hourly_not_supported", ("expenses", i, "frequency"), message

    def _paid_for_problems(self) -> Iterator[_Problem]:
        """Version 1 can't say whom a foster care or guardianship payment is for, and the rules
        need it, so it refuses one. Version 2 asks."""
        for i, item in enumerate(self.income):
            if item.type is IncomeType.FOSTER_CARE:
                message = "Only version 2 can say whom a foster care payment is for"
                yield "version_2_needed", ("income", i, "type"), message

    def _groups(self) -> tuple[tuple[str, list[list[str]]], ...]:
        return (
            ("living_together", self.living_together),
            ("purchase_and_prepare_together", self.purchase_and_prepare_together),
        )


class SnapApplicationIn(_Application[PersonIn]):
    """Version 1. Version 2 adds questions (``snap_application_v2``); this one stays as it is."""


class PersonRefOut(_Model):
    ref: Ref
    person_id: uuid.UUID


class SnapApplicationCreated(_Model):
    application_id: uuid.UUID
    people: list[PersonRefOut]


class PersonOut(PersonIn):
    person_id: uuid.UUID
    # None: the household chose not to give it, which only version 2 can say (#126).
    citizenship_status: ImmigrationStatus | None  # type: ignore[assignment]


class SnapApplicationOut(_ReportedFacts):
    application_id: uuid.UUID
    status: ApplicationStatus
    submitted_at: datetime
    people: list[PersonOut]


MAX_PAGE_SIZE = 100


class SnapApplicationListIn(_Model):
    """How to list applications: a page, and optional filters.

    ``decided``: only those with a determination (``true``) or without one (``false``); omitted
    shows both. ``filed_from``/``filed_to`` bound ``application_date``, inclusive.
    ``oldest_first``: the oldest first instead of the newest. Day 30 and day 60 follow the date
    of application, so for those not decided this puts the nearest deadline first (#159).
    """

    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = 25
    filed_from: IsoDate | None = None
    filed_to: IsoDate | None = None
    # Not StrictBool: this is a query parameter, which arrives as the string "true"/"false".
    decided: bool | None = None
    oldest_first: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        out_of_order = (
            self.filed_from is not None
            and self.filed_to is not None
            and self.filed_from > self.filed_to
        )
        if out_of_order:
            raise ValidationError.from_exception_data(
                "SnapApplicationListIn",
                [
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "date_range", "The start date is after the end date"
                        ),
                        loc=("filed_to",),
                        input=None,
                    )
                ],
                hide_input=True,
            )
        return self


class SnapApplicationSummary(_Model):
    """As little as a worker needs to pick the right application out of a list."""

    application_id: uuid.UUID
    application_date: IsoDate
    submitted_at: datetime
    status: ApplicationStatus
    applicant_given_name: Name
    applicant_family_name: Name
    decided: bool
    # The last day to decide it, and the day after which it can be denied for what the household
    # owes (#159). None when those days can't be used: not on record, or not reviewed outside
    # DEMO MODE.
    decide_by: IsoDate | None = None
    deny_after: IsoDate | None = None


class SnapApplicationPage(_Model):
    applications: list[SnapApplicationSummary]
    page: int
    page_size: int
    total: int


class SnapDeterminationSummary(_Model):
    """As little as a worker needs to pick the right decision: date and outcome, newest first."""

    determination_id: uuid.UUID
    created_at: datetime
    outcome: Outcome
    demo: bool
