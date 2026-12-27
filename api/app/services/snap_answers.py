"""Record answers and proof after a SNAP application is filed (#124):
docs/architecture/snap-answers.md.

Everything is written through the evidence services: an answer about the application date
corrects what is on record or is recorded anew, and something that changed afterwards is a
change. Callers own the transaction. ``alone`` runs the work while nobody else records or
decides the same application.
"""

import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, current_context
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceBase, EvidenceSource, VerificationStatus
from app.facts import REGISTRY
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import (
    BENEFICIARY_EXPENSE_TYPES,
    SHELTER_EXPENSE_TYPES,
    ExpenseType,
    Frequency,
    IncomeType,
    ResourceOwnership,
    ResourceType,
    ResourceValuation,
)
from app.models.household import (
    INVERSE,
    LivingArrangement,
    LivingGroup,
    MealGroup,
    ParentalControl,
    RelationshipCategory,
    RelationshipType,
    ResidenceType,
)
from app.models.person import IdentifierType, PersonIdentifier
from app.models.status import CITIZEN_STATUSES, ImmigrationStatus, ImmigrationStatusFact
from app.rules import ACCEPTED
from app.rules.programs.snap.reported import DisabilityBenefit
from app.schemas.snap_answers import (
    AnswerIn,
    BirthDate,
    ChangeIn,
    ContradictIn,
    DisabilityBenefits,
    Disqualifications,
    EndIn,
    ExpenseAnswer,
    Home,
    HouseholdAnswers,
    ImmigrationStatusAnswer,
    IncomeAnswer,
    InterviewAnswer,
    LivingSituation,
    NewExpense,
    NewIncome,
    NewResource,
    RaceEthnicityAnswer,
    RecordAction,
    RecordKind,
    RelationshipAnswer,
    ResourceAnswer,
    Ssn,
    StudentStatus,
    Together,
    UscisCheckIn,
    VerifyIn,
    WorkStatus,
)
from app.schemas.snap_application import MAX_AGE
from app.services.audit import default_audit_log
from app.services.determinations import conclusions
from app.services.evidence import EvidenceRepository, Provenance, SameTransactionError
from app.services.facts import PersonFactService, current_attributes
from app.services.financial import FinancialError
from app.services.household import AddressIn, GraphError
from app.services.identifiers import IdentifierValidationError
from app.services.person import DuplicateIdentifierError
from app.services.snap_applications import (
    PARENT_TYPES,
    ApplicationNotFoundError,
    SnapApplicationService,
)
from app.services.snap_joined import joined, people_on
from app.services.snap_records import (
    FACT_TYPES,
    NOT_ASKED,
    Proof,
    Record,
    SnapRecords,
    already_proved,
    also_given,
    contradicted,
    ownership,
    ruled_out,
    without,
)
from app.services.snap_resource_use import RESOURCE_USE, use_fits

log = get_logger(__name__)

USE = ("use", "licensed")  # what a resource is used for (#183)
NO_ATTRIBUTES: dict[str, Any] = {
    "attributes_type": None,
    "attributes_version": None,
    "attributes": {},
}

K = RecordKind
Where = tuple[str | int, ...]
TRIES, WAIT_SECONDS = 20, 0.1

# Answers that a decision takes on the household's word. The others have to be proved, or the
# record they are on does.
NO_PROOF_NEEDED: dict[RecordKind, frozenset[str]] = {
    K.STUDENT_STATUS: frozenset(StudentStatus.model_fields),
    K.HOUSEHOLD: frozenset(HouseholdAnswers.model_fields),
    K.LIVING_SITUATION: frozenset(LivingSituation.model_fields),
    K.WORK_STATUS: frozenset(WorkStatus.model_fields)
    - {
        *("unfit", "weekly_hours", "unpaid_hours", "program_hours", "workfare"),
        "worked_80_hours_in_30_days",
    },
    K.EXPENSES: frozenset({"for_person_id"}),
}
# Their answers are about one thing, so one that is different has to be proved with the others.
ONE_FACT = frozenset({K.HOME, K.INCOME, K.EXPENSES, K.RESOURCES})

# An answer that claims nothing has nothing to prove, unless it is all that the record is about.
NOTHING_TO_PROVE: tuple[Any, ...] = (None, False, [], "0", "none")
# Answers that decisions ask for by another name (``FACTS``).
ASKED_AS = {
    "weekly_hours": "weekly_work_hours",
    "unpaid_hours": "unpaid_work_hours",
    "program_hours": "work_program_hours",
    "status": "immigration_status",
    "prior_status": "earlier_statuses",
    "granted_on": "qualified_since",
    "qualifying_quarters": "work_quarters",
}


class NotFoundError(LookupError):
    """Not an application, or a person or record that is not about it. Never says which."""


class AnswerError(Exception):
    """Refused, and nothing may be saved. ``conflict``: because of what is on record (409)."""

    def __init__(self, code: str, where: Where, message: str, *, conflict: bool = False) -> None:
        self.code, self.where, self.conflict = code, where, conflict
        super().__init__(message)


class TooManyNumbersError(AnswerError):
    """This user gave too many Social Security numbers lately (429): see ``SSN_ANSWERED``."""

    def __init__(self, retry_after: int) -> None:
        message = "Too many Social Security numbers given lately. Try again later"
        super().__init__("too_many_numbers", _answer("number"), message)
        self.retry_after = retry_after


# The audit event of a number given as an answer: an identifier search (it is compared with
# every record, and a refusal shows it is on someone's), marked so that these can be counted.
SSN_ANSWERED = [f"value:{IdentifierType.SSN.value}", "answer"]


def _answer(*where: str | int) -> Where:
    return ("body", "answers", *where)


def _record_changed() -> AnswerError:
    message = "This is not what is on record any more. Read it again"
    return AnswerError("record_changed", ("body", "version"), message, conflict=True)


def _proof_needed(where: Where, message: str) -> AnswerError:
    return AnswerError("proof_needed", where, message)


def _start(row: EvidenceBase) -> date:
    start: date | None = row.valid_period.lower
    assert start is not None  # noqa: S101 (a check constraint)
    return start


@dataclass(frozen=True)
class Touched:
    """The records a request touched as they are now, and every row that they come from."""

    records: list[Record]
    rows: list[Base]


def alone[T](
    session: Session, application_id: uuid.UUID, work: Callable[["SnapAnswerService"], T]
) -> T:
    """Run ``work`` while nobody else records or decides this application.

    The lock is the one ``SnapDeterminationService.determine`` takes. Recorded time is when a
    transaction began, so waiting inside one would not do: what the other recorded meanwhile
    would be later than "now". Each try is therefore a transaction of its own."""
    lock = func.hashtextextended(str(application_id), 0)
    for _ in range(TRIES):
        if session.scalar(select(func.pg_try_advisory_xact_lock(lock))):
            try:
                return work(SnapAnswerService(session, application_id))
            except SameTransactionError:
                pass  # someone recorded it between the start of this transaction and the lock
        session.rollback()
        time.sleep(WAIT_SECONDS)
    message = "Someone is recording or deciding this application right now. Try again"
    raise AnswerError("being_changed", ("path", "application_id"), message, conflict=True)


