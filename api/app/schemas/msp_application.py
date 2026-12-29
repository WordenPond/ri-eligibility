"""The Medicare Savings Program application contract (#231): docs/architecture/msp-application.md.

As in the SNAP contract, people are named by a ``ref`` the client chooses, every list is
required (an empty one is an answer), and errors point at the field without repeating it. An
answer that may be left out stays open when it is, and is never taken for a "no".
"""

import uuid
from abc import abstractmethod
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Annotated, Literal, Protocol, Self

from pydantic import (
    Field,
    SecretStr,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.core.config import get_settings
from app.models.application import ApplicationStatus
from app.models.financial import Frequency, IncomeType, ResourceType
from app.models.person import IdentifierType
from app.models.status import CITIZEN_STATUSES, ImmigrationStatus
from app.rules import Outcome
from app.rules.programs.abd.reported import NOT_TAKEN
from app.schemas.signed_form import SignedApplicationIn, refuse_signer
from app.schemas.snap_application import (
    MAX_AGE,
    MAX_ITEMS,
    MAX_PAGE_SIZE,
    Amount,
    Hours,
    IsoDate,
    Name,
    PersonIn,
    Ref,
    _Model,
    _Problem,
)
from app.services.identifiers import IdentifierValidationError, normalize


class MedicareIn(_Model):
    """``part_a``: premium-free, bought, or none. ``part_b_immunosuppressive_only``: Part B
    for immunosuppressive drugs alone. ``may_buy_part_a_after_work``: of someone without Part A,
    who lost it on returning to work."""

    part_a: Literal["premium_free", "bought", "none"] | None = None
    part_b: StrictBool | None = None
    part_b_immunosuppressive_only: StrictBool | None = None
    may_buy_part_a_after_work: StrictBool | None = None


class ApplyingPersonIn(PersonIn):
    """``ssn``: their Social Security number, if they gave it, so that electronic data sources
    can be asked about them (42 CFR 435.910, 435.948; Social Security Act 1940; #43). Only
    someone applying has to give one (435.907(e)), and the form never requires it. For someone who
    is not a citizen (#43): ``status_since``, the day they got their status, from which a permanent
    resident's five years are counted; ``prior_status``, what a permanent resident held before;
    ``military_connection``, a veteran or on active duty, or the spouse or unmarried dependent
    child of one (8 U.S.C. 1613). Nobody has to say the status of someone who isn't applying."""

    applying: StrictBool
    citizenship_status: ImmigrationStatus | None = None  # type: ignore[assignment]
    ssn: SecretStr | None = None
    status_since: IsoDate | None = None
    prior_status: ImmigrationStatus | None = None
    military_connection: StrictBool = False

    @field_validator("ssn")
    @classmethod
    def _a_social_security_number(cls, ssn: SecretStr | None) -> SecretStr | None:
        """Refused as the person record would refuse it, never echoing the number."""
        if ssn is None:
            return None
        allowed = get_settings().allow_synthetic_identifiers
        try:
            digits = normalize(IdentifierType.SSN, ssn.get_secret_value(), allow_synthetic=allowed)
        except IdentifierValidationError:
            raise PydanticCustomError("ssn_invalid", "Not a Social Security number") from None
        return SecretStr(digits)


def status_problems(said: "StatusSaid", on: date) -> Iterator[_Problem]:
    """What contradicts itself in what was said about a citizenship or immigration status."""
    if getattr(said, "applying", False) and said.citizenship_status is None:
        message = "Someone applying has to say their citizenship or immigration status"
        yield "answer_needed", ("citizenship_status",), message
    if said.citizenship_status in CITIZEN_STATUSES and (
        said.status_since is not None or said.prior_status is not None or said.military_connection
    ):
        message = "Only someone who is not a citizen is asked about their status"
        yield "answers_conflict", ("citizenship_status",), message
    if said.status_since is not None and said.status_since > on:
        yield "date_after_application", ("status_since",), "After the application date"
    resident = ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
    if said.prior_status in {*CITIZEN_STATUSES, resident} or (
        # A citizen's is refused above.
        said.prior_status is not None
        and said.citizenship_status not in {*CITIZEN_STATUSES, resident}
    ):
        yield (
            "answers_conflict",
            ("prior_status",),
            "A status held before being a permanent resident",
        )


class StatusSaid(Protocol):
    @property
    def citizenship_status(self) -> ImmigrationStatus | None: ...
    @property
    def status_since(self) -> date | None: ...
    @property
    def prior_status(self) -> ImmigrationStatus | None: ...
    @property
    def military_connection(self) -> bool: ...


class MspPersonIn(ApplyingPersonIn):
    medicare: MedicareIn


class MspIncomeItem(_Model):
    person: Ref
    type: IncomeType
    amount: Amount  # for one hour when the frequency is hourly
    frequency: Frequency
    hours_per_week: Hours | None = None  # exactly for hourly pay
    business_expenses: Amount | None = None  # self-employment only, for the same period


class MspResourceItem(_Model):
    """Owned by one person, or by both spouses together."""

    owners: list[Ref] = Field(min_length=1, max_length=2)
    type: ResourceType
    value: Amount


class ApplicationIn(_Model):
    """What every application has: the day it was filed, and the key a client sends again with a
    retry."""

    application_date: IsoDate
    submission_key: uuid.UUID | None = None
    # Who signed it, when a worker enters what someone else signed (signed-forms.md). Left out, it
    # stays unknown, and never holds up the filing.
    signed: SignedApplicationIn | None = None

    @model_validator(mode="after")
    def _signer(self) -> Self:
        refuse_signer(self.signed, snap=getattr(self, "snap", None) is not None)
        return self


class SsiApplicationIn[P: ApplyingPersonIn](ApplicationIn):
    """What applications decided by the SSI method have in common: the applicant, and their
    spouse if they live together (``spouse``, listed in ``people``, applying or not; ``None``
    says there is no such spouse), their income and their resources."""

    applicant: Ref
    people: list[P] = Field(min_length=1, max_length=2)
    spouse: Ref | None
    income: list[MspIncomeItem] = Field(max_length=MAX_ITEMS)
    resources: list[MspResourceItem] = Field(max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        """Everything that could not be stored as evidence or decided is refused here."""
        problems = [*self._people(), *self._refs(), *self._income(), *self._answers()]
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

    def by_ref(self) -> dict[str, P]:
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
            where = ("people", i, "birth_date")
            if person.birth_date > self.application_date:
                yield "birth_after_application", where, "Born after the application date"
            elif self.application_date.year - person.birth_date.year > MAX_AGE:
                yield "birth_too_early", where, f"More than {MAX_AGE} years before the application"
            for code, loc, message in status_problems(person, self.application_date):
                yield code, ("people", i, *loc), message
            yield from self._person(i, person)

    @abstractmethod
    def _person(self, i: int, person: P) -> Iterator[_Problem]:
        """What a kind of application refuses about one person."""

    def _refs(self) -> Iterator[_Problem]:
        people = self.by_ref()
        if self.applicant not in people:
            yield "unknown_ref", ("applicant",), "Not one of the people on the application"
        elif not people[self.applicant].applying:
            yield "not_applying", ("applicant",), "The applicant has to be applying"
        others = [r for r in people if r != self.applicant]
        if self.spouse is None and others:
            message = "Only the applicant and a spouse living with them can be on it"
            yield "not_the_spouse", ("people",), message
        if self.spouse is not None and self.spouse not in others:
            message = "The spouse is someone else on the application"
            yield "unknown_ref", ("spouse",), message
        used: list[tuple[tuple[int | str, ...], str]] = [
            (("income", i, "person"), item.person) for i, item in enumerate(self.income)
        ]
        for i, owned in enumerate(self.resources):
            used += [(("resources", i, "owners", j), r) for j, r in enumerate(owned.owners)]
            if len(set(owned.owners)) != len(owned.owners):
                yield "same_person", ("resources", i, "owners"), "Name each owner once"
        for where, ref in used:
            if ref not in people:
                yield "unknown_ref", where, "Not one of the people on the application"

    def _income(self) -> Iterator[_Problem]:
        return income_problems(self.income)

    def _answers(self) -> Iterator[_Problem]:
        """What a kind of application refuses about its own answers."""
        return iter(())


def income_problems(income: list[MspIncomeItem]) -> Iterator[_Problem]:
    """What can't be made a month's income by the SSI method, or contradicts itself."""
    for i, item in enumerate(income):
        if item.type in NOT_TAKEN:
            message = f"This form doesn't take {NOT_TAKEN[item.type]} yet"
            yield "not_taken_yet", ("income", i, "type"), message
        if item.frequency in (Frequency.DAILY, Frequency.ONE_TIME):
            message = "Enter pay by the day as weekly pay, with the days of a week"
            yield "not_taken_yet", ("income", i, "frequency"), message
        hourly = item.frequency is Frequency.HOURLY
        if hourly != (item.hours_per_week is not None):
            message = "Hourly pay, and only that, needs the hours worked in a week"
            yield "hours_per_week", ("income", i, "hours_per_week"), message
        if item.business_expenses is not None and item.type is not IncomeType.SELF_EMPLOYMENT:
            message = "Only self-employment has business expenses"
            yield "answers_conflict", ("income", i, "business_expenses"), message


class MspApplicationIn(SsiApplicationIn[MspPersonIn]):
    """``extra_help_filed_on``: when the applicant applied for Part D Extra Help, if they did,
    and ``objected_to_msp_application`` whether they objected to its being an application for
    these programs."""

    extra_help_filed_on: IsoDate | None = None
    objected_to_msp_application: StrictBool | None = None

    def _person(self, i: int, person: MspPersonIn) -> Iterator[_Problem]:
        medicare = person.medicare
        if medicare.part_b_immunosuppressive_only and not medicare.part_b:
            at: tuple[int | str, ...] = ("people", i, "medicare", "part_b_immunosuppressive_only")
            yield "answers_conflict", at, "Only someone with Part B has it for drugs alone"
        if medicare.may_buy_part_a_after_work is not None and medicare.part_a != "none":
            at = ("people", i, "medicare", "may_buy_part_a_after_work")
            yield "answers_conflict", at, "Only someone without Part A can buy it"

    def _answers(self) -> Iterator[_Problem]:
        filed = self.extra_help_filed_on
        if filed is not None and filed > self.application_date:
            message = "Extra Help applied for after this application"
            yield "date_after_application", ("extra_help_filed_on",), message
        if self.objected_to_msp_application is not None and filed is None:
            message = "Only someone who applied for Extra Help can object"
            yield "answers_conflict", ("objected_to_msp_application",), message


class ProofIn(_Model):
    """Documents prove what ``person_id`` reported: their income, such as pay stubs or an award
    letter, or the value of their resources, such as a bank statement or a deed (#43)."""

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


class StatusAnswerIn(_Model):
    """What ``person_id`` says about their citizenship or immigration status after filing (#43),
    told to a worker (``self_attested``) or found by one (``caseworker``)."""

    person_id: uuid.UUID
    citizenship_status: ImmigrationStatus
    status_since: IsoDate | None = None
    prior_status: ImmigrationStatus | None = None
    military_connection: StrictBool = False
    source: Literal["self_attested", "caseworker"] = "self_attested"

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        # UTC is never behind Rhode Island, so a local "today" always passes.
        for code, _, message in status_problems(self, datetime.now(UTC).date()):
            raise PydanticCustomError(code, message)
        return self


class DataCheckOut(_Model):
    """What asking an electronic source came to (the asset verification system, or wage data and
    SSA), in counts only (#43): how many people were asked, and how many couldn't be for want of a
    Social Security number. What was found is evidence, read with the decision."""

    asked: int
    without_ssn: int


class ForMonthIn(_Model):
    """``month``: the first day of the month it is for. Without it, the month of application. An
    electronic check for the month that renews someone's period begins their renewal (#365)."""

    month: IsoDate | None = None

    @model_validator(mode="after")
    def _first_day(self) -> Self:
        if self.month is not None and self.month.day != 1:
            raise ValidationError.from_exception_data(
                type(self).__name__,
                [
                    InitErrorDetails(
                        type=PydanticCustomError("first_day", "Must be the first day of a month"),
                        loc=("month",),
                        input=None,
                    )
                ],
                hide_input=True,
            )
        return self


class DecideMspIn(ForMonthIn):
    """``month``: the first day of the month to decide. Without it, the month of application.

    ``received_on``: deciding again a renewal that failed because its form was not sent, the day
    the form or what it asked for was received. It may be decided again if that was within the
    days after the coverage ended (42 CFR 435.916(a)(3)(iii), #45)."""

    received_on: IsoDate | None = None


# -- Answers after filing: docs/architecture/msp-application.md#answers-after-filing ----------

# How the worker knows: what the person said, a document seen, or CMS's Medicare data.
MedicareProof = Literal["self_attested", "document", "cms_data"]
FiguresProof = Literal["self_attested", "document"]


def _refused(model: str, problems: list[_Problem]) -> None:
    if problems:
        raise ValidationError.from_exception_data(
            model,
            [
                InitErrorDetails(type=PydanticCustomError(code, message), loc=loc, input=None)
                for code, loc, message in problems
            ],
            hide_input=True,
        )


class MedicareAnswersIn(_Model):
    """The Medicare answers of one person on the application. Only those given are recorded;
    one left out stays as it is."""

    part_a: Literal["premium_free", "bought", "none"] | None = None
    part_b: StrictBool | None = None
    part_b_immunosuppressive_only: StrictBool | None = None
    may_buy_part_a_after_work: StrictBool | None = None
    proof: MedicareProof

    @model_validator(mode="after")
    def _something(self) -> Self:
        given = [
            self.part_a,
            self.part_b,
            self.part_b_immunosuppressive_only,
            self.may_buy_part_a_after_work,
        ]
        problems: list[_Problem] = []
        if all(answer is None for answer in given):
            problems.append(("nothing_answered", (), "Answer at least one question"))
        if self.part_b is False and self.part_b_immunosuppressive_only:
            at: tuple[int | str, ...] = ("part_b_immunosuppressive_only",)
            problems.append(
                ("answers_conflict", at, "Only someone with Part B has it for drugs alone")
            )
        if self.may_buy_part_a_after_work is not None and self.part_a not in (None, "none"):
            at = ("may_buy_part_a_after_work",)
            problems.append(("answers_conflict", at, "Only someone without Part A can buy it"))
        _refused(type(self).__name__, problems)
        return self


class FiguresIn(_Model):
    """The income and resources of an application filed without them: an Extra Help lead whose
    person stopped at question 3, or didn't give SSA what it asked for. People are named by
    their ``ref`` on the application."""

    income: list[MspIncomeItem] = Field(max_length=MAX_ITEMS)
    resources: list[MspResourceItem] = Field(max_length=MAX_ITEMS)
    proof: FiguresProof

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        problems = list(income_problems(self.income))
        for i, owned in enumerate(self.resources):
            if len(set(owned.owners)) != len(owned.owners):
                problems.append(("same_person", ("resources", i, "owners"), "Name each owner once"))
        _refused(type(self).__name__, problems)
        return self


class MspPersonAnswersOut(_Model):
    """What a decision reads about one person's Medicare, as on record for the application date.
    ``null`` is unanswered: Part B not on record is ``null``, since nothing records its absence."""

    person_id: uuid.UUID
    ref: str
    applying: bool
    part_a: Literal["premium_free", "bought", "none"] | None
    part_b: bool | None
    part_b_immunosuppressive_only: bool | None
    may_buy_part_a_after_work: bool | None


class MspAnswersOut(_Model):
    """``figures_reported``: false only for an application filed without its income and
    resources, until they are recorded."""

    application_id: uuid.UUID
    figures_reported: bool
    people: list[MspPersonAnswersOut]


# -- Reading applications back (#48): the worker's screens -------------------------------------


class SsiApplicationListIn(_Model):
    """How to list applications: a page, newest first, and optional filters. ``decided``: only
    those whose every person applying has a latest decision that passed or failed (``true``), or
    the others (``false``); omitted shows both. ``filed_from``/``filed_to`` bound
    ``application_date``, inclusive."""

    page: Annotated[int, Field(ge=1)] = 1
    page_size: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = 25
    filed_from: IsoDate | None = None
    filed_to: IsoDate | None = None
    # Not StrictBool: this is a query parameter, which arrives as the string "true"/"false".
    decided: bool | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (
            self.filed_from is not None
            and self.filed_to is not None
            and self.filed_from > self.filed_to
        ):
            raise ValidationError.from_exception_data(
                type(self).__name__,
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


class SsiApplicationSummary(_Model):
    """As little as a worker needs to pick the right application out of a list."""

    application_id: uuid.UUID
    application_date: IsoDate
    submitted_at: datetime
    status: ApplicationStatus
    applicant_given_name: Name
    applicant_family_name: Name
    decided: bool


class SsiApplicationPage(_Model):
    applications: list[SsiApplicationSummary]
    page: int
    page_size: int
    total: int


class SsiPersonOut(_Model):
    """Someone on the application, in the order listed: the name to show and whether they apply.
    A spouse who isn't applying is listed, and decided by nobody."""

    person_id: uuid.UUID
    ref: str
    given_name: Name
    family_name: Name
    applying: bool


class SsiApplicationOut(_Model):
    """What the screen to decide a month needs: the dates and who is on it."""

    application_id: uuid.UUID
    application_date: IsoDate
    submitted_at: datetime
    status: ApplicationStatus
    applicant: uuid.UUID
    people: list[SsiPersonOut]


class SsiDeterminationSummary(_Model):
    """One decision about one person and one month, newest first."""

    determination_id: uuid.UUID
    person_id: uuid.UUID
    month: date | None
    created_at: datetime
    outcome: Outcome
    demo: bool
