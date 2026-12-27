"""The contract for recording answers and proof after a SNAP application is filed (#124):
docs/architecture/snap-answers.md.

Each kind of answer has its own typed request. A field that is left out says nothing, and
``None`` means that the answer is not known after all. Neither is ever a "no". Errors point at
the exact field and never repeat what was submitted.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal, Never, Self, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.financial import ExpenseType, Frequency, IncomeType, ResourceType
from app.models.status import ImmigrationStatus
from app.rules.programs.snap.eligibility import Disqualification
from app.rules.programs.snap.household import Arrangement
from app.rules.programs.snap.person import SnapGroup
from app.rules.programs.snap.reported import DisabilityBenefit, ResourceUse
from app.schemas.snap_application import MAX_ITEMS, MAX_PEOPLE, Amount, Hours, IsoDate, Name

# Who or what can prove or contradict something. Never the IRS: what it says is federal tax
# information, and so is that it says something else (IRS Pub 1075).
Proof = Literal[
    "caseworker",
    "document",
    "collateral_contact",
    "fdsh_ssa",
    "fdsh_vlp",
    "work_number",
    "swica",
    "ssa_sves",
    "ui_agency",
    "tanf_agency",
]
PROOFS = frozenset(EvidenceSource(source) for source in get_args(Proof))


class RecordKind(StrEnum):
    """A kind of record, by the name of the request that corrects it. ``NO_REQUEST`` has those
    that have none, and ``MEDICAID_ONLY`` those that only a person's case view shows."""

    IDENTITY = "identity"
    BIRTH_DATE = "birth-date"
    HOME = "home"
    LIVING_SITUATION = "living-situation"
    LIVES_TOGETHER = "lives-together"
    EATS_TOGETHER = "eats-together"
    SSN = "ssn"
    IMMIGRATION_STATUS = "immigration-status"
    IMMIGRATION_HISTORY = "immigration-history"
    STATUS_DECLINED = "status-declined"  # the household chose not to give the status (#126)
    DISABILITY_BENEFITS = "disability-benefits"
    DISQUALIFICATIONS = "disqualifications"
    STUDENT_STATUS = "student-status"
    WORK_STATUS = "work-status"
    RI_WORKS_COVERAGE = "ri-works-coverage"
    HOUSEHOLD = "household"
    ENERGY_ASSISTANCE = "energy-assistance"
    INTERVIEW = "interview"
    RACE_ETHNICITY = "race-ethnicity"  # the applicant's own; no decision reads it
    HEATING_OR_COOLING = "heating-or-cooling"
    RELATIONSHIPS = "relationships"
    INCOME = "income"
    EXPENSES = "expenses"
    RESOURCES = "resources"
    STAY = "stay"
    DISABILITY_FINDING = "disability-finding"
    PREGNANCY = "pregnancy"
    JOB = "job"
    RESOURCE_OWNERSHIP = "resource-ownership"
    MEDICARE = "medicare"
    LEVEL_OF_CARE = "level-of-care"
    ASSET_TRANSFER = "asset-transfer"


# Records no SNAP request or decision reads: shown only in a person's case view (#48).
MEDICAID_ONLY = frozenset(
    {RecordKind.MEDICARE, RecordKind.LEVEL_OF_CARE, RecordKind.ASSET_TRANSFER}
)


class RecordAction(StrEnum):
    ANSWER = "answer"
    VERIFY = "verify"
    CONTRADICT = "contradict"
    RULE_OUT = "rule-out"
    USCIS_CHECK = "uscis-check"


def _not_future(value: date) -> date:
    # UTC is never behind Rhode Island, so a local "today" always passes.
    if value > datetime.now(UTC).date():
        raise PydanticCustomError("date_in_future", "The date cannot be in the future")
    return value


def _first_of_month(value: date) -> date:
    if value.day != 1:
        raise PydanticCustomError("first_of_month", "Give a month by its first day")
    return value


def _share(value: str) -> str:
    if not 0 < Decimal(value) <= 1:
        raise PydanticCustomError("share_range", "A share is more than 0 and at most 1")
    return value


PastDate = Annotated[IsoDate, AfterValidator(_not_future)]
_past_date: TypeAdapter[date] = TypeAdapter(PastDate)


def _since(value: Any) -> Any:
    """A date, or "none": asked, and there is no earlier one. Not a union of the two, which
    would report an error once for each."""
    return value if value == "none" else _past_date.validate_python(value)


Since = Annotated[date | str, BeforeValidator(_since)]
Month = Annotated[PastDate, AfterValidator(_first_of_month)]
Share = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9](\.[0-9]{1,4})?$"),
    AfterValidator(_share),
    Field(examples=["0.5"]),
]
Line = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]


