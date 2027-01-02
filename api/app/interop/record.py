"""One person's Medicaid record on one day, as an exchange may send it: what ``fhir`` and ``niem``
both write, gathered once so that neither can send what the other may not (#49).

Read-only: everything true on that day, as on record now. Only someone with Medicaid or a Medicare
Savings Program that day has one, and it holds what administering that coverage needs (42 CFR
431.302): SNAP coverage and representatives are left out, and so is a relative who isn't on the
Medicaid application, since only the SNAP household names them (7 CFR 272.1(c)). What can't be
said correctly is left out and counted by a reason, never guessed at.

Only for test files: this refuses production and any real Social Security number, as every exchange
file does. No Social Security number is ever in a record.
"""

import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.db.temporal import EvidenceSource
from app.facts.types import AuthorizedRepresentativeV1
from app.models.application import ApplicationPerson
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.household import Address, Relationship, RelationshipType, Residence
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
)
from app.models.status import MedicareEntitlement, OtherCoverage
from app.models.x12 import ManagedCarePlan
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.services.audit import default_audit_log
from app.services.deaths import CODE as DEATH
from app.services.evidence import EvidenceRepository
from app.services.facts import current_attributes
from app.services.household import HouseholdGraph
from app.services.identifiers import is_synthetic_ssn
from app.services.medicaid_renewals import RenewalReader
from app.services.msis_numbers import msis_number
from app.services.person import PersonService
from app.services.representatives import Representatives

PROGRAMS = (Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID)
PROGRAM = {
    Program.MAGI_MEDICAID: "Medicaid",
    Program.NON_MAGI_MEDICAID: "Medicaid",
    Program.MSP: "Medicare Savings Program",
}
# Neither family nor someone who has charge of the person.
UNRELATED = frozenset(
    {RelationshipType.UNRELATED, RelationshipType.WARD, RelationshipType.CARED_FOR_CHILD}
)

REASONS = {
    "federal_tax_information": "coverage decided on federal tax information, not redisclosed",
    "not_on_the_application": "a relative who isn't on the Medicaid application",
    "no_relationship_code": "someone who is neither family nor has charge of the person",
    "no_name": "a relative with no legal name on record",
    "snap_representative": "a representative for SNAP only",
    "not_asked_by_medicaid": "race and ethnicity that Medicaid isn't on record as having asked for",
}

S = EvidenceSource
# Who said it. IRS data never reaches the public tables, so it is never here.
SOURCE = {
    S.SELF_ATTESTED: "The person, or whoever applied for them",
    S.CASEWORKER: "An eligibility worker",
    S.DOCUMENT: "A document",
    S.COLLATERAL_CONTACT: "Someone who knows the household",
    S.FDSH_SSA: "Social Security Administration, through the Federal Data Services Hub",
    S.FDSH_VLP: "Department of Homeland Security, through the Federal Data Services Hub",
    S.WORK_NUMBER: "The Work Number",
    S.SWICA: "State wage data",
    S.SSA_SVES: "Social Security Administration",
    S.UI_AGENCY: "The unemployment insurance agency",
    S.TANF_AGENCY: "The TANF agency",
    S.SSA_LIS_LEAD: "Social Security Administration, an Extra Help application",
    S.CMS_MMA: "Centers for Medicare & Medicaid Services",
    S.NAC: "The National Accuracy Clearinghouse",
    S.AVS: "The asset verification system",
    S.SYNTHETIC: "Synthetic data",
}
MAY = {
    "sign_application": "sign an application",
    "renewals": "complete and submit a renewal form",
    "notices": "receive copies of notices and other communications",
    "all_matters": "act in all other matters with the agency",
}

