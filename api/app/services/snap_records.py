"""What is on record about the people on a SNAP application, record by record (#124): the
evidence a determination reads, in the terms of the requests that correct it.

A value that only holds a place because nobody was asked is shown as ``None``, never as an
answer. Places and facilities that are sensitive are not named.
"""

import re
import uuid
from collections.abc import Container, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.temporal import EvidenceBase, EvidenceSource, VerificationStatus
from app.facts import REGISTRY
from app.models.application import Application
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import (
    Employment,
    Expense,
    Income,
    ResourceOwnership,
    ResourceValuation,
)
from app.models.household import Address, LivingArrangement, Residence, ResidenceType
from app.models.person import IdentifierType, PersonDemographic, PersonIdentifier
from app.models.status import DisabilityFact, ImmigrationStatusFact, InstitutionalStay
from app.rules import ACCEPTED, Program
from app.schemas.snap_answers import PROOFS, RecordKind, RecordOut
from app.services.facts import PersonFactService, current_attributes
from app.services.snap_applications import EvidenceReader, SnapApplicationService
from app.services.snap_open_facts import ABOUT_HOUSEHOLD, actions
from app.services.snap_resource_use import resource_use

K = RecordKind
# The registered fact behind each request that has one.
FACT_TYPES: dict[RecordKind, str] = {
    K.IDENTITY: "identity",
    K.LIVING_SITUATION: "snap_living_situation",
    K.SSN: "ssn_status",
    K.IMMIGRATION_HISTORY: "immigration_history",
    K.STATUS_DECLINED: "immigration_status_declined",
    K.DISABILITY_BENEFITS: "disability_benefit",
    K.DISQUALIFICATIONS: "snap_disqualification",
    K.STUDENT_STATUS: "student_status",
    K.WORK_STATUS: "snap_work_status",
    K.RI_WORKS_COVERAGE: "ri_works_coverage",
    K.PREGNANCY: "pregnancy",
    K.HOUSEHOLD: "snap_household",
    K.ENERGY_ASSISTANCE: "energy_assistance",
    K.HEATING_OR_COOLING: "heating_or_cooling",
    K.INTERVIEW: "snap_interview",
    K.RACE_ETHNICITY: "race_ethnicity",
}
KINDS = {code: kind for kind, code in FACT_TYPES.items()}
# What a registered fact holds when nobody was asked, other than null.
NOT_ASKED: dict[str, Any] = {"extension_months": []}
# Kept, but no answer the rules ask for: an interview's application is the one it is listed in.
NOT_SHOWN = frozenset({"school_name", "application_id"})
_VERSIONS = uuid.UUID("5d0f3a52-9a53-4a0e-9f0e-0f7a3b1c7a11")  # namespace for a resource's version

# Which source says otherwise, or ruled something out, and when: the only words kept with it.
_NOTE = re.compile(r"(contradicted|ruled out) by ([a-z_]+) on (\d{4}-\d{2}-\d{2})")

_WITHOUT = "answers without proof: "
_PROVED = "proved already: "
_GIVEN = "answered: "
_PROOF = re.compile(r"(\w+) by ([a-z_]+)(?: on (\d{4}-\d{2}-\d{2}))?")


@dataclass(frozen=True)
class Proof:
    """What shows that an answer is right, and when that was seen."""

    source: EvidenceSource
    seen_on: date | None


def contradicted_by(source: EvidenceSource) -> str:
    """How the note on a record that ``source`` contradicts begins."""
    return f"contradicted by {source.value} on "


def contradicted(source: EvidenceSource, on: date) -> str:
    return contradicted_by(source) + on.isoformat()


def ruled_out(source: EvidenceSource, on: date) -> str:
    return f"ruled out by {source.value} on {on.isoformat()}"


def without(answers: Iterable[str]) -> str | None:
    """Answers on a verified record that nobody had to prove, by name."""
    names = ", ".join(sorted(answers))
    return f"{_WITHOUT}{names}" if names else None


def already_proved(reason: str | None, proved: Mapping[str, Proof]) -> str | None:
    """``reason``, and the answers that are proved on a record that is not verified as a whole,
    each with its own proof."""
    each = (
        f"{name} by {proof.source.value}" + (f" on {proof.seen_on}" if proof.seen_on else "")
        for name, proof in sorted(proved.items())
    )
    note = f"{_PROVED}{', '.join(each)}" if proved else None
    return "; ".join(part for part in (reason, note) if part) or None


