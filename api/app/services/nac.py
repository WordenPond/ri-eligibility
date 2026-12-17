"""The National Accuracy Clearinghouse (NAC): the daily upload of SNAP participants (#37).

Every State uploads, once each working day, everyone approved to receive SNAP for the month it
uploads in: name, Social Security number, date of birth, the State's id for them, and whether
they are a vulnerable individual (7 CFR 272.18(b)). The NAC uses it to find people who get SNAP
in more than one State in the same month.

There is no connection to the real NAC, and there can't be one from this repository: the only
client is :class:`SyntheticNac`, which refuses any Social Security number outside the synthetic
ranges and refuses to run in production. See docs/architecture/nac.md.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.models.determinations import EligibilitySegment
from app.models.facts import PersonFact
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
)
from app.rules import Program
from app.rules.programs.snap.certification import add_months
from app.services.audit import default_audit_log
from app.services.facts import current_attributes
from app.services.identifiers import is_synthetic_ssn
from app.services.person import PersonService

VULNERABLE = "nac_vulnerable_individual"


class NacRefusedError(Exception):
    """The NAC client would not take the upload. The message never holds a value."""


@dataclass(frozen=True)
class NacParticipant:
    """One active participant, as the NAC receives them (272.18(b)(3)-(4))."""

    participant_id: str  # the State's id: the person's internal UUID, never an identifier
    given_name: str
    family_name: str
    ssn: str | None  # None when there is none yet: 7 CFR 273.6 applies (272.18(b)(4))
    date_of_birth: date
    vulnerable: bool


@dataclass(frozen=True)
class NacUpload:
    sent_on: date
    benefit_month: date  # the first day of the month the participants are approved for
    participants: tuple[NacParticipant, ...]


@dataclass(frozen=True)
class NacReceipt:
    batch_id: uuid.UUID
    accepted: int


@dataclass(frozen=True)
class NacQuery:
    """Who to look for: the matching elements (272.18(b)(3)) and the State's id."""

    participant_id: str
    given_name: str
    family_name: str
    ssn: str
    date_of_birth: date


@dataclass(frozen=True)
class NacMatch:
    match_id: str
    state: str  # where else they get SNAP: never shown or sent to the household (c)(3)(iii)
    months: tuple[date, ...]
    vulnerable: bool  # the other State flagged them (c)(9)


@dataclass(frozen=True)
class OtherStateRecord:
    """What another State uploaded, for the synthetic NAC to match against."""

    state: str
    participant: NacParticipant
    months: tuple[date, ...]


class NacClient(Protocol):
    def upload(self, batch: NacUpload) -> NacReceipt: ...

    def query(self, asked: NacQuery) -> list[NacMatch]: ...

    def initiated(self, match_id: str, on: date) -> None:
        """Tell the other State that resolving the match has begun (272.18(c)(3)(i))."""

    def share(self, match_id: str, resolution: str, on: date) -> None:
        """Tell the other State how the match was resolved (272.18(c)(3)(iv))."""


@dataclass
class SyntheticNac:
    """A stand-in for the NAC that keeps what it is sent in memory. It takes only synthetic
    Social Security numbers, so real ones can never be sent anywhere from here, and it refuses
    to run in production."""

    batches: list[NacUpload] = field(default_factory=list)
    others: list[OtherStateRecord] = field(default_factory=list)  # what other States uploaded
    told: list[tuple[str, str, date]] = field(default_factory=list)  # (match, what, when)
    asked: list[str] = field(default_factory=list)  # the State's ids of whom it was asked about

    def upload(self, batch: NacUpload) -> NacReceipt:
        self._check(p.ssn for p in batch.participants)
        self.batches.append(batch)
        return NacReceipt(uuid.uuid4(), len(batch.participants))

    def query(self, asked: NacQuery) -> list[NacMatch]:
        """A positive match is a record with the same matching elements (272.18(c)(1)): here the
        same number and date of birth, and the same last name, whatever its case."""
        self._check([asked.ssn])
        self.asked.append(asked.participant_id)
        return [
            NacMatch(
                _match_id(asked, other), other.state, other.months, other.participant.vulnerable
            )
            for other in self.others
            if other.participant.ssn == asked.ssn
            and other.participant.date_of_birth == asked.date_of_birth
            and other.participant.family_name.casefold() == asked.family_name.casefold()
        ]

    def initiated(self, match_id: str, on: date) -> None:
        self._check([])
        self.told.append((match_id, "initiated", on))

    def share(self, match_id: str, resolution: str, on: date) -> None:
        self._check([])
        self.told.append((match_id, resolution, on))

    @staticmethod
    def _check(numbers: Iterable[str | None]) -> None:
        if get_settings().is_production:
            raise NacRefusedError("The synthetic NAC does not run in production")
        if any(n is not None and not is_synthetic_ssn(n) for n in numbers):
            raise NacRefusedError("The synthetic NAC takes only synthetic Social Security numbers")