class _Model(BaseModel):
    # hide_input_in_errors: a validation error that reaches a log has no values in it.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def _refuse(code: str, where: tuple[int | str, ...], message: str) -> Never:
    """Refuse a field from a validator of the whole model: ``where`` is kept in the response."""
    error = InitErrorDetails(type=PydanticCustomError(code, message), loc=where, input=None)
    raise ValidationError.from_exception_data("answers", [error], hide_input=True)


def _optional(**limits: Any) -> Any:
    """A field that can be left out, but not sent as ``null``: it can be corrected, never
    cleared. ``model_fields_set`` says whether it was sent."""
    return Field(default=None, **limits)


# -- how an answer is sent ---------------------------------------------------------------------


class AnswerIn[T: _Model](_Model):
    answers: T
    source: Literal["self_attested", Proof] = "self_attested"
    reported_on: PastDate
    verified: StrictBool = False
    version: uuid.UUID | None = None
    # Record an answer without proof beside proved ones, though decisions then wait for it.
    wait_for_proof: StrictBool = False

    @model_validator(mode="after")
    def _proof(self) -> Self:
        if self.verified and self.source == "self_attested":
            _refuse("proof_needed", ("source",), "The household's own word is no proof")
        return self


class ChangeIn[T: _Model](AnswerIn[T]):
    """An answer that can also be about something that changed after the application."""

    changed_on: PastDate | None = None


# -- answers about a person --------------------------------------------------------------------


class BirthDate(_Model):
    birth_date: IsoDate


class AddressAnswer(_Model):
    line1: Line
    line2: Line | None = None
    city: Line
    state: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    zip5: Annotated[str, StringConstraints(pattern=r"^[0-9]{5}$")]


class Home(_Model):
    """``homeless`` covers shelters. A facility is a ``LivingSituation``, without its address."""

    living_arrangement: Literal["private_residence", "homeless"]
    address: AddressAnswer = _optional()


class LivingSituation(_Model):
    """``exempt_facility``: a place whose residents may take part. Never say which kind."""

    arrangement: Arrangement = _optional()
    pays_reasonable_board: StrictBool | None = None
    joins_household: StrictBool | None = None
    place: Literal["home", "institution", "exempt_facility"] | None = None


class Together(_Model):
    together: StrictBool


class Ssn(_Model):
    number: SecretStr = _optional()
    status: Literal["applied", "good_cause", "refused"] = _optional()

    @model_validator(mode="after")
    def _one(self) -> Self:
        if len(self.model_fields_set) != 1:
            _refuse("answers_conflict", ("status",), "Give the number, or else why there is none")
        return self


class ImmigrationStatusAnswer(_Model):
    status: ImmigrationStatus = _optional()
    granted_on: PastDate | None = None
    prior_status: ImmigrationStatus | None = None
    qualifying_quarters: Annotated[int, Field(strict=True, ge=0, le=200)] | None = None
    # A "no" can't be told from the placeholder here. It belongs to ``ImmigrationHistory``.
    military_connection: Literal[True] | None = None


class ImmigrationHistory(_Model):
    """All five, because the fact type has no unknowns."""

    earlier_statuses: list[ImmigrationStatus] = _optional(max_length=MAX_ITEMS)
    qualified_since: Since = _optional()
    groups: list[SnapGroup] = _optional(max_length=MAX_ITEMS)
    military_connection: StrictBool = _optional()
    lawfully_residing_on_august_22_1996: StrictBool = _optional()


class DisabilityBenefits(_Model):
    benefit: DisabilityBenefit


class Disqualifications(_Model):
    disqualifications: list[Disqualification] = Field(max_length=MAX_ITEMS)


class StudentStatus(_Model):
    enrollment: Literal["not_enrolled", "less_than_half_time", "half_time", "full_time"] = (
        _optional()
    )
    level: Literal["secondary", "post_secondary"] | None = None
    work_study: StrictBool | None = None
    on_the_job_training: StrictBool | None = None
    training_program_placement: StrictBool | None = None
    adequate_child_care: StrictBool | None = None


class WorkStatus(_Model):
    """``other_exemption``: any other exemption from the work rules. Never say which."""

    unfit: StrictBool | None = None
    pregnant: StrictBool | None = None
    complying_with_ri_works: StrictBool | None = None
    cares_for_incapacitated: StrictBool | None = None
    unemployment_claim: StrictBool | None = None
    other_exemption: StrictBool | None = None
    weekly_hours: Hours | None = None
    unpaid_hours: Hours | None = None
    program_hours: Hours | None = None
    workfare: StrictBool | None = None
    indian: StrictBool | None = None
    waived_area: StrictBool | None = None
    countable_months: Annotated[list[Month], Field(max_length=MAX_ITEMS)] | None = None
    worked_80_hours_in_30_days: StrictBool | None = None
    lost_regaining_work: StrictBool | None = None
    extension_months: list[Month] = _optional(max_length=MAX_ITEMS)