def also_given(reason: str | None, given: Iterable[str]) -> str | None:
    """``reason``, and the answers that are the same as what is stored when nobody was asked."""
    names = ", ".join(sorted(given))
    return "; ".join(part for part in (reason, names and f"{_GIVEN}{names}") if part) or None


def _note(row: EvidenceBase) -> tuple[str, set[str]]:
    note, _, names = (row.change_reason or "").partition(_GIVEN)
    return note.removesuffix("; "), set(names.split(", ")) if names else set()


def _reason(row: EvidenceBase) -> tuple[str, str]:
    """Why a record is as it is, and then what is proved on it already."""
    reason, _, proved = _note(row)[0].partition(_PROVED)
    return reason.removesuffix("; "), proved


def _without(row: EvidenceBase) -> set[str]:
    noted, _ = _note(row)
    listed = row.verification_status in ACCEPTED and noted.startswith(_WITHOUT)
    return set(noted.removeprefix(_WITHOUT).split(", ")) if listed else set()


def _proofs(row: EvidenceBase) -> dict[str, Proof]:
    """What the note on a record that is not verified says is proved."""
    return {
        name: Proof(EvidenceSource(source), date.fromisoformat(on) if on else None)
        for name, source, on in _PROOF.findall(_reason(row)[1])
    }


def answered(
    row: EvidenceBase, name: str, value: Any, placeholder: Any, *, told: bool = False
) -> Any:
    """``value``, or None if it may only hold a place because nobody was asked. It is an answer
    if the record shows that (``told``) or has it by name as given or proved."""
    given = told or value != placeholder or name in _note(row)[1] or name in _proofs(row)
    return value if given else None


def contradiction(row: EvidenceBase) -> tuple[EvidenceSource | None, date | None]:
    if row.verification_status is not VerificationStatus.DISCREPANT:
        return None, None
    note = _NOTE.fullmatch(_reason(row)[0])
    if note is None or note[2] not in PROOFS:
        return None, None  # recorded some other way
    return EvidenceSource(note[2]), date.fromisoformat(note[3])


def fact_answers(row: PersonFact) -> dict[str, Any]:
    """The answers in a registered fact, in the terms of its latest version."""
    _, answers = REGISTRY.validate(row.fact_type_code, current_attributes(row))
    # Which months were extended has to be answered together with a yes to this.
    told = answers.get("lost_regaining_work") is True
    for name in NOT_ASKED.keys() & answers.keys():
        with_it = told and name == "extension_months"
        answers[name] = answered(row, name, answers[name], NOT_ASKED[name], told=with_it)
    return {name: value for name, value in answers.items() if name not in NOT_SHOWN}


def proofs(row: EvidenceBase) -> dict[str, Proof]:
    """The answers on a record that is not verified as a whole that are proved already."""
    return {} if row.verification_status in ACCEPTED else _proofs(row)


@dataclass(frozen=True)
class Record:
    kind: RecordKind
    row: EvidenceBase
    person_id: uuid.UUID | None  # None: about the household, or something several can own
    answers: dict[str, Any]
    with_it: tuple[Base, ...] = ()  # other rows the answers come from
    # The record of someone else that made the answer what it is, if this one proves another.
    through: EvidenceBase | None = None

    @property
    def id(self) -> uuid.UUID:
        return self.row.fact_id

    @property
    def version(self) -> uuid.UUID:
        """What someone has to have seen to change it. A resource changes with its owners, and
        who eats together with what is recorded about the others."""
        if self.kind is K.EATS_TOGETHER:
            return uuid.uuid5(_VERSIONS, f"{self.row.id} {self.answers['together']}")
        if self.kind is not K.RESOURCES:
            return self.row.id
        rows = sorted(str(r.id) for r in (self.row, *self.with_it))  # type: ignore[attr-defined]
        return uuid.uuid5(_VERSIONS, " ".join(rows))

    @property
    def said(self) -> EvidenceBase:
        """The row that says where the answers come from and whether they are proved."""
        return self.through or self.row

    @property
    def accepted(self) -> bool:
        return self.said.verification_status in ACCEPTED

    @property
    def verification(self) -> VerificationStatus:
        if self.through and not self.accepted:  # what is in doubt is the other record
            return VerificationStatus.UNVERIFIED
        return self.said.verification_status

    @property
    def discrepant(self) -> bool:
        return self.row.verification_status is VerificationStatus.DISCREPANT

    @property
    def checking(self) -> bool:
        return self.row.verification_status is VerificationStatus.PENDING

    @property
    def reason(self) -> str:
        """Why it is contradicted or being checked."""
        return _reason(self.row)[0]

    @property
    def given(self) -> set[str]:
        """Answers that are stored like a question nobody asked."""
        return {name for name, value in NOT_ASKED.items() if self.answers.get(name) == value}

    @property
    def without_proof(self) -> set[str]:
        return _without(self.row)

    @property
    def proved(self) -> dict[str, Proof]:
        """The answers that are, whether or not that is enough to verify the record."""
        if self.accepted:
            proof = Proof(self.said.source, self.said.reported_on)
            known = {name for name, value in self.answers.items() if value is not None}
            return dict.fromkeys(known - self.without_proof, proof)
        return _proofs(self.row)

    @property
    def rows(self) -> list[Base]:
        return [self.row, *self.with_it]

    def out(self, application: Application) -> RecordOut:
        row, on = self.row, application.application_date
        by, found_on = contradiction(row)
        start = row.valid_period.lower
        assert start is not None  # noqa: S101 (a check constraint)
        return RecordOut(
            record_id=self.id,
            version=self.version,
            kind=self.kind,
            person_id=self.person_id,
            answers=self.answers,
            source=self.said.source,
            reported_on=self.said.reported_on,
            verification=self.verification,
            without_proof=sorted(self.without_proof),
            proved=[] if self.accepted else sorted(self.proved),
            contradicted_by=by,
            contradicted_on=found_on,
            valid_from=start,
            valid_to=row.valid_period.upper,
            counts=on in row.valid_period,
            actions=actions(self.kind, self.verification, self.answers),
        )


