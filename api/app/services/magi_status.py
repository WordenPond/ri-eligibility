"""Electronic verification of citizenship and immigration status on a MAGI application (#43):
docs/architecture/magi-application.md#electronic-status-checks.

A worker asks SSA and SAVE about everyone on the application whose status isn't verified yet and
who gave a Social Security number (``check_status``). When the sources confirm the status said,
the status record is corrected to ``verified`` by that source, with the date they give for it;
the version before stays in the history. Every check is recorded as the registered fact
``status_check``, so that a status not confirmed has its reasonable opportunity period counted
from that day (210-RICR-10-00-3 section 3.7.1). A status the sources contradict is not replaced:
the worker resolves it with the person (prompt resolution, section 3.7.1(A)(1)). A worker records
documents that prove a status with ``prove_status``. Recording decides nothing; the worker decides
again. Callers own the transaction.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.person import IdentifierType, PersonIdentifier
from app.models.status import ImmigrationStatusFact
from app.notices.snap import RHODE_ISLAND
from app.services.application_proof import NothingToProveError, NotOnApplicationError
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.magi_applications import MagiApplicationService
from app.services.person import PersonService
from app.services.renewal_checks import RenewalChecks
from app.services.status_data import StatusDataClient

log = get_logger(__name__)

CHECK = "status_check"


@dataclass(frozen=True)
class StatusChecked:
    """How many people were asked about, how many statuses the sources confirmed, and how many
    couldn't be asked for want of a Social Security number. ``rows``: what was read and
    written, for the audit log."""

    asked: int
    confirmed: int
    without_ssn: int
    rows: list[Base]


class MagiStatusService:
    def __init__(self, session: Session, client: StatusDataClient) -> None:
        self.session = session
        self.client = client
        self.applications = MagiApplicationService(session)
        self.people = PersonService(session)
        self.facts = PersonFactService(session)

    def check_status(self, application_id: uuid.UUID, month: date | None = None) -> StatusChecked:
        """Ask the sources about each person whose status on the application date isn't verified
        and who has a Social Security number, for ``month`` (``RenewalChecks``). Raises
        ``ApplicationNotFoundError``."""
        application, listed = self.applications.get(application_id)
        on = application.application_date
        today = datetime.now(RHODE_ISLAND).date()
        asked = confirmed = without = 0
        rows: list[Base] = [application, *listed]
        for person in listed:
            said = self._status(person.person_id, on)
            if said is None or said.verification_status is VerificationStatus.VERIFIED:
                continue
            number = self._number(person.person_id, on)
            if number is None:
                without += 1
                continue
            rows += [said, number]
            found = self.client.status(self.people.reveal_identifier(number))
            asked += 1
            if found is None:
                result = "no_record"
            elif found.status is said.status:
                result = "confirmed"
                confirmed += 1
                proved = Provenance(
                    source=found.source,
                    verification_status=VerificationStatus.VERIFIED,
                    reported_on=today,
                )
                since = found.status_since or said.status_granted_on
                rows.append(
                    self.applications.status.immigration.correct(
                        said.fact_id, proved, status_granted_on=since
                    )
                )
            else:
                result = "not_confirmed"
            rows.append(
                self.facts.record(
                    person.person_id,
                    CHECK,
                    {"asked_on": today.isoformat(), "found": result},
                    Provenance(
                        source=EvidenceSource.FDSH_VLP,
                        verification_status=VerificationStatus.VERIFIED,
                        reported_on=today,
                    ),
                    on,
                )
            )
        if asked:
            everyone = [p.person_id for p in listed]
            checks = RenewalChecks(self.session)
            rows += checks.record(application, everyone, month, "status", today)
        log.info("magi_status_checked", application_id=str(application.id))
        return StatusChecked(asked, confirmed, without, rows)

    def prove_status(self, application_id: uuid.UUID, person_id: uuid.UUID) -> list[Base]:
        """Record that documents prove the status ``person_id`` said they have (section 3.7(G)(1);
        42 CFR 435.407): the status on the application date is corrected to the same,
        ``verified`` by ``document``. Raises ``ApplicationNotFoundError``,
        ``NotOnApplicationError`` or ``NothingToProveError``."""
        application, listed = self.applications.get(application_id)
        if person_id not in {p.person_id for p in listed}:
            raise NotOnApplicationError("The person isn't on this application")
        said = self._status(person_id, application.application_date)
        if said is None or said.verification_status is VerificationStatus.VERIFIED:
            raise NothingToProveError("No status on record that isn't proved already")
        shown = Provenance(
            source=EvidenceSource.DOCUMENT,
            verification_status=VerificationStatus.VERIFIED,
            reported_on=datetime.now(RHODE_ISLAND).date(),
        )
        row = self.applications.status.immigration.correct(said.fact_id, shown)
        log.info("magi_status_proved", application_id=str(application.id))
        return [application, row]

    def _status(self, person: uuid.UUID, on: date) -> ImmigrationStatusFact | None:
        found = self.applications.status.immigration.as_of(on, person_id=person)
        return found[0] if found else None

    def _number(self, person: uuid.UUID, on: date) -> PersonIdentifier | None:
        numbers = self.people.identifiers.as_of(
            on, where=(PersonIdentifier.person_id == person,), id_type=IdentifierType.SSN
        )
        return numbers[0] if numbers else None