class Identity(_Model):
    """Nobody is recorded as not being who they say they are. If that is in doubt, the record is
    contradicted."""

    confirmed: Literal[True]


class RiWorks(_Model):
    covered: StrictBool


class StatusDeclined(_Model):
    """The household chose not to give the person's citizenship or immigration status, which it
    does not have to (7 CFR 273.4(b)(2)). A status given after all ends it."""

    declined: Literal[True]


# -- answers about the household and what it receives, pays and owns ---------------------------


class HouseholdAnswers(_Model):
    tanf_funded_service: StrictBool | None = None
    farmworker: StrictBool | None = None
    destitute: StrictBool | None = None
    average_expenses: StrictBool | None = None


class EnergyAssistanceAnswer(_Model):
    received: StrictBool


class InterviewAnswer(_Model):
    """The household's interview for the application, held or missed, and how it was to be held;
    or the household getting in touch after missing one, which takes no ``method``
    (7 CFR 273.2(e)(3), (g)(3); 218-RICR-20-00-1 sections 1.3.4, 1.3.7(B)). Each one is a record
    of its own."""

    outcome: Literal["held", "missed", "contacted"]
    on: PastDate
    method: Literal["telephone", "in_person", "home"] | None = None

    @model_validator(mode="after")
    def _method(self) -> "InterviewAnswer":
        if (self.method is None) is (self.outcome != "contacted"):
            raise ValueError("An interview says how it was held; getting in touch does not")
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


def _races(race: list[Race]) -> list[Race]:
    if len(set(race)) < len(race):
        raise PydanticCustomError("answers_conflict", "Name each race once")
    if "declined" in race and len(race) > 1:
        message = "Someone who chose not to say has no race on record"
        raise PydanticCustomError("answers_conflict", message)
    return race


Races = Annotated[list[Race], Field(min_length=1, max_length=5), AfterValidator(_races)]


class RaceEthnicityAnswer(_Model):
    """The applicant's own, in their own words and only if they want to say (7 CFR 272.6(g)).
    ``None`` takes an answer back."""

    ethnicity: Ethnicity | None = None
    race: Races | None = None


class HeatingOrCoolingAnswer(_Model):
    billed: StrictBool


class RelationshipAnswer(_Model):
    """``parent``: a is the parent of b. ``parental_control``: a has it of b."""

    a: uuid.UUID
    b: uuid.UUID
    kind: Literal["spouse", "parent", "parental_control", "none"]

    @model_validator(mode="after")
    def _two_people(self) -> Self:
        if self.a == self.b:
            _refuse("answers_conflict", ("b",), "Choose two different people")
        return self


class IncomeAnswer(_Model):
    type: IncomeType = _optional()
    amount: Amount = _optional()
    frequency: Frequency = _optional()
    hours_per_week: Hours | None = None
    business_expenses: Amount | None = None
    # Whom a foster care or guardianship payment is for, and only that.
    for_person_id: uuid.UUID | None = None


class ExpenseAnswer(_Model):
    type: ExpenseType = _optional()
    amount: Amount = _optional()
    frequency: Frequency = _optional()
    for_person_id: uuid.UUID | None = None


class OwnerAnswer(_Model):
    person_id: uuid.UUID
    share: Share
    can_access: StrictBool


class ResourceAnswer(_Model):
    type: ResourceType = _optional()
    value: Amount = _optional()
    owed: Amount = _optional()
    owners: list[OwnerAnswer] = _optional(max_length=MAX_PEOPLE)
    # What it is used for, and whether a vehicle is licensed (#183). Which uses go with which kind
    # of resource is the parameter snap.resource_use, so the service checks that.
    use: ResourceUse = _optional()
    licensed: StrictBool = _optional()

    @model_validator(mode="after")
    def _once_each(self) -> Self:
        people = [o.person_id for o in self.owners or []]
        for n, person in enumerate(people):
            if person in people[:n]:
                _refuse("answers_conflict", ("owners", n, "person_id"), "List each owner once")
        return self


# -- an income, a bill or a resource added or ended after filing (#182) -------------------------


class NewIncome(IncomeAnswer):
    """An income not on record: one that began after the application, or one left off it."""

    person_id: uuid.UUID  # who gets it
    type: IncomeType
    amount: Amount
    frequency: Frequency


class NewExpense(ExpenseAnswer):
    paid_by: uuid.UUID
    type: ExpenseType
    amount: Amount
    frequency: Frequency


class NewResource(ResourceAnswer):
    type: ResourceType
    value: Amount
    owners: list[OwnerAnswer] = Field(min_length=1, max_length=MAX_PEOPLE)


class EndIn(_Model):
    """An income, a bill or a resource that stopped. ``ended_on`` is the first day it was no
    longer so. What was on record until then stays as it was, with its proof."""

    version: uuid.UUID
    ended_on: PastDate
    reported_on: PastDate


