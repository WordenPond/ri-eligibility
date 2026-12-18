"""Electronic income data and reasonable explanations on a MAGI application (#43):
docs/architecture/magi-application.md#electronic-income-data.

A worker asks the State's income data sources about everyone on the application who gave a
Social Security number (``check_income``). What each source found is recorded as the registered
fact ``income_data``, valid from the application date, beside the income the person reported,
never in place of it: ``magi.income_compatibility`` compares the two when the application is
decided. Someone without a number isn't asked, so their household isn't compared and its income
waits for proof. A worker records the reasonable explanation an applicant gave for a difference
with ``explain``. Recording decides nothing; the worker decides again. Callers own the
transaction.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application
from app.models.person import IdentifierType, PersonIdentifier
from app.rules.programs.magi.verification import Explanation
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.income_data import SOURCES, IncomeDataClient
from app.services.magi_applications import MagiApplicationService
from app.services.person import PersonService

log = get_logger(__name__)

DATA = "income_data"
EXPLANATION = "income_explanation"
NONE_FOUND = EvidenceSource.SWICA  # the State's own wage records, which found nothing


class NotOnApplicationError(Exception):
    """The person isn't on the application."""


class NothingToProveError(Exception):
    """The person has no income on record on the application date that isn't proved already."""


@dataclass(frozen=True)
class IncomeChecked:
    """How many people were asked about, how many had a record, and how many couldn't be asked
    for want of a Social Security number. ``rows``: what was read and written, for the audit
    log."""

    asked: int
    found: int
    without_ssn: int
    rows: list[Base]


class MagiVerificationService:
    def __init__(self, session: Session, client: IncomeDataClient) -> None:
        self.session = session
        self.client = client
        self.applications = MagiApplicationService(session)
        self.people = PersonService(session)
        self.facts = PersonFactService(session)

    def check_income(self, application_id: uuid.UUID) -> IncomeChecked:
        """Ask the income data sources about each person on the application with a Social
        Security number, and record what they found. Raises ``ApplicationNotFoundError``."""
        application, listed = self.applications.get(application_id)
        today = datetime.now(UTC).date()
        asked = found = without = 0
        rows: list[Base] = [application, *listed]
        for person in listed:
            number = self._number(person.person_id, application)
            if number is None:
                without += 1
                continue
            rows.append(number)
            answer = self.client.income(self.people.reveal_identifier(number))
            asked += 1
            found += answer is not None
            amount = answer.monthly_amount if answer is not None else Decimal(0)
            source = SOURCES[answer.source] if answer is not None else NONE_FOUND
            rows.append(
                self.facts.record(
                    person.person_id,
                    DATA,
                    {"monthly_amount": str(amount), "asked_on": today.isoformat()},
                    Provenance(
                        source=source,
                        verification_status=VerificationStatus.VERIFIED,
                        reported_on=today,
                    ),
                    application.application_date,
                )
            )
        log.info("magi_income_checked", application_id=str(application.id))
        return IncomeChecked(asked, found, without, rows)

    def explain(
        self, application_id: uuid.UUID, person_id: uuid.UUID, explanation: Explanation
    ) -> list[Base]:
        """Record the reasonable explanation ``person_id`` gave for a difference in income.
        Raises ``ApplicationNotFoundError``, or ``NotOnApplicationError``."""
        application, listed = self.applications.get(application_id)
        if person_id not in {p.person_id for p in listed}:
            raise NotOnApplicationError("The person isn't on this application")
        today = datetime.now(UTC).date()
        row = self.facts.record(
            person_id,
            EXPLANATION,
            {"explanation": explanation.value},
            Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=today),
            application.application_date,
        )
        log.info("magi_income_explained", application_id=str(application.id))
        return [application, row]

    def prove_income(self, application_id: uuid.UUID, person_id: uuid.UUID) -> list[Base]:
        """Record that documents prove the income ``person_id`` reported on the application date
        (210-RICR-30-00-5.12(A)): each item not proved yet is corrected to the same amounts,
        ``verified`` by ``document``. Raises ``ApplicationNotFoundError``,
        ``NotOnApplicationError`` or ``NothingToProveError``."""
        application, listed = self.applications.get(application_id)
        if person_id not in {p.person_id for p in listed}:
            raise NotOnApplicationError("The person isn't on this application")
        on = application.application_date
        unproved = [
            row
            for row in self.applications.finances.income.as_of(on, person_id=person_id)
            if row.verification_status is not VerificationStatus.VERIFIED
        ]
        if not unproved:
            raise NothingToProveError("No income on record that isn't proved already")
        today = datetime.now(UTC).date()
        shown = Provenance(
            source=EvidenceSource.DOCUMENT,
            verification_status=VerificationStatus.VERIFIED,
            reported_on=today,
        )
        rows: list[Base] = [application]
        rows += [self.applications.finances.income.correct(r.fact_id, shown) for r in unproved]
        log.info("magi_income_proved", application_id=str(application.id))
        return rows

    def _number(self, person: uuid.UUID, application: Application) -> PersonIdentifier | None:
        """The person's Social Security number on record on the application date."""
        numbers = self.people.identifiers.as_of(
            application.application_date,
            where=(PersonIdentifier.person_id == person,),
            id_type=IdentifierType.SSN,
        )
        return numbers[0] if numbers else None
