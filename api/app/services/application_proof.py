"""Documents that prove what an application reported (#43): docs/architecture/msp-application.md
#proof-of-income-and-resources, magi-application.md#electronic-income-data.

When electronic data can't verify what a person said, or isn't compatible with it, the agency
asks for documents (42 CFR 435.952(c)(2)). A worker who has them records that they prove what
was reported: every item on the application date that isn't proved yet is corrected to the same
amounts, ``verified`` by ``document``, so what the person said stays in its history. Recording
decides nothing; the worker decides again. Shared by every application decided from evidence
(MAGI, MSP, EAD and LTSS). Callers own the transaction.
"""

import uuid
from datetime import datetime
from typing import Any

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application
from app.notices.snap import RHODE_ISLAND
from app.services.evidence import Provenance
from app.services.ssi_applications import ApplicationService

log = get_logger(__name__)


class NotOnApplicationError(Exception):
    """The person isn't on the application."""


class NothingToProveError(Exception):
    """The person has nothing of that kind on record on the application date that isn't proved
    already."""


def _shown() -> Provenance:
    return Provenance(
        source=EvidenceSource.DOCUMENT,
        verification_status=VerificationStatus.VERIFIED,
        reported_on=datetime.now(RHODE_ISLAND).date(),
    )


class ApplicationProof:
    """Record documents for the applications ``applications`` decides."""

    def __init__(self, applications: ApplicationService[Any, Any]) -> None:
        self.applications = applications
        self.finances = applications.finances

    def _application(self, application_id: uuid.UUID, person_id: uuid.UUID) -> Application:
        application, listed = self.applications.get(application_id)
        if person_id not in {p.person_id for p in listed}:
            raise NotOnApplicationError("The person isn't on this application")
        return application

    def prove_income(self, application_id: uuid.UUID, person_id: uuid.UUID) -> list[Base]:
        """Documents prove the income ``person_id`` reported, such as pay stubs or an award
        letter. Raises ``ApplicationNotFoundError``, ``NotOnApplicationError`` or
        ``NothingToProveError``."""
        application = self._application(application_id, person_id)
        unproved = [
            row
            for row in self.finances.income.as_of(application.application_date, person_id=person_id)
            if row.verification_status is not VerificationStatus.VERIFIED
        ]
        if not unproved:
            raise NothingToProveError("No income on record that isn't proved already")
        shown = _shown()
        rows: list[Base] = [application]
        rows += [self.finances.income.correct(r.fact_id, shown) for r in unproved]
        log.info("income_proved", application_id=str(application.id))
        return rows

    def prove_resources(self, application_id: uuid.UUID, person_id: uuid.UUID) -> list[Base]:
        """Documents prove the value of the resources ``person_id`` owns, alone or with someone
        else, such as a bank statement or a deed. Raises ``ApplicationNotFoundError``,
        ``NotOnApplicationError`` or ``NothingToProveError``."""
        application = self._application(application_id, person_id)
        on = application.application_date
        owned = {
            share.resource_id for share in self.finances.ownership.as_of(on, person_id=person_id)
        }
        unproved = [
            row
            for resource in sorted(owned)
            if (row := self.finances.valuation(resource, on)) is not None
            and row.verification_status is not VerificationStatus.VERIFIED
        ]
        if not unproved:
            raise NothingToProveError("No resource on record that isn't proved already")
        shown = _shown()
        rows: list[Base] = [application]
        rows += [self.finances.valuations.correct(r.fact_id, shown) for r in unproved]
        log.info("resources_proved", application_id=str(application.id))
        return rows
