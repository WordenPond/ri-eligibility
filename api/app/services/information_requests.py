"""What was asked for to decide a Medicaid application, and the day it came (#366):
docs/architecture/complete-applications.md.

An application for the groups of 210-RICR-40-00-2 is complete "when all information requested,
including any ancillary required forms and authorizations, are date-marked as received" (section
2.6(A)(5)), and Rhode Island's time to decide it runs from that day. So a worker records each
thing asked for and the day it was received, as the fact ``information_request`` about the person
it concerns, or about the applicant when it is ``everyone``'s. The day the application became
complete is worked out from them, never recorded.

A MAGI application is complete once the questions on it are answered (210-RICR-30-00-3 section
3.1.5(A)(4)), whatever proof is still owed, so nothing is recorded here for one. Nor for a
Medicare Savings Program: the State's table sets no limit for those.

It changes no decision, and it is no evidence of what a document says.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts.types import INFORMATION_REQUEST
from app.models.application import Application, ApplicationPerson
from app.models.facts import PersonFact
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService

# Kinds of material section 2.6(A)(3) says may be needed, and the "ancillary required forms and
# authorizations" of (A)(5).
Item = Literal["identity_or_status", "income", "resources", "coverage", "health", "form"]


class RequestRefusedError(Exception):
    """This can't be recorded: ``code`` says why."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class RequestNotFoundError(LookupError):
    """There is no such application, or no such request on record for it."""


@dataclass(frozen=True)
class Asking:
    """An application something can be asked for, and whom that can concern."""

    application_id: uuid.UUID
    filed_on: date
    applicant: uuid.UUID
    people: tuple[uuid.UUID, ...]


class InformationRequests:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.facts = PersonFactService(session)

    def of_application(self, application_id: uuid.UUID) -> Asking:
        """An EAD or LTSS application, and everyone on it."""
        application = self.session.get(Application, application_id)
        if application is None or application.program is not Program.NON_MAGI_MEDICAID:
            raise RequestNotFoundError(f"no EAD or LTSS application {application_id}")
        people = self.session.scalars(
            select(ApplicationPerson.person_id).where(
                ApplicationPerson.application_id == application_id
            )
        )
        return Asking(
            application_id,
            application.application_date,
            application.applicant_person_id,
            tuple(people),
        )

    def on_record(self, asking: Asking) -> list[PersonFact]:
        """What was asked for, the earliest first."""
        said = PersonFact.attributes
        rows = self.session.scalars(
            select(PersonFact)
            .where(
                PersonFact.fact_type_code == INFORMATION_REQUEST,
                said["application_id"].astext == str(asking.application_id),
                func.upper_inf(PersonFact.recorded_period),
            )
            .order_by(said["asked_on"].astext, func.lower(PersonFact.recorded_period))
        )
        return list(rows)

    def record(
        self,
        asking: Asking,
        item: Item,
        asked_on: date,
        received_on: date | None = None,
        person_id: uuid.UUID | None = None,
    ) -> PersonFact:
        """Record that ``item`` was asked for, about ``person_id`` or, when left out, about
        everyone applying."""
        if person_id is not None and person_id not in asking.people:
            raise RequestRefusedError("not_about_person", "this person is not on it")
        if asked_on < asking.filed_on:
            raise RequestRefusedError("before_start", "the application had not been filed yet")
        _check_days(asked_on, received_on)
        said = {
            "application_id": str(asking.application_id),
            "item": item,
            "everyone": person_id is None,
            "asked_on": asked_on.isoformat(),
            "received_on": received_on.isoformat() if received_on else None,
        }
        about = person_id or asking.applicant
        return self.facts.record(about, INFORMATION_REQUEST, said, _worker(), asked_on)

    def receive(self, asking: Asking, request_id: uuid.UUID, received_on: date) -> PersonFact:
        """Record the day what was asked for came."""
        row = self._find(asking, request_id)
        said: dict[str, Any] = dict(row.attributes)
        if said.get("received_on"):
            raise RequestRefusedError("already_received", "the day it came is on record already")
        _check_days(date.fromisoformat(said["asked_on"]), received_on)
        said["received_on"] = received_on.isoformat()
        return self.facts.correct(row.fact_id, said, _worker())

    def retract(self, asking: Asking, request_id: uuid.UUID) -> None:
        """It was recorded in error. What was believed stays in its history."""
        row = self._find(asking, request_id)
        EvidenceRepository(self.session, PersonFact).retract(row.fact_id, _worker())

    def _find(self, asking: Asking, request_id: uuid.UUID) -> PersonFact:
        for row in self.on_record(asking):
            if row.fact_id == request_id:
                return row
        raise RequestNotFoundError(f"no request {request_id} on record here")


def _check_days(asked_on: date, received_on: date | None) -> None:
    if received_on is not None and received_on < asked_on:
        raise RequestRefusedError("received_before_asked", "it came before it was asked for")
    if max(asked_on, received_on or asked_on) > _today():
        raise RequestRefusedError("future_date", "this is recorded once it happened")


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def _worker() -> Provenance:
    return Provenance(source=EvidenceSource.CASEWORKER, reported_on=_today())


__all__ = [
    "Asking",
    "InformationRequests",
    "Item",
    "RequestNotFoundError",
    "RequestRefusedError",
]
