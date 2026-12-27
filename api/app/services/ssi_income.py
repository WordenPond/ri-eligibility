"""Asking wage data and SSA about the people on an MSP, EAD or LTSS application (#43):
docs/architecture/msp-application.md#electronic-income-checks.

A worker asks the State's wage data (state wage records, The Work Number) and the Social Security
Administration about everyone on the application, applying or a spouse whose income counts, who
gave a Social Security number (``check_income``). What they found is recorded as the registered
facts ``income_data`` (wages) and ``benefit_data`` (Social Security and SSI), valid from the
application date, beside the income the person reported, never in place of it:
``abd.income_compatibility`` compares the two when the application is decided. Someone without a
number isn't asked, so nothing is compared and their income waits for documents. Recording decides
nothing; the worker decides again. Callers own the transaction.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.person import IdentifierType, PersonIdentifier
from app.notices.snap import RHODE_ISLAND
from app.services.benefit_data import BenefitDataClient
from app.services.evidence import Provenance
from app.services.income_data import SOURCES, IncomeDataClient
from app.services.renewal_checks import RenewalChecks
from app.services.ssi_applications import BENEFIT_DATA, INCOME_DATA, ApplicationService

log = get_logger(__name__)
NONE_FOUND = EvidenceSource.SWICA  # the State's own wage records, which found nothing


@dataclass(frozen=True)
class IncomeChecked:
    """How many people were asked about, how many couldn't be for want of a Social Security
    number. ``rows``: what was read and written, for the audit log."""

    asked: int
    without_ssn: int
    rows: list[Base]


class SsiIncomeService:
    def __init__(
        self,
        applications: ApplicationService[Any, Any],
        wages: IncomeDataClient,
        benefits: BenefitDataClient,
    ):
        self.applications = applications
        self.wages = wages
        self.benefits = benefits

    def check_income(self, application_id: uuid.UUID, month: date | None = None) -> IncomeChecked:
        """Ask wage data and SSA about each person on the application with a Social Security
        number on the application date, for ``month`` (``RenewalChecks``). Raises
        ``ApplicationNotFoundError``, or a client's refusal before anything is recorded."""
        application, listed = self.applications.get(application_id)
        on = application.application_date
        today = datetime.now(RHODE_ISLAND).date()
        people = self.applications.people
        facts = self.applications.answers
        asked = without = 0
        rows: list[Base] = [application, *listed]
        for person in listed:
            number = self._number(person.person_id, on)
            if number is None:
                without += 1
                continue
            ssn = people.reveal_identifier(number)
            earned = self.wages.income(ssn)
            paid = self.benefits.benefits(ssn)
            asked += 1
            wages = {
                "monthly_amount": str(earned.monthly_amount) if earned else "0",
                "asked_on": today.isoformat(),
            }
            benefits = {
                "social_security": str(paid.social_security) if paid else "0",
                "ssi": str(paid.ssi) if paid else "0",
                "asked_on": today.isoformat(),
            }
            rows += [
                number,
                facts.record(
                    person.person_id,
                    INCOME_DATA,
                    wages,
                    _found(SOURCES[earned.source] if earned else NONE_FOUND, today),
                    on,
                ),
                facts.record(
                    person.person_id,
                    BENEFIT_DATA,
                    benefits,
                    _found(EvidenceSource.SSA_SVES, today),
                    on,
                ),
            ]
        if asked:
            everyone = [p.person_id for p in listed]
            checks = RenewalChecks(self.applications.session)
            rows += checks.record(application, everyone, month, "income", today)
        log.info("ssi_income_checked", application_id=str(application.id))
        return IncomeChecked(asked=asked, without_ssn=without, rows=rows)

    def _number(self, person: uuid.UUID, on: date) -> PersonIdentifier | None:
        numbers = self.applications.people.identifiers.as_of(
            on, where=(PersonIdentifier.person_id == person,), id_type=IdentifierType.SSN
        )
        return numbers[0] if numbers else None


def _found(source: EvidenceSource, today: date) -> Provenance:
    return Provenance(
        source=source, verification_status=VerificationStatus.VERIFIED, reported_on=today
    )