class SnapAnswerService:
    """Raises ``NotFoundError`` or ``AnswerError``. The caller must then roll back."""

    def __init__(self, session: Session, application_id: uuid.UUID) -> None:
        self.session = session
        self.evidence = SnapApplicationService(session)
        try:
            self.application, listed = self.evidence.get(application_id)
        except ApplicationNotFoundError:
            raise NotFoundError from None
        self.applied = self.application.application_date
        self.applicant = self.application.applicant_person_id
        # Everyone who ever joined can be answered about, from the day they joined (#182).
        self.people = people_on(session, self.application, listed)
        self.joined = {j.person_id: j.since for j in joined(session, application_id)}
        if any(self.evidence.people.resolve(p).id != p for p in self.people):
            message = "The record of a person on it was merged into another"
            where = ("path", "application_id")
            raise AnswerError("person_merged", where, message, conflict=True)
        self.records = SnapRecords(session, self.application, self.people)
        self.facts = self.records.facts.facts

    # -- finding ------------------------------------------------------------------------

    def _known(self, person: uuid.UUID) -> uuid.UUID:
        if person not in self.people:
            raise NotFoundError
        return person

    def number_of(self, person: uuid.UUID, on: date) -> PersonIdentifier | None:
        """Their Social Security number on record on that day, for asking an electronic source."""
        numbers = self.evidence.people.identifiers.as_of(
            on, where=(PersonIdentifier.person_id == person,), id_type=IdentifierType.SSN
        )
        return numbers[0] if numbers else None

    def _first(self, person: uuid.UUID | None = None) -> date:
        """The first day the application is about someone: the day they joined if they joined
        later (#182), or else the application date."""
        return self.joined.get(person, self.applied) if person else self.applied

    def _of(self, kind: RecordKind, person: uuid.UUID | None, day: date) -> Record | None:
        """Their record of this kind on ``day``, if there is one."""
        return next(
            (r for r in self.records.on(day) if r.kind is kind and r.person_id == person), None
        )

    def _by_id(self, record_id: uuid.UUID, kind: RecordKind | None = None) -> Record:
        """The record as it is on the application date or, if it begins later, on its first
        day."""
        days = [self.applied]
        if (start := self.records.starts(record_id)) is not None and start > self.applied:
            days.append(start)
        for day in days:
            for record in self.records.on(day):
                if record.id == record_id and kind in (None, record.kind):
                    return record
        raise NotFoundError

    def _touched(self, *rows: EvidenceBase, day: date | None = None) -> Touched:
        """The records of these rows, as they are now."""
        ids = {row.fact_id for row in rows}
        # Without a day, each as it is from the day it starts, never before the application.
        days = [day] if day else sorted({max(self.applied, _start(row)) for row in rows})
        found = list({r.id: r for d in days for r in self.records.on(d) if r.id in ids}.values())
        log.info("snap_answers_recorded", application_id=str(self.application.id))
        return Touched(found, [row for r in found for row in r.rows])

    # -- what a new version says about proof --------------------------------------------

    def _provenance(
        self,
        record: Record | None,
        body: AnswerIn[Any],
        now: Mapping[str, Any],
        sent: Mapping[str, Any],
    ) -> Provenance | None:
        """Where a record comes from and whether it is verified once ``sent`` is added to
        ``now``, or None if nothing would change.

        A record has one verification status, and decisions go by that. So it is verified when
        every answer that has to be proved is, and it says by name which answers are not proved
        or, until it is verified, which are already, by what and when. What a household has
        proved is never lost because it says something more, and what it only said never passes
        for proved. The cases are in docs/architecture/snap-answers.md."""
        changed = {name for name, value in sent.items() if now.get(name) != value}
        if not changed and all(value is None for value in sent.values()):
            raise AnswerError("nothing_answered", _answer(), "Nothing here is an answer")
        replaces = record is not None and any(now.get(name) is not None for name in changed)
        if record and replaces and body.version != record.version:
            raise _record_changed()
        if not changed and not body.verified:
            return None

        answers = {name: value for name, value in {**now, **sent}.items() if value is not None}
        before = record.proved if record else {}
        proved = {n: proof for n, proof in before.items() if n in answers and n not in changed}
        shown = [name for name in sent if name in answers] if body.verified else []
        proved |= dict.fromkeys(shown, Proof(EvidenceSource(body.source), body.reported_on))
        said = Provenance(EvidenceSource(body.source), reported_on=body.reported_on)
        held = record is not None and self._held(record, answers.keys() - proved.keys(), changed)
        if record and (held or body.verified):  # the rest is still what was said before
            row = record.row
            said = Provenance(
                row.source, row.verification_status, row.reported_by_person_id, row.reported_on
            )
        if record and held:
            if not changed and proved == before:
                return None
            return replace(said, change_reason=already_proved(record.reason, proved))

        to_prove = self._to_prove(record.kind if record else None, answers)
        if proved and to_prove <= proved.keys():
            newest = max(proved.values(), key=lambda proof: proof.seen_on or date.min)
            proof = proved[shown[0]] if shown else newest
            return Provenance(
                proof.source,
                VerificationStatus.VERIFIED,
                record.row.reported_by_person_id if record else None,
                proof.seen_on,
                without(answers.keys() - proved.keys()),
            )
        if record and record.accepted and to_prove & proved.keys() and record.kind not in ONE_FACT:
            self._may_wait(record, body, to_prove - proved.keys())
        return replace(
            said,
            verification_status=VerificationStatus.UNVERIFIED,
            change_reason=already_proved(None, proved),
        )

    @staticmethod
    def _held(record: Record, unproved: set[str], changed: set[str]) -> bool:
        """Whether a contradiction, or a check by USCIS, is still open. All answers have to be
        proved to settle the first. The second is about the status."""
        if record.checking and record.kind is K.IMMIGRATION_STATUS:
            return "status" in unproved - changed
        return (record.discrepant or record.checking) and bool(unproved)

    @staticmethod
    def _to_prove(kind: RecordKind | None, answers: Mapping[str, Any]) -> set[str]:
        """The answers without whose proof a record is not verified."""
        free = NO_PROOF_NEEDED.get(kind, frozenset()) if kind else frozenset()
        claims = {
            name
            for name, value in answers.items()
            if kind in ONE_FACT or value not in NOTHING_TO_PROVE
        }
        return claims - free

    def _may_wait(self, record: Record, body: AnswerIn[Any], unproved: set[str]) -> None:
        """Whether a verified record may wait for the proof of one more answer. Decisions then
        wait for it as well, so it has to be worth it: the last decision asked for the answer
        although it knew the record as it is, so the proof on it was not enough. Or the worker
        chooses it."""
        if body.wait_for_proof or self._asked_for(record, unproved):
            return
        message = (
            "Other answers on this record are proved. Send this one with what shows it, or choose "
            "to record it now and wait for its proof"
        )
        raise AnswerError("proof_on_record", _answer(min(unproved)), message, conflict=True)

    def _asked_for(self, record: Record, names: set[str]) -> bool:
        latest = self.records.latest_determination()
        if latest is None:
            return False
        decision = self.session.get_one(Determination, latest)
        if decision.evidence_as_of not in record.row.recorded_period:
            return False  # it did not know this version, and what was added may be enough
        needed = conclusions(decision).get("facts_needed", [])
        facts = {ASKED_AS.get(name, name) for name in names}
        return any(f["fact"] in facts and f["person"] == str(record.person_id) for f in needed)

    def _day(
        self, body: AnswerIn[Any], person: uuid.UUID | None = None, begins: date | None = None
    ) -> date:
        """The day an answer is for: from the first day the application is about ``person``,
        or the first day of a record that ``begins`` later, or from the day it changed after
        that."""
        first = max(self._first(person), begins or self.applied)
        changed_on = body.changed_on if isinstance(body, ChangeIn) else None
        if changed_on is None:
            return first
        if changed_on <= first:
            message = (
                f"It was so from {first} already, so leave this date out"
                if first != self.applied
                else "It was so when the household applied already, so leave this date out"
            )
            raise AnswerError("change_not_after_application", ("body", "changed_on"), message)
        return changed_on

    def _store[T: EvidenceBase](
        self,
        repository: EvidenceRepository[T],
        row: EvidenceBase | None,
        day: date,
        provenance: Provenance,
        columns: Mapping[str, Any],
        identity: Mapping[str, Any],
    ) -> T:
        """Record it, or correct ``row``, or change it from ``day`` on."""
        if row is None:
            model = cast(Any, repository.model)
            following = self.session.scalar(
                select(func.min(func.lower(model.valid_period)))
                .filter_by(**identity)
                .where(func.upper_inf(model.recorded_period), func.lower(model.valid_period) > day)
            )
            return repository.record(provenance, day, following, **identity, **columns)
        if day in (self._first(identity.get("person_id")), row.valid_period.lower):
            return repository.correct(row.fact_id, provenance, **columns)
        return repository.change(row.lineage_id, day, provenance, **columns)

    # -- registered facts ---------------------------------------------------------------

    def fact(self, kind: RecordKind, person: uuid.UUID | None, body: AnswerIn[Any]) -> Touched:
        """Any answer held in a registered fact, merged with the others on the same record."""
        about = self._known(person) if person else self.applicant
        day = self._day(body, about)
        record = self._of(kind, person, day)
        if kind is K.SSN and record is not None and record.answers["on_file"]:
            where = _answer("status")
            raise AnswerError("answers_conflict", where, "A Social Security number is on record")
        status = self._of(K.IMMIGRATION_STATUS, about, day) if kind is K.STATUS_DECLINED else None
        if status is not None and status.accepted:
            where = _answer("declined")
            message = "A verified status is on record, so there is nothing left to decline"
            raise AnswerError("answers_conflict", where, message)
        sent = body.answers.model_dump(mode="json", exclude_unset=True)
        before = current_attributes(cast(PersonFact, record.row)) if record else {}
        now = {k: v for k, v in (record.answers if record else {}).items() if k != "on_file"}
        self._fits(kind, sent, now)
        provenance = self._provenance(record, body, now, sent)
        if provenance is None:
            assert record is not None  # noqa: S101 (there is something that does not change)
            return self._touched(record.row, day=day)
        attributes = before | sent
        if attributes.get("qualified_since") == "none":
            attributes["qualified_since"] = None
        self._complete(kind, attributes)
        said = now | sent
        given = [name for name, value in NOT_ASKED.items() if said.get(name) == value]
        row = self._fact_row(kind, about, record, day, provenance, attributes, given)
        return self._touched(row, day=day)

    def _fact_row(
        self,
        kind: RecordKind,
        person: uuid.UUID,
        record: Record | None,
        day: date,
        provenance: Provenance,
        attributes: dict[str, Any],
        given: Iterable[str] = (),
    ) -> PersonFact:
        fact_type, clean = REGISTRY.validate(FACT_TYPES[kind], attributes)
        reason = also_given(provenance.change_reason, given)
        provenance = replace(provenance, change_reason=reason)
        return self._store(
            self.facts,
            record.row if record else None,
            day,
            provenance,
            {"fact_type_version": fact_type.version, "attributes": clean},
            {"person_id": person, "fact_type_code": fact_type.code},
        )

    @staticmethod
    def _fits(kind: RecordKind, sent: dict[str, Any], now: Mapping[str, Any]) -> None:
        """What a fact type can only refuse as a whole, said about the field that is wrong. Adds
        to ``sent`` what follows from it."""
        if kind is K.STUDENT_STATUS:
            enrollment = sent.get("enrollment", now.get("enrollment"))
            if enrollment is None:
                message = "Say first whether they are enrolled"
                raise AnswerError("answer_needed", _answer("enrollment"), message)
            enrolled = enrollment != "not_enrolled"
            if not enrolled and sent.setdefault("level", None) is not None:
                message = "Someone who is not enrolled has no level of school"
                raise AnswerError("answers_conflict", _answer("level"), message)
            if enrolled and sent.get("level", now.get("level")) is None:
                message = "Say what level of school they are enrolled in"
                raise AnswerError("answer_needed", _answer("level"), message)
        lost = sent.get("lost_regaining_work") and not now.get("lost_regaining_work")
        if kind is K.WORK_STATUS and lost and "extension_months" not in sent:
            message = "Say which months were extended already, or give an empty list"
            raise AnswerError("answer_needed", _answer("extension_months"), message)

    @staticmethod
    def _complete(kind: RecordKind, attributes: Mapping[str, Any]) -> None:
        model = REGISTRY.get(FACT_TYPES[kind]).model
        for name, field in model.model_fields.items():
            if field.is_required() and name not in attributes:
                message = "This has to be answered too before anything here can be recorded"
                raise AnswerError("answer_needed", _answer(name), message)

    def interview(self, body: AnswerIn[InterviewAnswer]) -> Touched:
        """An interview of the household for this application, held or missed (#45). Each one is
        a record of its own about the applicant, belonging to the application from the day it was
        filed; ``on`` is its own day. ``version`` corrects one recorded wrong. It is the worker's
        own record, so it takes no proof (7 CFR 273.2(e); 218-RICR-20-00-1 section 1.3.4)."""
        if body.verified or body.source != "self_attested":
            message = "An interview is the worker's own record, so it takes no proof"
            raise AnswerError("answers_conflict", ("body", "source"), message)
        held = body.answers
        if held.on < self.applied:
            message = "An interview for this application is held on or after the day it was filed"
            raise AnswerError("invalid_date", _answer("on"), message)
        attributes = {
            "application_id": str(self.application.id),
            "outcome": held.outcome,
            "on": held.on.isoformat(),
            "method": held.method,
        }
        provenance = Provenance(
            EvidenceSource.CASEWORKER,
            VerificationStatus.VERIFIED,
            reported_on=body.reported_on,
        )
        records = PersonFactService(self.session)
        if body.version is None:
            code = FACT_TYPES[K.INTERVIEW]
            row = records.record(self.applicant, code, attributes, provenance, self.applied)
            return self._touched(row)
        found = self.session.get(PersonFact, body.version)
        if found is None or found.recorded_period.upper is not None:
            raise _record_changed()
        if found.fact_type_code != FACT_TYPES[K.INTERVIEW]:
            raise _record_changed()
        if found.attributes["application_id"] != str(self.application.id):
            raise _record_changed()
        row = records.correct(found.fact_id, attributes, provenance)
        return self._touched(row)

    def race_ethnicity(self, body: AnswerIn[RaceEthnicityAnswer]) -> Touched:
        """What the applicant says of their own race and ethnicity, added, corrected or taken
        back (7 CFR 272.6(g)). Their word is all there is to it, so nothing proves it, and no
        decision reads it."""
        if body.verified or body.source != "self_attested":
            message = "Only the applicant can say, so it takes no proof"
            raise AnswerError("answers_conflict", ("body", "source"), message)
        kind = K.RACE_ETHNICITY
        record = self._of(kind, None, self.applied)
        now = record.answers if record else {}
        sent = body.answers.model_dump(mode="json", exclude_unset=True)
        changed = {name for name, value in sent.items() if now.get(name) != value}
        if not changed:
            if record is None or not sent:
                raise AnswerError("nothing_answered", _answer(), "Nothing here is an answer")
            return self._touched(record.row)
        replaces = any(now.get(name) is not None for name in changed)
        if record and replaces and body.version != record.version:
            raise _record_changed()
        said = Provenance(
            EvidenceSource.SELF_ATTESTED,
            VerificationStatus.NOT_REQUIRED,
            reported_on=body.reported_on,
        )
        row = self._fact_row(kind, self.applicant, record, self.applied, said, {**now, **sent})
        return self._touched(row)

    def disability_benefit(self, person: uuid.UUID, body: AnswerIn[DisabilityBenefits]) -> Touched:
        """Someone can receive several, each with a record of its own."""
        kind, benefit = K.DISABILITY_BENEFITS, body.answers.benefit
        first = self._first(self._known(person))
        known = [r for r in self.records.on(first) if r.kind is kind and r.person_id == person]
        by_benefit = {r.answers["benefit"]: r for r in known}
        if benefit is DisabilityBenefit.NONE and by_benefit.keys() - {benefit}:
            message = "A benefit is on record. Rule it out first"
            raise AnswerError("answers_conflict", _answer("benefit"), message)
        # The first one takes the place of "none".
        record = by_benefit.get(benefit) or by_benefit.get(DisabilityBenefit.NONE)
        sent = {"benefit": benefit.value}
        provenance = self._provenance(record, body, record.answers if record else {}, sent)
        if provenance is None:
            assert record is not None  # noqa: S101
            return self._touched(record.row)
        return self._touched(self._fact_row(kind, person, record, first, provenance, sent))

    def disqualifications(self, person: uuid.UUID, body: AnswerIn[Disqualifications]) -> Touched:
        """A match is only a lead: it is recorded as pending, and bars nobody until it is
        verified (7 CFR 273.2(f)(11); #142)."""
        kind, where = K.DISQUALIFICATIONS, _answer("disqualifications")
        first = self._first(self._known(person))
        record = self._of(kind, person, first)
        sent = sorted({d.value for d in body.answers.disqualifications})
        before = sorted(record.answers["disqualifications"]) if record else []
        new, gone = set(sent) - set(before), set(before) - set(sent)
        if record and before and (new or gone) and body.version != record.version:
            raise _record_changed()
        if gone and not body.verified:
            raise _proof_needed(where, "Say what shows that a match on record is wrong")
        certain = bool(before) and record is not None and record.accepted
        if new and body.verified and not certain:
            message = "Record the match first, and verify it once it is confirmed"
            raise AnswerError("verify_separately", where, message)
        if new and certain and not body.verified:
            message = "Another one is verified. Record this one once it is verified as well"
            raise _proof_needed(where, message)
        answers = {"disqualifications": sent}
        provenance = self._provenance(
            record if sent == before or body.verified else None,
            body,
            {"disqualifications": before if record else None},
            answers,
        )
        if new and not body.verified:
            provenance = Provenance(
                EvidenceSource(body.source),
                VerificationStatus.PENDING,
                reported_on=body.reported_on,
            )
            if record and before and record.discrepant:  # what contradicts the others stays open
                row = record.row
                provenance = Provenance(
                    row.source, row.verification_status, None, row.reported_on, row.change_reason
                )
        if provenance is None:
            assert record is not None  # noqa: S101
            return self._touched(record.row)
        return self._touched(self._fact_row(kind, person, record, first, provenance, answers))

    # -- people -------------------------------------------------------------------------

    def birth_date(self, person: uuid.UUID, body: AnswerIn[BirthDate]) -> Touched:
        born, where = body.answers.birth_date, _answer("birth_date")
        first = self._first(self._known(person))
        if born > first:
            message = (
                "Born after they joined"
                if first != self.applied
                else "Born after the application date"
            )
            raise AnswerError("birth_after_application", where, message)
        if first.year - born.year > MAX_AGE:
            message = f"More than {MAX_AGE} years before the application"
            raise AnswerError("birth_too_early", where, message)
        record = self._of(K.BIRTH_DATE, person, first)
        if record is None:
            raise NotFoundError
        sent = {"birth_date": born.isoformat()}
        provenance = self._provenance(record, body, record.answers, sent)
        row = record.row
        if provenance is not None:
            row = self.evidence.people.demographics.correct(
                record.id, provenance, date_of_birth=born
            )
        return self._touched(row)

    def home(self, person: uuid.UUID, body: ChangeIn[Home]) -> Touched:
        graph, day = self.evidence.graph, self._day(body, self._known(person))
        record = self._of(K.HOME, self._known(person), day)
        row: Any = record.row if record else None
        arrangement = LivingArrangement(body.answers.living_arrangement)
        given = body.answers.address if "address" in body.answers.model_fields_set else None
        address = None
        if arrangement is LivingArrangement.HOMELESS:
            if given is not None:
                message = "Someone homeless has no home address"
                raise AnswerError("answers_conflict", _answer("address"), message)
        elif given is not None:
            try:
                where = AddressIn(given.line1, given.city, given.state, given.zip5, given.line2)
                address = graph.address(where).id
            except GraphError as exc:
                raise AnswerError("answers_conflict", _answer("address"), str(exc)) from exc
        elif record and record.answers["address"]:
            address = row.address_id
        else:
            message = "Give the address of the home"
            raise AnswerError("answer_needed", _answer("address"), message)
        columns = {"living_arrangement": arrangement, "address_id": address}
        now = {
            "living_arrangement": row.living_arrangement if row else None,
            "address": row.address_id if row else None,
        }
        sent = {"living_arrangement": arrangement, "address": address}
        provenance = self._provenance(record, body, now, sent)
        if provenance is not None:
            identity = {"person_id": person, "residence_type": ResidenceType.HOME}
            row = self._store(graph.residences, row, day, provenance, columns, identity)
        return self._touched(row, day=day)

    def lives_together(self, person: uuid.UUID, body: ChangeIn[Together]) -> Touched:
        graph, together = self.evidence.graph, body.answers.together
        if self._known(person) == self.applicant and not together:
            message = "The applicant lives in their own home"
            raise AnswerError("answers_conflict", _answer("together"), message)
        return self._join(K.LIVES_TOGETHER, graph.living_members, LivingGroup, person, body)

    def eats_together(self, person: uuid.UUID, body: ChangeIn[Together]) -> Touched:
        record = self._of(K.EATS_TOGETHER, self._known(person), self._day(body, person))
        alone = record is None or not record.answers["together"]
        if person == self.applicant and body.answers.together and alone:
            message = "Say this of the people who eat with the applicant"
            raise AnswerError("answers_conflict", _answer("together"), message)
        graph = self.evidence.graph
        return self._join(K.EATS_TOGETHER, graph.meal_members, MealGroup, person, body)

    def _join(
        self,
        kind: RecordKind,
        members: EvidenceRepository[Any],
        group: type[LivingGroup] | type[MealGroup],
        person: uuid.UUID,
        body: ChangeIn[Together],
    ) -> Touched:
        """Put someone in the applicant's group, or else in one of their own."""
        column = "living_group_id" if group is LivingGroup else "meal_group_id"
        day = self._day(body, self._known(person))  # someone can join or leave later (#182)
        record = self._of(kind, person, day)
        now = {"together": record.answers["together"]} if record else {}
        provenance = self._provenance(record, body, now, {"together": body.answers.together})
        if provenance is None:
            assert record is not None  # noqa: S101
            return self._touched(record.row, day=day)
        target = getattr(record.row, column) if record else None
        if record is None or now["together"] is not body.answers.together:
            mine = self._of(kind, self.applicant, day)
            target = getattr(mine.row, column) if mine and body.answers.together else None
            if target is None:
                new = group()
                self.session.add(new)
                self.session.flush()
                target = new.id
                if body.answers.together and person != self.applicant:
                    members.record(
                        provenance,
                        day,
                        person_id=self.applicant,
                        **{column: cast(Any, target)},
                    )
        row = self._store(
            members,
            record.row if record else None,
            day,
            provenance,
            {column: target},
            {"person_id": person},
        )
        return self._touched(row, day=day)

    def ssn(self, person: uuid.UUID, body: AnswerIn[Ssn]) -> Touched:
        """The number itself, or why there is none. Only ``PersonService`` handles a number."""
        if "number" not in body.answers.model_fields_set:
            return self.fact(K.SSN, person, body)
        people, number = self.evidence.people, body.answers.number.get_secret_value()
        self._may_give_a_number(person)
        first = self._first(self._known(person))
        record = self._of(K.SSN, person, first)
        known = record.row if record and record.answers["on_file"] else None
        try:
            # Compared by the blind index. What is on record is never decrypted here.
            same = known is not None and people.is_value(cast(PersonIdentifier, known), number)
            # "on file" stands for the number on record in what is compared, never the number.
            provenance = self._provenance(
                record if known else None,
                body,
                {"number": "on file"} if known else {},
                {"number": "on file" if same else "another"},
            )
            if provenance is None:
                assert known is not None  # noqa: S101
                return self._touched(known)
            row = (
                people.correct_identifier(cast(PersonIdentifier, known), number, provenance)
                if known
                else people.add_identifier(person, IdentifierType.SSN, number, provenance, first)
            )
        except IdentifierValidationError:
            message = "Not a Social Security number that could have been issued"
            raise AnswerError("ssn_invalid", _answer("number"), message) from None
        except DuplicateIdentifierError:
            self.session.rollback()
            # This shows that the number is on record, as the search recorded above does.
            message = "The number is on record for someone else, who may be the same person"
            raise AnswerError("ssn_in_use", _answer("number"), message, conflict=True) from None
        return self._touched(row)

    def _may_give_a_number(self, person: uuid.UUID) -> None:
        """Count this number against the user's limit, or refuse it, whether or not it is on
        record: refusing only some would itself say which are (AC-7, SI-10). Counted from the
        audit log, so it holds across processes; one count at a time per user."""
        settings, actor = get_settings(), current_context().actor_id
        lock = func.hashtextextended(f"ssn-answer:{actor}", 0)
        if not self.session.scalar(select(func.pg_try_advisory_xact_lock(lock))):
            raise SameTransactionError  # the same user, at the same moment: ``alone`` tries again
        now = datetime.now(UTC)
        window = timedelta(minutes=settings.ssn_answer_window_minutes)
        given = self.session.scalars(
            select(AuditEvent.occurred_at)
            .where(AuditEvent.actor_id == actor)
            .where(AuditEvent.occurred_at > now - window)
            .where(AuditEvent.action == AuditAction.SEARCH)
            .where(AuditEvent.resource_type == "person_identifier")
            .where(AuditEvent.outcome == Outcome.SUCCESS)
            .where(AuditEvent.fields.contains(SSN_ANSWERED))
            .order_by(AuditEvent.occurred_at.desc())
            .limit(settings.ssn_answer_limit)
        ).all()
        refused = len(given) >= settings.ssn_answer_limit
        default_audit_log().record(
            AuditAction.SEARCH,
            "person_identifier",
            [],
            subject_person_ids=[person],
            data_classes=["pii"],
            fields=SSN_ANSWERED,
            outcome=Outcome.DENIED if refused else Outcome.SUCCESS,
        )
        if refused:
            log.warning("snap.ssn_answer_limited", application_id=str(self.application.id))
            # Until the oldest of those counted leaves the window.
            free = given[-1] + window - now
            raise TooManyNumbersError(max(1, int(free.total_seconds()) + 1))

    def immigration_status(
        self, person: uuid.UUID, body: ChangeIn[ImmigrationStatusAnswer]
    ) -> Touched:
        day = self._day(body, self._known(person))
        record = self._of(K.IMMIGRATION_STATUS, person, day)
        row = cast(ImmigrationStatusFact, record.row) if record else None
        now = record.answers if record else {}
        sent = body.answers.model_dump(mode="json", exclude_unset=True)
        status = sent.get("status", now.get("status"))
        if status is None:
            message = "Say what the status is"
            raise AnswerError("answer_needed", _answer("status"), message)
        resident = status == ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
        if now.get("status") not in (None, status):  # these were about the status before
            for name in ("granted_on", "prior_status"):
                if now[name] is not None:
                    sent.setdefault(name, None)
        before = sent.get("prior_status", now.get("prior_status"))
        if before is not None and (not resident or before in {*CITIZEN_STATUSES, status}):
            message = "Only a permanent resident has a status from before, and not this one"
            raise AnswerError("answers_conflict", _answer("prior_status"), message)
        provenance = self._provenance(record, body, now, sent)
        if provenance is not None:
            values = now | sent
            granted = values.get("granted_on")
            columns: dict[str, Any] = {
                "status": ImmigrationStatus(status),
                "status_granted_on": date.fromisoformat(granted) if granted else None,
                "prior_status": ImmigrationStatus(before) if before else None,
                "qualifying_quarters": values.get("qualifying_quarters"),
                "military_connection": bool(values.get("military_connection")),
            }
            if status in CITIZEN_STATUSES:
                columns |= {"sponsor_person_id": None, "save_case_number": None}
            repository, identity = self.evidence.status.immigration, {"person_id": person}
            row = self._store(repository, row, day, provenance, columns, identity)
            if declined := self._of(K.STATUS_DECLINED, person, day):  # given after all
                self.facts.end(declined.row.lineage_id, day, provenance)
        assert row is not None  # noqa: S101
        return self._touched(row, day=day)

    def relationship(self, body: AnswerIn[RelationshipAnswer]) -> Touched:
        """How two people are related, as far as it matters to SNAP. A spouse or a parent is one
        fact about the pair, parental control another."""
        graph, said = self.evidence.graph, body.answers
        a, b = self._known(said.a), self._known(said.b)
        first, second = sorted((a, b))
        day = max(self._first(a), self._first(b))  # from when both are there
        family = next(
            iter(
                graph.relationships.as_of(
                    day,
                    from_person_id=first,
                    to_person_id=second,
                    rel_category=RelationshipCategory.FAMILY,
                )
            ),
            None,
        )
        pair = ParentalControl.child_person_id.in_([a, b])
        other = ParentalControl.controlling_person_id.in_([a, b])
        control = graph.parental_controls.as_of(day, where=[pair, other])

        as_a = {"spouse": RelationshipType.SPOUSE, "parent": RelationshipType.PARENT}.get(said.kind)
        now = (family.rel_type if a == first else INVERSE[family.rel_type]) if family else None
        matters = now in PARENT_TYPES or now is RelationshipType.SPOUSE
        matters = matters or (now is not None and INVERSE[now] in PARENT_TYPES)
        if as_a is RelationshipType.PARENT and now in PARENT_TYPES:
            as_a = now  # an adoptive or step parent is one too
        if as_a is None and (matters or (said.kind == "none" and family is None)):
            as_a = RelationshipType.UNRELATED

        old: list[EvidenceBase] = [*([family] if family else []), *control]
        wrong = [c for c in control if (c.child_person_id, c.controlling_person_id) != (b, a)]
        if said.kind != "parental_control":
            wrong = list(control)
        replaced: list[EvidenceBase] = list(wrong)
        if family and matters and as_a is not now:
            replaced.append(family)
        if replaced and body.version not in {row.id for row in old}:
            raise _record_changed()
        if not body.verified and any(
            r.verification_status not in (VerificationStatus.UNVERIFIED, VerificationStatus.PENDING)
            for r in replaced
        ):
            raise _proof_needed(("body", "verified"), "What is on record needs proof to change")

        touched: list[EvidenceBase] = []
        new = Provenance(
            EvidenceSource(body.source),
            VerificationStatus.VERIFIED if body.verified else VerificationStatus.UNVERIFIED,
            reported_on=body.reported_on,
        )
        for row in wrong:
            graph.parental_controls.retract(row.fact_id, self._not_so(new))
        if as_a is not None:
            if family is None:
                touched.append(graph.relate(a, b, as_a, new, day))
            elif as_a is now and not body.verified:
                touched.append(family)
            else:
                stored = as_a if a == first else INVERSE[as_a]
                touched.append(graph.relationships.correct(family.fact_id, new, rel_type=stored))
        if said.kind == "parental_control":
            right = next((c for c in control if c not in wrong), None)
            if right is None:
                touched.append(graph.set_parental_control(b, a, new, day))
            elif body.verified:
                touched.append(graph.parental_controls.correct(right.fact_id, new))
            else:
                touched.append(right)
        return self._touched(*touched, day=day)

    @staticmethod
    def _not_so(proof: Provenance) -> Provenance:
        assert proof.reported_on is not None  # noqa: S101 (every request has a date)
        reason = ruled_out(proof.source, proof.reported_on)
        return Provenance(
            proof.source,
            proof.verification_status,
            reported_on=proof.reported_on,
            change_reason=reason,
        )

    # -- income, bills and resources ----------------------------------------------------

    def _on(self, record: Record, day: date) -> Record:
        """The same income or bill on ``day``, which may have changed since the application."""
        for later in self.records.on(day):
            if later.kind is record.kind and later.row.lineage_id == record.row.lineage_id:
                return later
        raise NotFoundError

    def income(self, record_id: uuid.UUID, body: ChangeIn[IncomeAnswer]) -> Touched:
        found = self._by_id(record_id, K.INCOME)
        day = self._day(body, found.person_id, _start(found.row))
        record = self._on(found, day)
        now, row = record.answers, cast(Any, record.row)
        sent = body.answers.model_dump(mode="json", exclude_unset=True)
        kind = IncomeType(sent.get("type", now["type"]))
        if "type" in sent and sent["type"] != now["type"] and row.employment_lineage_id:
            message = "It is the pay of a job on record, so its type stays"
            raise AnswerError("answers_conflict", _answer("type"), message)
        self._income_rules(kind, sent, now, row.person_id)
        return self._item(
            self.evidence.finances.income, record, day, body, sent, {"type": "income_type"}
        )

    def _income_rules(
        self, kind: IncomeType, sent: dict[str, Any], now: Mapping[str, Any], earner: uuid.UUID
    ) -> None:
        """What an income of this kind has to say, and may not. Clears in ``sent`` what no longer
        applies."""
        if kind not in {IncomeType.SELF_EMPLOYMENT, IncomeType.RENTAL}:
            if sent.get("business_expenses") is not None:
                message = "Only self-employment and rental income have business costs"
                raise AnswerError("answers_conflict", _answer("business_expenses"), message)
            if now.get("business_expenses") is not None:
                sent["business_expenses"] = None
        if sent.get("for_person_id") is not None:
            self._known(uuid.UUID(sent["for_person_id"]))
        paid_for = sent.get("for_person_id", now.get("for_person_id"))
        if kind is IncomeType.FOSTER_CARE:
            if paid_for is None:
                message = "Say whom the foster care or guardianship payment is for"
                raise AnswerError("answer_needed", _answer("for_person_id"), message)
            if paid_for == str(earner):
                message = "Choose someone other than who gets the payment"
                raise AnswerError("answers_conflict", _answer("for_person_id"), message)
        else:
            if sent.get("for_person_id") is not None:
                message = "Only a foster care or guardianship payment is for someone"
                raise AnswerError("answers_conflict", _answer("for_person_id"), message)
            if now.get("for_person_id") is not None:
                sent["for_person_id"] = None
        hourly = sent.get("frequency", now.get("frequency")) == Frequency.HOURLY
        if hourly and sent.get("hours_per_week", now.get("hours_per_week")) is None:
            message = "Say how many hours a week they are paid for"
            raise AnswerError("answer_needed", _answer("hours_per_week"), message)
        if not hourly:
            if sent.get("hours_per_week") is not None:
                message = "Hours go with an hourly rate. Otherwise they are part of the work status"
                raise AnswerError("answers_conflict", _answer("hours_per_week"), message)
            if now.get("hours_per_week") is not None:
                sent["hours_per_week"] = None

    def expense(self, record_id: uuid.UUID, body: ChangeIn[ExpenseAnswer]) -> Touched:
        found = self._by_id(record_id, K.EXPENSES)
        day = self._day(body, found.person_id, _start(found.row))
        record = self._on(found, day)
        if body.answers.for_person_id is not None:
            self._known(body.answers.for_person_id)
        now = record.answers
        sent = body.answers.model_dump(mode="json", exclude_unset=True)
        if sent.get("frequency") == Frequency.HOURLY:
            message = "Enter the amount for a day, week, month or other period"
            raise AnswerError("hourly_not_supported", _answer("frequency"), message)
        kind = ExpenseType(sent.get("type", now["type"]))
        if kind not in BENEFICIARY_EXPENSE_TYPES:
            if sent.get("for_person_id") is not None:
                message = "Only a medical or care bill is for someone"
                raise AnswerError("answers_conflict", _answer("for_person_id"), message)
            if now["for_person_id"] is not None:
                sent["for_person_id"] = None
        also = {} if kind in SHELTER_EXPENSE_TYPES else {"address_id": None}
        if kind not in BENEFICIARY_EXPENSE_TYPES:  # nor for someone who is not shown
            also["for_person_id"] = None
        names = {"type": "expense_type"}
        return self._item(self.evidence.finances.expenses, record, day, body, sent, names, **also)

    def _item(
        self,
        repository: EvidenceRepository[Any],
        record: Record,
        day: date,
        body: AnswerIn[Any],
        sent: dict[str, Any],
        names: Mapping[str, str],
        **also: Any,
    ) -> Touched:
        """Correct or change an income or a bill. ``names``: columns that are called otherwise."""
        numbers = ("amount", "business_expenses")
        for name in numbers:
            if sent.get(name) is not None:  # compared as the column holds it
                sent[name] = str(Decimal(sent[name]).quantize(Decimal("0.01")))
        provenance = self._provenance(record, body, record.answers, sent)
        if provenance is None:
            return self._touched(record.row, day=day)
        decimals = (*numbers, "hours_per_week")
        columns: dict[str, Any] = {
            names.get(name, name): Decimal(value) if value and name in decimals else value
            for name, value in sent.items()
        }
        enums = {"income_type": IncomeType, "expense_type": ExpenseType, "frequency": Frequency}
        for name, kind in enums.items():
            if name in columns:
                columns[name] = kind(columns[name])
        if columns.get("for_person_id"):
            columns["for_person_id"] = uuid.UUID(columns["for_person_id"])
        row = self._store(repository, record.row, day, provenance, columns | also, {})
        return self._touched(row, day=day)

    # -- added or ended after filing (#182) -----------------------------------------------

    def new_income(self, body: ChangeIn[NewIncome]) -> Touched:
        """An income not on record. ``changed_on`` is when it began, if after the application
        or after the person joined. Without it, it was there from then and left off."""
        said = body.answers
        earner = self._known(said.person_id)
        day = self._day(body, earner)
        sent = said.model_dump(mode="json", exclude={"person_id"}, exclude_none=True)
        self._income_rules(said.type, sent, {}, earner)
        sent["amount"] = str(Decimal(sent["amount"]).quantize(Decimal("0.01")))
        provenance = self._provenance(None, body, {}, sent)
        assert provenance is not None  # noqa: S101 (everything in it is new)
        row = self.evidence.finances.record_income(
            earner,
            said.type,
            Decimal(sent["amount"]),
            said.frequency,
            provenance,
            day,
            for_person_id=said.for_person_id,
            hours_per_week=None if said.hours_per_week is None else Decimal(said.hours_per_week),
            business_expenses=(
                None if said.business_expenses is None else Decimal(said.business_expenses)
            ),
        )
        return self._touched(row, day=day)

    def new_expense(self, body: ChangeIn[NewExpense]) -> Touched:
        """A bill not on record, from ``changed_on`` or else from the start."""
        said = body.answers
        payer = self._known(said.paid_by)
        day = self._day(body, payer)
        if said.frequency is Frequency.HOURLY:
            message = "Enter the amount for a day, week, month or other period"
            raise AnswerError("hourly_not_supported", _answer("frequency"), message)
        if said.for_person_id is not None:
            self._known(said.for_person_id)
            if said.type not in BENEFICIARY_EXPENSE_TYPES:
                message = "Only a medical or care bill is for someone"
                raise AnswerError("answers_conflict", _answer("for_person_id"), message)
        sent = said.model_dump(mode="json", exclude={"paid_by"}, exclude_none=True)
        sent["amount"] = str(Decimal(sent["amount"]).quantize(Decimal("0.01")))
        provenance = self._provenance(None, body, {}, sent)
        assert provenance is not None  # noqa: S101 (everything in it is new)
        row = self.evidence.finances.record_expense(
            payer,
            said.type,
            Decimal(sent["amount"]),
            said.frequency,
            provenance,
            day,
            for_person_id=said.for_person_id,
        )
        return self._touched(row, day=day)

    def new_resource(self, body: ChangeIn[NewResource]) -> Touched:
        """Something owned that is not on record, with all its owners: from ``changed_on``, or
        else from the start."""
        said = body.answers
        owners = [self._known(o.person_id) for o in said.owners]
        day = self._day(body, max(owners, key=self._first))  # from when they all are there
        sent = said.model_dump(mode="json", exclude={"owners"}, exclude_none=True)
        for name in ("value", "owed"):
            if name in sent:
                sent[name] = str(Decimal(sent[name]).quantize(Decimal("0.01")))
        use = self._use(said.type, {}, sent, day)
        provenance = self._provenance(None, body, {}, sent)
        assert provenance is not None  # noqa: S101 (everything in it is new)
        try:
            resource = self.evidence.finances.create_resource(
                said.type,
                Decimal(sent["value"]),
                {o.person_id: Decimal(o.share) for o in said.owners},
                provenance,
                day,
                encumbrance=Decimal(sent.get("owed", 0)),
                access={o.person_id: o.can_access for o in said.owners},
                attributes=(RESOURCE_USE, use) if use else None,
            )
        except FinancialError as exc:
            raise AnswerError("answers_conflict", _answer("owners"), str(exc)) from None
        money = self.evidence.finances
        rows = [
            *money.valuations.as_of(day, resource_id=resource.id),
            *money.ownership.as_of(day, resource_id=resource.id),
        ]
        return self._touched(*rows, day=day)

    def end(self, record_id: uuid.UUID, kind: RecordKind, body: EndIn) -> Touched:
        """An income, a bill or a resource stops being so from ``ended_on``. What was on record
        until then keeps its source and proof: it was so, and the end says nothing about that."""
        found = self._by_id(record_id, kind)
        first = max(self.applied, _start(found.row))
        if body.ended_on <= first:
            message = "It ended before it began here. If it was never so, rule it out instead"
            raise AnswerError("ended_before_it_began", ("body", "ended_on"), message)
        record = self._on(found, body.ended_on - timedelta(days=1))
        if record.version != body.version:
            raise _record_changed()
        rows = [record.row, *cast(tuple[EvidenceBase, ...], record.with_it)]
        if any(r.valid_period.upper is not None for r in rows):
            message = "It ends or changes on or after that day already. Correct that first"
            raise AnswerError("answers_conflict", ("body", "ended_on"), message)
        money = self.evidence.finances
        repositories: dict[str, EvidenceRepository[Any]] = {
            "income": money.income,
            "expense": money.expenses,
            "resource_valuation": money.valuations,
            "resource_ownership": money.ownership,
        }
        ended = []
        for row in rows:
            repository = repositories[row.__tablename__]
            kept = Provenance(
                row.source,
                row.verification_status,
                row.reported_by_person_id,
                row.reported_on,
                row.change_reason,
            )
            ended.append(repository.end(row.lineage_id, body.ended_on, kept))
        log.info("snap_record_ended", application_id=str(self.application.id))
        return self._touched(*filter(None, ended), day=body.ended_on - timedelta(days=1))

    def resource(self, record_id: uuid.UUID, body: AnswerIn[ResourceAnswer]) -> Touched:
        """What something is, what it is worth, what is owed on it, and who owns it."""
        money, found = self.evidence.finances, self._by_id(record_id, K.RESOURCES)
        worth = cast(ResourceValuation, found.row)
        shares = {o.person_id: o for o in cast(tuple[ResourceOwnership, ...], found.with_it)}
        said, sent_names = body.answers, body.answers.model_fields_set
        for owner in said.owners or []:
            self._known(owner.person_id)
        if body.verified:
            # The application asks for neither what is owed nor who can get at it.
            for name in ("value", "owed", "owners"):
                if name not in sent_names:
                    message = "Confirm this as well: the household may never have been asked"
                    raise AnswerError("answer_needed", _answer(name), message)

        now = {name: found.answers[name] for name in ("type", "value", "owed", *USE)}
        sent = said.model_dump(mode="json", exclude_unset=True, exclude={"owners"})
        if body.verified:
            sent.setdefault("type", now["type"])
        for name in ("value", "owed"):
            if name in sent:
                sent[name] = str(Decimal(sent[name]).quantize(Decimal("0.01")))
        kind = said.type or ResourceType(now["type"])
        use = self._use(kind, now, sent, self.applied)
        touched: list[EvidenceBase] = [worth]
        if sent or "owners" not in sent_names:
            provenance = self._provenance(found, body, now, sent)
            if provenance is not None:
                columns: dict[str, Any] = {
                    {"value": "fair_market_value", "owed": "encumbrance"}[name]: Decimal(value)
                    for name, value in sent.items()
                    if name in ("value", "owed")
                }
                if said.type:
                    columns["resource_type"] = said.type
                if use != {k: now[k] for k in USE if now[k] is not None}:
                    columns |= money.typed(RESOURCE_USE, use) if use else NO_ATTRIBUTES
                touched.append(money.valuations.correct(worth.fact_id, provenance, **columns))
        if "owners" in sent_names:
            touched += self._owners(found, shares, body)
        return self._touched(*touched)

    def _use(
        self, kind: ResourceType, now: Mapping[str, Any], sent: Mapping[str, Any], on: date
    ) -> dict[str, Any]:
        """What a resource is used for and whether it is licensed, as it will be on record
        (#183). What no longer fits a changed kind of resource is left out again."""
        said: dict[str, Any] = {}
        for name in USE:
            value = sent.get(name, now.get(name))
            if value is None:
                continue
            fits = use_fits(self.session, kind, name, value, on)
            if fits:
                said[name] = value
            elif name in sent:
                message = (
                    "Only a vehicle is licensed"
                    if name == "licensed"
                    else "That is not a use this kind of resource can have"
                )
                raise AnswerError("answers_conflict", _answer(name), message)
        return said

    def _owners(
        self,
        found: Record,
        shares: Mapping[uuid.UUID, ResourceOwnership],
        body: AnswerIn[ResourceAnswer],
    ) -> list[EvidenceBase]:
        money, resource_id = self.evidence.finances, cast(Any, found.row).resource_id
        wanted = {o.person_id: o for o in body.answers.owners}
        everyone = money.ownership.as_of(self.applied, resource_id=resource_id)
        others = [o.ownership_share for o in everyone if o.person_id not in self.people]
        if sum((Decimal(o.share) for o in wanted.values()), sum(others, Decimal(0))) > 1:
            message = "The shares come to more than the whole"
            raise AnswerError("answers_conflict", _answer("owners"), message)
        gone = [row for person, row in shares.items() if person not in wanted]
        if (gone or wanted.keys() - shares.keys()) and body.version != found.version:
            raise _record_changed()
        if not body.verified and any(
            row.verification_status in ACCEPTED
            or row.verification_status is VerificationStatus.DISCREPANT
            for row in gone
        ):
            raise _proof_needed(_answer("owners"), "Say what shows that it is not theirs")
        if not wanted and not body.verified:
            raise _proof_needed(_answer("owners"), "Say what shows that it is nobody's here")
        new = Provenance(
            EvidenceSource(body.source),
            VerificationStatus.VERIFIED if body.verified else VerificationStatus.UNVERIFIED,
            reported_on=body.reported_on,
        )
        touched: list[EvidenceBase] = []
        for row in gone:
            money.ownership.retract(row.fact_id, self._not_so(new))
        for person, owner in wanted.items():
            columns: dict[str, Any] = {
                "ownership_share": Decimal(owner.share),
                "can_access": owner.can_access,
            }
            if person not in shares:
                who: dict[str, Any] = {"resource_id": resource_id, "person_id": person}
                touched.append(money.ownership.record(new, self.applied, **who, **columns))
                continue
            row = shares[person]
            now = ownership(row) | {"share": row.ownership_share}
            sent = {"share": columns["ownership_share"], "can_access": owner.can_access}
            # The worker saw the owners with the resource, so its version is what counts.
            changed = any(now[name] not in (None, sent[name]) for name in sent)
            if changed and body.version != found.version:
                raise _record_changed()
            record = Record(K.RESOURCES, row, person, now)
            same = body.model_copy(update={"version": record.version})
            provenance = self._provenance(record, same, now, sent)
            if provenance is not None:
                touched.append(money.ownership.correct(row.fact_id, provenance, **columns))
        return touched

    # -- proof and contradictions -------------------------------------------------------

    def _acting(self, record_id: uuid.UUID, version: uuid.UUID, action: RecordAction) -> Record:
        record = self._by_id(record_id)
        if record.version != version:
            raise _record_changed()
        if action not in record.out(self.application).actions:
            message = "This can't be done with this record as it is"
            where = ("path", "record_id")
            raise AnswerError("not_for_this_record", where, message, conflict=True)
        return record

    def _repository(self, record: Record) -> EvidenceRepository[Any]:
        return EvidenceRepository(self.session, type(record.row))

    def verify(self, record_id: uuid.UUID, body: VerifyIn) -> Touched:
        """There is proof of everything on the record."""
        record = self._acting(record_id, body.version, RecordAction.VERIFY)
        proof = Provenance(
            EvidenceSource(body.source),
            VerificationStatus.VERIFIED,
            reported_on=body.verified_on,
            change_reason=also_given(None, record.given),
        )
        return self._touched(self._repository(record).correct(record.id, proof))

    def contradict(self, record_id: uuid.UUID, body: ContradictIn) -> Touched:
        """Another source says otherwise. What the household said stays, from the household."""
        record = self._acting(record_id, body.version, RecordAction.CONTRADICT)
        reason = contradicted(EvidenceSource(body.contradicted_by), body.found_on)
        return self._touched(self._mark(record, VerificationStatus.DISCREPANT, reason))

    def uscis_check(self, record_id: uuid.UUID, body: UscisCheckIn) -> Touched:
        """USCIS is checking a status, which holds up nobody (7 CFR 273.2(f)(10)(iii))."""
        record = self._acting(record_id, body.version, RecordAction.USCIS_CHECK)
        sent = f"sent to USCIS on {body.sent_on.isoformat()}"
        reason = already_proved(sent, record.proved) or sent  # proof of the rest stays
        return self._touched(self._mark(record, VerificationStatus.PENDING, reason))

    def _mark(self, record: Record, status: VerificationStatus, reason: str) -> EvidenceBase:
        row, reason = record.said, also_given(reason, record.given) or reason
        said = Provenance(row.source, status, row.reported_by_person_id, row.reported_on, reason)
        return cast(EvidenceBase, self._repository(record).correct(record.id, said))

    def rule_out(self, record_id: uuid.UUID, body: VerifyIn) -> Touched:
        """It was never so. What shows that is kept on a closing version."""
        record = self._acting(record_id, body.version, RecordAction.RULE_OUT)
        proof = Provenance(
            EvidenceSource(body.source), VerificationStatus.VERIFIED, reported_on=body.verified_on
        )
        self._repository(record).retract(record.id, self._not_so(proof))
        return self._touched()