class SnapRecords:
    """Reads the records about ``people`` (everyone on ``application``)."""

    def __init__(self, session: Session, application: Application, people: list[uuid.UUID]) -> None:
        self.session = session
        self.application = application
        self.applicant = application.applicant_person_id
        self.people = people
        self.evidence = SnapApplicationService(session)
        self.facts = PersonFactService(session)

    def on(self, day: date | None = None) -> list[Record]:
        """What was true on ``day``, the application date if not given, as known this moment.

        Not as known at ``now()``, when the transaction began: something recorded since would
        be missed, and then recorded twice."""
        known_at = self.session.scalars(select(func.clock_timestamp())).one()
        refs = {p: str(p) for p in self.people}
        return list(
            self._read(EvidenceReader(day or self.application.application_date, known_at, refs))
        )

    def starts(self, record_id: uuid.UUID) -> date | None:
        """The first day of the record as it is now, wherever it is, or None. A record that
        begins after the application date, such as an income added later or anything about
        someone who joined (#182), isn't there on that day."""
        e, graph, status = self.evidence, self.evidence.graph, self.evidence.status
        repositories = (
            e.finances.income,
            e.finances.expenses,
            e.finances.valuations,
            e.finances.ownership,
            e.finances.employment,
            self.facts.facts,
            e.people.demographics,
            e.people.identifiers,
            graph.residences,
            graph.living_members,
            graph.meal_members,
            graph.relationships,
            graph.parental_controls,
            status.immigration,
            status.stays,
            status.disability,
        )
        for repository in repositories:
            model: Any = repository.model
            found = self.session.scalar(
                select(func.lower(model.valid_period)).where(
                    model.fact_id == record_id, func.upper_inf(model.recorded_period)
                )
            )
            if found is not None:
                return cast(date, found)
        return None

    def latest_determination(self) -> uuid.UUID | None:
        return self.session.scalar(
            select(Determination.id)
            .where(
                Determination.application_id == self.application.id,
                Determination.program == Program.SNAP,
            )
            .order_by(Determination.created_at.desc(), Determination.id)
            .limit(1)
        )

    def _read(self, facts: EvidenceReader) -> Iterator[Record]:
        people, graph, status = self.evidence.people, self.evidence.graph, self.evidence.status
        for row in facts.by_person(people.demographics).values():
            yield birth_date(row)
        for row in facts.by_person(graph.residences, residence_type=ResidenceType.HOME).values():
            yield home(self.session, row)
        yield from self._together(facts)
        for row in facts.by_person(people.identifiers, id_type=IdentifierType.SSN).values():
            yield number(row)
        for row in facts.by_person(status.immigration).values():
            yield immigration(row)
        for row in facts.by_person(status.stays).values():
            yield stay(row)
        for found in facts.of_people(status.disability, DisabilityFact.person_id):
            yield finding(found)
        yield from self._facts(facts)
        yield from self._relationships(facts)
        yield from self._money(facts)

    def _together(self, facts: EvidenceReader) -> Iterator[Record]:
        graph = self.evidence.graph
        homes = facts.by_person(graph.living_members)
        mine = homes.get(self.applicant)
        for p, row in homes.items():
            same = mine is not None and row.living_group_id == mine.living_group_id
            yield Record(K.LIVES_TOGETHER, row, p, {"together": same})
        meals = facts.by_person(graph.meal_members)
        for p, row in meals.items():
            together, through = bool(self._at_table(meals, p)), None
            if row.verification_status in ACCEPTED:
                # Proof is of what was so when it was recorded. Since then the answer can have
                # changed through someone else's record, and that one says if it is proved.
                known = EvidenceReader(facts.on, row.recorded_period.lower, facts.refs)
                earlier = known.by_person(graph.meal_members)
                before = self._at_table(earlier, p)
                if bool(before) is not together:
                    through = self._through({**earlier, **meals}, self._at_table(meals, p), before)
            yield Record(K.EATS_TOGETHER, row, p, {"together": together}, through=through)

    def _at_table(self, meals: Mapping[uuid.UUID, Any], person: uuid.UUID) -> set[uuid.UUID]:
        """Who makes the answer about ``person`` a yes: the applicant, or of the applicant
        anyone who eats with them."""
        mine, own = meals.get(self.applicant), meals.get(person)
        if not mine or not own or own.meal_group_id != mine.meal_group_id:
            return set()
        if person != self.applicant:
            return {self.applicant}
        return {p for p, r in meals.items() if r.meal_group_id == mine.meal_group_id} - {person}

    @staticmethod
    def _through(
        meals: Mapping[uuid.UUID, Any], now: set[uuid.UUID], before: set[uuid.UUID]
    ) -> EvidenceBase:
        """The record that changed an answer. One proved yes is enough for a yes about the
        applicant, but a no takes a proved one of everyone who ate with them."""
        rows = sorted(
            (meals[p] for p in now or before),
            key=lambda r: (r.verification_status in ACCEPTED, r.id),
        )
        return cast(EvidenceBase, rows[-1] if now else rows[0])

    def _facts(self, facts: EvidenceReader) -> Iterator[Record]:
        latest: dict[tuple[uuid.UUID, RecordKind], Record] = {}
        identifiers = self.evidence.people.identifiers
        numbered = facts.by_person(identifiers, id_type=IdentifierType.SSN)
        rows = facts.of_people(
            self.facts.facts, PersonFact.person_id, PersonFact.fact_type_code.in_(KINDS)
        )
        for row in sorted(rows, key=lambda r: (r.recorded_period.lower, r.id)):
            record = registered(row)
            if record.kind in ABOUT_HOUSEHOLD and row.person_id != self.applicant:
                continue  # facts about the household count if recorded about the applicant
            if record.kind is K.SSN and row.person_id in numbered:
                continue  # why there was no number does not matter any more
            if record.kind is K.INTERVIEW:
                if row.attributes["application_id"] == str(self.application.id):
                    yield record  # each of this application's interviews counts
            elif record.kind is K.DISABILITY_BENEFITS:
                yield record  # each of them counts
            else:
                latest[row.person_id, record.kind] = record  # only the latest does
        yield from latest.values()

    def _relationships(self, facts: EvidenceReader) -> Iterator[Record]:
        for item, row in self.evidence.related(facts):
            yield relationship(item.kind, uuid.UUID(item.a), uuid.UUID(item.b), row)

    def _money(self, facts: EvidenceReader) -> Iterator[Record]:
        money = self.evidence.finances
        for job in facts.of_people(money.employment, Employment.person_id):
            yield employment(job)
        # Never ``fti_income``: nothing from the IRS is shown or corrected here.
        for i in facts.of_people(money.income, Income.person_id):
            yield income(i, facts.refs)
        for e in facts.of_people(money.expenses, Expense.person_id):
            yield expense(e, facts.refs)
        yield from self._resources(facts)

    def _resources(self, facts: EvidenceReader) -> Iterator[Record]:
        money = self.evidence.finances
        owned: dict[uuid.UUID, list[ResourceOwnership]] = {}
        for share in facts.of_people(money.ownership, ResourceOwnership.person_id):
            owned.setdefault(share.resource_id, []).append(share)
        which = ResourceValuation.resource_id.in_(list(owned))
        for worth in facts.read(money.valuations, which):
            shares = owned[worth.resource_id]
            yield resource(worth, shares)
            for share in shares:
                says = {"resource_id": str(worth.fact_id)} | ownership(share)
                yield Record(K.RESOURCE_OWNERSHIP, share, share.person_id, says)