def _match_id(asked: NacQuery, other: OtherStateRecord) -> str:
    """The same id each time the same two records match, and nothing of either in it."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"nac:{asked.participant_id}:{other.state}"))


_SYNTHETIC = SyntheticNac()


def get_nac_client() -> NacClient:
    """The NAC the API talks to: only ever the synthetic one, empty unless a test fills it."""
    return _SYNTHETIC


@dataclass(frozen=True)
class UploadSummary:
    """What was sent, in counts only: this is what may be logged and printed."""

    batch_id: uuid.UUID
    benefit_month: date
    participants: int
    without_number: int
    vulnerable: int
    left_out: int  # approved, but not sent: the NAC can't match them


class NacUploads:
    def __init__(self, session: Session, client: NacClient, people: PersonService | None = None):
        self.session = session
        self.client = client
        self.people = people or PersonService(session)

    def active(self, on: date) -> list[uuid.UUID]:
        """Everyone approved to receive SNAP for the month of ``on``, as on record now
        (272.18(b)(1))."""
        month = on.replace(day=1)
        segments = select(EligibilitySegment.person_id).where(
            EligibilitySegment.program == Program.SNAP,
            func.upper_inf(EligibilitySegment.recorded_period),
            EligibilitySegment.period.overlaps(func.daterange(month, add_months(month, 1), "[)")),
        )
        return sorted(set(self.session.scalars(segments)))

    def upload(self, on: date) -> UploadSummary:
        """Send the NAC everyone active on ``on``, and record that their name, date of birth,
        Social Security number and vulnerable individual answer were disclosed to it. Each number
        is decrypted through ``reveal_identifier``, which records that too."""
        ids = self.active(on)
        people = self.people
        names = {
            n.person_id: n
            for n in people.names.as_of(
                on, where=(PersonName.person_id.in_(ids),), name_use=NameUse.LEGAL
            )
        }
        births = {
            d.person_id: d
            for d in people.demographics.as_of(on, where=(PersonDemographic.person_id.in_(ids),))
        }
        numbers = {
            i.person_id: i
            for i in people.identifiers.as_of(
                on,
                where=(PersonIdentifier.person_id.in_(ids),),
                id_type=IdentifierType.SSN,
            )
        }
        answers = {
            f.person_id: f
            for f in people.session.scalars(
                select(PersonFact).where(
                    PersonFact.person_id.in_(ids),
                    PersonFact.fact_type_code == VULNERABLE,
                    PersonFact.valid_period.contains(on),
                    func.upper_inf(PersonFact.recorded_period),
                )
            )
        }
        sent: list[NacParticipant] = []
        disclosed: list[Base] = []
        for person in ids:
            name, birth = names.get(person), births.get(person)
            if name is None or birth is None:
                continue
            number, answer = numbers.get(person), answers.get(person)
            sent.append(
                NacParticipant(
                    participant_id=str(person),
                    given_name=name.given_name,
                    family_name=name.family_name,
                    ssn=people.reveal_identifier(number) if number else None,
                    date_of_birth=birth.date_of_birth,
                    vulnerable=_vulnerable(answer),
                )
            )
            disclosed += [r for r in (name, birth, number, answer) if r is not None]
        receipt = self.client.upload(NacUpload(on, on.replace(day=1), tuple(sent)))
        default_audit_log().record_disclosure(self.session, disclosed, fields=DISCLOSED)
        return UploadSummary(
            batch_id=receipt.batch_id,
            benefit_month=on.replace(day=1),
            participants=len(sent),
            without_number=sum(1 for p in sent if p.ssn is None),
            vulnerable=sum(1 for p in sent if p.vulnerable),
            left_out=len(ids) - len(sent),
        )


# What leaves for the NAC (272.18(b)(3)-(4)). Field names only, never values.
DISCLOSED: Sequence[str] = (
    "given_name",
    "family_name",
    "date_of_birth",
    "value_ciphertext",
    "attributes.vulnerable",
)


def _vulnerable(answer: PersonFact | None) -> bool:
    """Whether to flag someone: only if they said so, or the State found it (272.18(b)(4)(i)).
    Someone nobody has asked is not flagged, since the upload has to be accurate (b)(5)."""
    return answer is not None and bool(current_attributes(answer).get("vulnerable"))
