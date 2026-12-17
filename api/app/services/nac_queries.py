"""Queries of the National Accuracy Clearinghouse about the people on a SNAP application (#37).

A State queries the NAC at application, recertification and when someone joins the household,
once their Social Security number, the household's residency and the applicant's identity are
verified (7 CFR 272.18(c)(2)). Each query and each match is recorded as a ``nac_query`` fact from
the source ``nac``, unverified: nothing it says counts against anyone until it is verified
((c)(3)(ii)). Resolving a match starts the day it is found, when the other State is told so, well
within the 10 days of (c)(3)(i). See docs/architecture/nac.md.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application, ApplicationPerson, SnapJoined
from app.models.facts import PersonFact
from app.models.household import Residence, ResidenceType
from app.models.person import IdentifierType, NameUse, PersonDemographic, PersonIdentifier
from app.rules import Program
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.nac import NacClient, NacQuery
from app.services.person import PersonService

QUERY = "nac_query"
NAC = Provenance(source=EvidenceSource.NAC)
WORKER = Provenance(source=EvidenceSource.CASEWORKER)  # who resolves a match
Event = Literal["application", "member_add"]
Waiting = Literal["ssn", "identity", "residency"]
Resolution = Literal["not_duplicate", "duplicate"]

# What a query sends the NAC (272.18(b)(3)). Field names only, never values.
SENT: Sequence[str] = ("given_name", "family_name", "date_of_birth", "value_ciphertext")


class NacQueryError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class PersonQueries:
    """Where the queries about one person stand. ``waiting_for``: what has to be verified
    before they can be queried, if they haven't been."""

    person_id: uuid.UUID
    event: Event
    query: PersonFact | None = None
    waiting_for: list[Waiting] = field(default_factory=list)


@dataclass
class Queried:
    people: list[PersonQueries]
    rows: list[Base]  # what the response discloses, for the audit log
    sent: list[Base]  # what was sent to the NAC, for the audit log