def birth_date(row: PersonDemographic) -> Record:
    return Record(K.BIRTH_DATE, row, row.person_id, {"birth_date": row.date_of_birth.isoformat()})


def home(session: Session, row: Residence) -> Record:
    kinds = (LivingArrangement.PRIVATE_RESIDENCE, LivingArrangement.HOMELESS)
    at_home = row.living_arrangement is LivingArrangement.PRIVATE_RESIDENCE
    address = session.get(Address, row.address_id) if at_home and row.address_id else None
    fields = ("line1", "line2", "city", "state", "zip5")
    answers = {
        # Any other kind of place is a facility, and which one is not said.
        "living_arrangement": row.living_arrangement.value
        if row.living_arrangement in kinds
        else None,
        "address": {f: getattr(address, f) for f in fields} if address else None,
    }
    return Record(K.HOME, row, row.person_id, answers, (address,) if address else ())


def number(row: PersonIdentifier) -> Record:
    """That there is a Social Security number, and nothing of it."""
    return Record(K.SSN, row, row.person_id, {"on_file": True, "status": None})


def immigration(row: ImmigrationStatusFact) -> Record:
    answers = {
        "status": row.status.value,
        "granted_on": row.status_granted_on and row.status_granted_on.isoformat(),
        "prior_status": row.prior_status and row.prior_status.value,
        "qualifying_quarters": row.qualifying_quarters,
        # False is what the column holds when nobody has asked.
        "military_connection": row.military_connection or None,
    }
    return Record(K.IMMIGRATION_STATUS, row, row.person_id, answers)