# -- proof, and what another source says -------------------------------------------------------


class VerifyIn(_Model):
    """There is proof of everything on the record, or that it is not so (``rule-out``)."""

    version: uuid.UUID
    source: Proof
    verified_on: PastDate


class ContradictIn(_Model):
    """Which source says something else, and never what it says."""

    version: uuid.UUID
    contradicted_by: Proof
    found_on: PastDate


class UscisCheckIn(_Model):
    version: uuid.UUID
    sent_on: PastDate


# -- what is on record -------------------------------------------------------------------------


class RecordOut(_Model):
    """``record_id`` is the ``fact_id`` of a determination and stays the same when the record is
    corrected. ``version`` does not."""

    record_id: uuid.UUID
    version: uuid.UUID
    kind: RecordKind
    person_id: uuid.UUID | None
    answers: dict[str, Any]
    source: EvidenceSource
    reported_on: date | None
    verification: VerificationStatus
    without_proof: list[str]  # answers on a verified record that nobody had to prove
    proved: list[str]  # answers on a record that is not verified yet that are proved already
    contradicted_by: EvidenceSource | None
    contradicted_on: date | None
    valid_from: date
    valid_to: date | None
    counts: bool  # whether a decision on this application reads it
    actions: list[RecordAction]


class RecordsOut(_Model):
    """The records a request touched, as they are now."""

    records: list[RecordOut]


class ProvedOut(_Model):
    """An answer that is proved on a record that is not verified as a whole."""

    answer: str
    source: EvidenceSource
    seen_on: date | None


class VersionOut(_Model):
    """A record as it was on file from ``recorded_at`` until ``superseded_at``."""

    version: uuid.UUID
    answers: dict[str, Any]
    source: EvidenceSource
    reported_on: date | None
    verification: VerificationStatus
    without_proof: list[str]
    proved: list[ProvedOut]
    contradicted_by: EvidenceSource | None
    contradicted_on: date | None
    valid_from: date
    valid_to: date | None
    recorded_at: datetime
    recorded_by: str | None  # an actor id, never a name
    superseded_at: datetime | None  # None: it is what is on record now
    # The last version of a record that turned out not to be so. ``source`` and ``reported_on``
    # are those of what shows that, and it was never believed itself.
    ruled_out: bool


class RecordHistoryOut(_Model):
    record_id: uuid.UUID
    # The same for records that follow each other, because something changed on a date.
    series_id: uuid.UUID
    kind: RecordKind
    person_id: uuid.UUID | None
    on_record: bool  # False: ruled out or taken back
    versions: list[VersionOut]  # oldest first


class HistoryOut(_Model):
    records: list[RecordHistoryOut]


class OnRecordOut(RecordsOut):
    """Everything on record, and the latest decision that was made from it, if any."""

    latest_determination_id: uuid.UUID | None


# -- someone who joined after the application ---------------------------------------------------


class JoinedIn(_Model):
    """Someone who joined the household after it applied: born, or moved in (#182). What every
    member is asked is then recorded about them as for anyone else, from ``since`` on.

    Someone already on record, such as from another household's application, is named by
    ``person_id``, and what is on record about them stays. Anyone else is described by the five
    answers the application asks of everyone."""

    person_id: uuid.UUID | None = None
    given_name: Name | None = None
    family_name: Name | None = None
    birth_date: IsoDate | None = None
    citizenship_status: ImmigrationStatus | Literal["declined"] | None = None
    disabled: StrictBool | None = None
    # Whether they buy and prepare food with the applicant. They live with them.
    eats_together: StrictBool
    since: PastDate  # the day they joined, after the application date
    reported_on: PastDate  # when the household told the agency

    @model_validator(mode="after")
    def _dates(self) -> Self:
        about = ("given_name", "family_name", "birth_date", "citizenship_status", "disabled")
        given = [name for name in about if getattr(self, name) is not None]
        if self.person_id is not None and given:
            _refuse("answers_conflict", (given[0],), "Someone on record is named by person_id")
        if self.person_id is None:
            for name in about:
                if getattr(self, name) is None:
                    _refuse("missing", (name,), "Field required")
        if self.birth_date is not None and self.birth_date > self.since:
            _refuse("born_after_joining", ("since",), "Nobody joins before they are born")
        if self.reported_on < self.since:
            _refuse("reported_before_joining", ("reported_on",), "Report it once it is so")
        return self


class JoinedOut(_Model):
    person_id: uuid.UUID
    given_name: str | None
    family_name: str | None
    birth_date: date | None
    since: date
    reported_on: date


class JoinedListOut(_Model):
    joined: list[JoinedOut]


class JoinedIdOut(_Model):
    person_id: uuid.UUID  # ask about them with the requests for any person