# The answers in the words of the HHS standards they are asked in (42 U.S.C. 300kk).
ETHNICITY = {
    "not_hispanic": "Not of Hispanic, Latino/a, or Spanish origin",
    "mexican": "Mexican, Mexican American, Chicano/a",
    "puerto_rican": "Puerto Rican",
    "cuban": "Cuban",
    "other_hispanic": "Another Hispanic, Latino/a or Spanish origin",
}
RACE = {
    "white": "White",
    "black": "Black or African American",
    "american_indian_alaska_native": "American Indian or Alaska Native",
    "asian_indian": "Asian Indian",
    "chinese": "Chinese",
    "filipino": "Filipino",
    "japanese": "Japanese",
    "korean": "Korean",
    "vietnamese": "Vietnamese",
    "other_asian": "Other Asian",
    "native_hawaiian": "Native Hawaiian",
    "guamanian_chamorro": "Guamanian or Chamorro",
    "samoan": "Samoan",
    "other_pacific_islander": "Other Pacific Islander",
    "other": "Another race",
}


class ExchangeRefusedError(Exception):
    """Nothing is written. Says which rule, never a value."""


def words(value: str) -> str:
    return value.replace("_", " ")


def allowed(value: AuthorizedRepresentativeV1) -> list[str]:
    """What a Medicaid representative may do (42 CFR 435.923(b))."""
    return [text for name, text in MAY.items() if getattr(value, name)]


def described(said: dict[str, Any], question: Literal["ethnicity", "race"]) -> list[str]:
    """What they said, in words, and then in their own if they gave any. Empty when they were not
    asked, didn't answer or chose not to say."""
    listed = ETHNICITY if question == "ethnicity" else RACE
    given = [listed[value] for value in said.get(question) or [] if value != "declined"]
    own = said.get(f"{question}_other")
    return [*given, own] if own else given


def refuse_production() -> None:
    if get_settings().is_production:
        raise ExchangeRefusedError("only a test file is written, never in production")


@dataclass(frozen=True)
class Relative:
    """Someone on the Medicaid application who is the ``kind`` of the person."""

    person_id: uuid.UUID
    kind: RelationshipType
    row: Relationship
    name: PersonName


@dataclass
class MedicaidRecord:
    person_id: uuid.UUID
    medicaid_id: str
    names: list[PersonName]
    born: PersonDemographic
    # Each application their coverage came from, and everyone on it.
    applications: list[tuple[uuid.UUID, list[uuid.UUID]]] = field(default_factory=list)
    homes: list[tuple[Residence, Address]] = field(default_factory=list)
    phones: list[PersonFact] = field(default_factory=list)
    race_ethnicity: PersonFact | None = None
    deaths: list[PersonFact] = field(default_factory=list)
    # Whether it only goes on until its renewal is decided (42 CFR 435.930(b)).
    segments: list[tuple[EligibilitySegment, bool]] = field(default_factory=list)
    relatives: list[Relative] = field(default_factory=list)
    managed_care: list[tuple[PersonFact, str | None]] = field(default_factory=list)
    medicare: list[MedicareEntitlement] = field(default_factory=list)
    medicare_number: str | None = None
    # Whether the person holds the policy.
    other_coverage: list[tuple[OtherCoverage, bool]] = field(default_factory=list)
    representatives: list[tuple[PersonFact, AuthorizedRepresentativeV1]] = field(
        default_factory=list
    )
    left_out: Counter[str] = field(default_factory=Counter)
    disclosed: list[Base] = field(default_factory=list)

    @property
    def died(self) -> date | None:
        days = (d.valid_period.lower for d in self.deaths)
        return min((day for day in days if day is not None), default=None)

    def disclose(self, session: Session) -> None:
        """Record that everything in it was given out, each row once."""
        once = {(type(r).__name__, r.id): r for r in self.disclosed}  # type: ignore[attr-defined]
        default_audit_log().record_disclosure(session, list(once.values()))