def stay(row: InstitutionalStay) -> Record:
    return Record(K.STAY, row, row.person_id, {})  # never where, or what kind of place


def finding(row: DisabilityFact) -> Record:
    by = {"determined_by": row.determined_by.value}
    return Record(K.DISABILITY_FINDING, row, row.person_id, by)


def registered(row: PersonFact) -> Record:
    """A fact of a registered type."""
    kind = KINDS[row.fact_type_code]
    answers = {} if kind is K.PREGNANCY else fact_answers(row)
    if kind is K.SSN:
        answers = {"on_file": False} | answers
    elif kind is K.IMMIGRATION_HISTORY:
        answers["qualified_since"] = answers["qualified_since"] or "none"
    return Record(kind, row, None if kind in ABOUT_HOUSEHOLD else row.person_id, answers)


def employment(row: Employment) -> Record:
    return Record(K.JOB, row, row.person_id, {"hours_per_week": _text(row.hours_per_week)})


def income(row: Income, people: Container[uuid.UUID | None]) -> Record:
    costs = row.business_expenses
    answers = {
        "type": row.income_type.value,
        "amount": str(row.amount),
        "frequency": row.frequency.value,
        "hours_per_week": _text(row.hours_per_week),
        "business_expenses": None if costs is None else str(costs),
        # Someone who is not on the application is not shown.
        "for_person_id": str(row.for_person_id) if row.for_person_id in people else None,
    }
    return Record(K.INCOME, row, row.person_id, answers)


def expense(row: Expense, people: Container[uuid.UUID | None]) -> Record:
    answers = {
        "type": row.expense_type.value,
        "amount": str(row.amount),
        "frequency": row.frequency.value,
        # Someone who is not on the application is not shown.
        "for_person_id": str(row.for_person_id) if row.for_person_id in people else None,
    }
    return Record(K.EXPENSES, row, row.person_id, answers)


def relationship(kind: str, a: uuid.UUID, b: uuid.UUID, row: EvidenceBase) -> Record:
    return Record(K.RELATIONSHIPS, row, b, {"a": str(a), "b": str(b), "kind": kind})


def resource(worth: ResourceValuation, shares: Iterable[ResourceOwnership]) -> Record:
    """Something owned. The application does not ask what is owed on it or who can get at it, and
    what the columns hold until then is no answer."""
    shares = tuple(shares)
    verified = worth.verification_status in ACCEPTED  # only together with what is owed
    owed = answered(worth, "owed", worth.encumbrance, Decimal(0), told=verified)
    answers = {
        "type": worth.resource_type.value,
        "value": str(worth.fair_market_value),
        "owed": None if owed is None else str(owed),
        "owners": [{"person_id": str(o.person_id)} | ownership(o) for o in shares],
        **resource_use(worth),
    }
    return Record(K.RESOURCES, worth, None, answers, shares)


def ownership(row: ResourceOwnership) -> dict[str, Any]:
    """Someone's share. Whether they can get at it is always verified together with it."""
    verified = row.verification_status in ACCEPTED
    access = answered(row, "can_access", row.can_access, True, told=verified)
    return {"share": _text(row.ownership_share), "can_access": access}


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")