class NacQueries:
    def __init__(self, session: Session, client: NacClient) -> None:
        self.session = session
        self.client = client
        self.people = PersonService(session)
        self.facts = PersonFactService(session)

    def _application(self, application_id: uuid.UUID) -> Application:
        found = self.session.get(Application, application_id)
        if found is None or found.program is not Program.SNAP:
            raise NacQueryError("not_found", "No such SNAP application")
        return found

    def _events(self, application: Application) -> list[tuple[uuid.UUID, Event]]:
        """Everyone on the application, then everyone who joined, in order."""
        listed = self.session.scalars(
            select(ApplicationPerson.person_id)
            .where(ApplicationPerson.application_id == application.id)
            .order_by(ApplicationPerson.position)
        )
        joined = self.session.scalars(
            select(SnapJoined.person_id)
            .where(SnapJoined.application_id == application.id)
            .order_by(SnapJoined.since, SnapJoined.created_at)
        )
        events: list[tuple[uuid.UUID, Event]] = [(p, "application") for p in listed]
        events += [(p, "member_add") for p in joined]
        return events

    def _recorded(self, application: Application) -> dict[tuple[uuid.UUID, str], PersonFact]:
        rows = self.session.scalars(
            select(PersonFact).where(
                PersonFact.fact_type_code == QUERY,
                PersonFact.attributes["application_id"].astext == str(application.id),
                func.upper_inf(PersonFact.recorded_period),
            )
        )
        return {(r.person_id, str(current_attributes(r)["event"])): r for r in rows}

    def _household_waits_for(self, application: Application, on: date) -> list[Waiting]:
        """What has to be verified about the household before anyone is queried: the
        applicant's identity (273.2(f)(1)(vii)) and residency ((f)(1)(vi))."""
        applicant = application.applicant_person_id
        verified = VerificationStatus.VERIFIED
        identity = self.session.scalars(
            select(PersonFact).where(
                PersonFact.person_id == applicant,
                PersonFact.fact_type_code == "identity",
                PersonFact.valid_period.contains(on),
                func.upper_inf(PersonFact.recorded_period),
            )
        ).all()
        homes = self.session.scalars(
            select(Residence).where(
                Residence.person_id == applicant,
                Residence.residence_type == ResidenceType.HOME,
                Residence.valid_period.contains(on),
                func.upper_inf(Residence.recorded_period),
            )
        ).all()
        waits: list[Waiting] = []
        if not any(f.verification_status is verified for f in identity):
            waits.append("identity")
        if not any(h.verification_status is verified for h in homes):
            waits.append("residency")
        return waits

    def status(self, application_id: uuid.UUID, on: date) -> Queried:
        """Where the queries about everyone on the application stand, without querying."""
        return self._run(application_id, on, ask=False)

    def query(self, application_id: uuid.UUID, on: date) -> Queried:
        """Query the NAC about everyone on the application who can be and hasn't been."""
        return self._run(application_id, on, ask=True)

    def _run(self, application_id: uuid.UUID, on: date, *, ask: bool) -> Queried:
        application = self._application(application_id)
        recorded = self._recorded(application)
        household = self._household_waits_for(application, on)
        found: list[PersonQueries] = []
        rows: list[Base] = []
        sent: list[Base] = []
        for person, event in self._events(application):
            standing = PersonQueries(person, event, recorded.get((person, event)))
            if standing.query is None:
                number = self._verified_number(person, on)
                standing.waiting_for = household + ([] if number else ["ssn"])
                if ask and not standing.waiting_for and number is not None:
                    standing.query, shown = self._ask(application, person, event, number, on)
                    sent += shown
            if standing.query is not None:
                rows.append(standing.query)
            found.append(standing)
        return Queried(found, rows, sent)

    def _verified_number(self, person: uuid.UUID, on: date) -> PersonIdentifier | None:
        numbers = self.people.identifiers.as_of(
            on,
            where=(PersonIdentifier.person_id == person,),
            id_type=IdentifierType.SSN,
        )
        return next(
            (n for n in numbers if n.verification_status is VerificationStatus.VERIFIED), None
        )

    def _ask(
        self,
        application: Application,
        person: uuid.UUID,
        event: Event,
        number: PersonIdentifier,
        on: date,
    ) -> tuple[PersonFact | None, list[Base]]:
        """Query about one person and record what came back. Someone without a legal name or a
        date of birth can't be matched, so is not queried."""
        names = self.people.names.as_of(on, person_id=person, name_use=NameUse.LEGAL)
        births = self.people.demographics.as_of(on, where=(PersonDemographic.person_id == person,))
        if not names or not births:
            return None, []
        name, birth = names[-1], births[-1]
        matches = self.client.query(
            NacQuery(
                participant_id=str(person),
                given_name=name.given_name,
                family_name=name.family_name,
                ssn=self.people.reveal_identifier(number),
                date_of_birth=birth.date_of_birth,
            )
        )
        for match in matches:
            self.client.initiated(match.match_id, on)
        row = self.facts.record(
            person,
            QUERY,
            {
                "application_id": str(application.id),
                "event": event,
                "queried_on": on.isoformat(),
                "matches": [
                    {
                        "match_id": m.match_id,
                        "state": m.state,
                        "months": [month.isoformat() for month in m.months],
                        "vulnerable": m.vulnerable,
                        "initiated_on": on.isoformat(),
                    }
                    for m in matches
                ],
            },
            NAC,
            on,
        )
        return row, [name, birth, number]

    def resolve(
        self,
        application_id: uuid.UUID,
        person_id: uuid.UUID,
        match_id: str,
        resolution: Resolution,
        resolved_on: date,
        today: date,
    ) -> PersonFact:
        """Record how a match was resolved, and share it with the other State at once
        (272.18(c)(3)(iv)). Whether it is a duplicate is for the worker to find, from what they
        verified; this records it and nothing more. A resolution can be corrected."""
        application = self._application(application_id)
        queries = [r for (p, _), r in self._recorded(application).items() if p == person_id]
        for row in queries:
            attributes = current_attributes(row)
            matches = attributes["matches"]
            match = next((m for m in matches if m["match_id"] == match_id), None)
            if match is None:
                continue
            if resolved_on < date.fromisoformat(str(attributes["queried_on"])):
                raise NacQueryError("before_query", "A match can't be resolved before it was found")
            if resolved_on > today:
                raise NacQueryError("in_future", "Say when it was resolved, not when it will be")
            self.client.share(match_id, resolution, today)
            match |= {
                "resolution": resolution,
                "resolved_on": resolved_on.isoformat(),
                "shared_on": today.isoformat(),
            }
            return self.facts.correct(row.fact_id, attributes, WORKER)
        raise NacQueryError("not_found", "No such match about this person on this application")