class RecordReader:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.graph = HouseholdGraph(session)

    def read(self, person_id: uuid.UUID, on: date, made: datetime) -> MedicaidRecord:
        """The person's record on ``on``, for a file made at ``made``. ``ExchangeRefusedError``
        when it may not be written; ``PersonNotFoundError`` for nobody on record. Whoever writes
        it calls ``disclose``."""
        refuse_production()
        if on > made.astimezone(RHODE_ISLAND).date():
            raise ExchangeRefusedError("the day is still to come")
        me = self.people.resolve(person_id).id
        records = self.people.records_of(me)
        self._only_synthetic(records)
        left_out: Counter[str] = Counter()
        segments = self._segments(records, on, left_out)
        if not segments:
            raise ExchangeRefusedError("no Medicaid or Medicare Savings Program to report that day")
        number = msis_number(self.session, me)
        # The latest on record, whatever the day: a name or birth date is dated from the day it was
        # first reported, which can be after a month that is covered retroactively.
        names = [
            row
            for use in (NameUse.LEGAL, NameUse.PREFERRED)
            for row in self.people.names.as_of(date.max, person_id=me, name_use=use)
        ]
        born = self.people.demographics.as_of(date.max, person_id=me)
        if not born or not any(n.name_use is NameUse.LEGAL for n in names):
            raise ExchangeRefusedError("no legal name or birth date on record")
        record = MedicaidRecord(
            me, number.number, names, born[0], segments=segments, left_out=left_out
        )
        record.homes = list(self._homes(records, on))
        record.phones = self._facts(records, "phone", on)
        record.deaths = self._facts(records, DEATH, on)
        record.disclosed += [number, *names, born[0], *record.phones, *record.deaths]
        record.disclosed += [row for pair in record.homes for row in pair]
        record.disclosed += [segment for segment, _ in segments]
        self._race_ethnicity(record, records, on)
        self._applications(record)
        self._relatives(record, records, on)
        self._coverage(record, records, on)
        self._representatives(record, on)
        return record

    # -- who may be in one -----------------------------------------------------------------

    def _only_synthetic(self, records: set[uuid.UUID]) -> None:
        for row in self.people.identifiers.as_of(
            date.max,
            where=(PersonIdentifier.person_id.in_(records),),
            id_type=IdentifierType.SSN,
        ):
            if not is_synthetic_ssn(self.people.reveal_identifier(row)):
                raise ExchangeRefusedError("only people with synthetic Social Security numbers")

    def _segments(
        self, records: set[uuid.UUID], on: date, left_out: Counter[str]
    ) -> list[tuple[EligibilitySegment, bool]]:
        """Coverage that day, and whether it only goes on until its renewal is decided."""
        rows = self.session.scalars(
            select(EligibilitySegment)
            .where(
                EligibilitySegment.person_id.in_(records),
                EligibilitySegment.program.in_(PROGRAMS),
                func.upper_inf(EligibilitySegment.recorded_period),
                func.lower(EligibilitySegment.period) <= on,
            )
            .order_by(func.lower(EligibilitySegment.period), EligibilitySegment.id)
        )
        renewals = RenewalReader(self.session)
        found = []
        for row in rows:
            goes_on = renewals.goes_on(row, on)
            if not goes_on and row.period.upper is not None and row.period.upper <= on:
                continue
            if self.session.get_one(Determination, row.determination_id).fti:
                left_out["federal_tax_information"] += 1
                continue
            found.append((row, goes_on))
        return found

    # -- the person ------------------------------------------------------------------------

    def _homes(self, records: set[uuid.UUID], on: date) -> Iterator[tuple[Residence, Address]]:
        for home in self.graph.residences.as_of(on, where=(Residence.person_id.in_(records),)):
            at = self.session.get(Address, home.address_id) if home.address_id else None
            if at is not None:  # someone homeless may have none to give
                yield home, at

    def _facts(self, records: set[uuid.UUID], code: str, on: date) -> list[PersonFact]:
        return EvidenceRepository(self.session, PersonFact).as_of(
            on, where=(PersonFact.person_id.in_(records),), fact_type_code=code
        )

    def _race_ethnicity(self, record: MedicaidRecord, records: set[uuid.UUID], on: date) -> None:
        """The latest answer in force that Medicaid asked for. One only SNAP asked for, or that
        doesn't say who did, isn't sent (7 CFR 272.1(c)(1))."""
        found = self._facts(records, "race_ethnicity", on)
        asked = [r for r in found if "medicaid" in (current_attributes(r).get("asked_by") or [])]
        if not asked:
            if found:
                record.left_out["not_asked_by_medicaid"] += 1
            return
        record.race_ethnicity = max(
            asked, key=lambda r: (r.valid_period.lower or date.min, r.recorded_period.lower, r.id)
        )
        record.disclosed.append(record.race_ethnicity)

    # -- the people around them ------------------------------------------------------------

    def _applications(self, record: MedicaidRecord) -> None:
        """Everyone on each application that coverage came from."""
        decided = {s.determination_id for s, _ in record.segments}
        ids = self.session.scalars(
            select(Determination.application_id)
            .where(Determination.id.in_(decided), Determination.application_id.is_not(None))
            .distinct()
        )
        for application_id in sorted(i for i in ids if i is not None):
            rows = list(
                self.session.scalars(
                    select(ApplicationPerson)
                    .where(ApplicationPerson.application_id == application_id)
                    .order_by(ApplicationPerson.position)
                )
            )
            listed = list(dict.fromkeys(self.people.resolve(row.person_id).id for row in rows))
            record.applications.append((application_id, listed))
            record.disclosed += rows

    def _relatives(self, record: MedicaidRecord, records: set[uuid.UUID], on: date) -> None:
        applied_with = {person for _, listed in record.applications for person in listed}
        seen = set()
        for mine in sorted(records):
            for found in self.graph.relationships_of(mine, on):
                other = self.people.resolve(found.person_id).id
                # Said again on a record that was merged into this one.
                if other == record.person_id or (other, found.rel_type) in seen:
                    continue
                seen.add((other, found.rel_type))
                if other not in applied_with:
                    record.left_out["not_on_the_application"] += 1
                    continue
                if found.rel_type in UNRELATED:
                    record.left_out["no_relationship_code"] += 1
                    continue
                names = self.people.names.as_of(date.max, person_id=other, name_use=NameUse.LEGAL)
                if not names:
                    record.left_out["no_name"] += 1
                    continue
                record.relatives.append(Relative(other, found.rel_type, found.fact, names[0]))
                record.disclosed += [found.fact, names[0]]

    # -- coverage from others --------------------------------------------------------------

    def _coverage(self, record: MedicaidRecord, records: set[uuid.UUID], on: date) -> None:
        for row in self._facts(records, "managed_care_enrollment", on):
            plan = self.session.scalar(
                select(ManagedCarePlan.name).where(
                    ManagedCarePlan.plan_id == current_attributes(row)["plan_id"]
                )
            )
            record.managed_care.append((row, plan))
            record.disclosed.append(row)
        record.medicare = EvidenceRepository(self.session, MedicareEntitlement).as_of(
            on, where=(MedicareEntitlement.person_id.in_(records),)
        )
        if record.medicare:
            record.medicare_number = self._medicare_number(records)
        held = EvidenceRepository(self.session, OtherCoverage).as_of(
            on, where=(OtherCoverage.person_id.in_(records),)
        )
        record.other_coverage = [(h, h.policy_holder_person_id in records) for h in held]
        record.disclosed += [*record.medicare, *held]

    def _medicare_number(self, records: set[uuid.UUID]) -> str | None:
        rows = self.people.identifiers.as_of(
            date.max,
            where=(PersonIdentifier.person_id.in_(records),),
            id_type=IdentifierType.MEDICARE_MBI,
        )
        return self.people.reveal_identifier(rows[0]) if rows else None

    # -- representatives -------------------------------------------------------------------

    def _representatives(self, record: MedicaidRecord, on: date) -> None:
        for found in Representatives(self.session).in_force({record.person_id}, on):
            if found.value.program != "medicaid":
                record.left_out["snap_representative"] += 1
                continue
            record.representatives.append((found.row, found.value))
            record.disclosed.append(found.row)
