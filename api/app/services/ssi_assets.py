"""Asking an asset verification system about the people on an MSP, EAD or LTSS application (#43):
docs/architecture/msp-application.md#electronic-asset-checks.

A worker asks the AVS about everyone on the application, applying or a spouse whose resources
count, who gave a Social Security number (``check_assets``). What it found is recorded as the
registered fact ``asset_data``, valid from the application date, beside the resources the person
reported, never in place of them: ``abd.resource_compatibility`` compares the two when the
application is decided. Someone without a number isn't asked, so nothing is compared and the
resources wait for documents. Recording decides nothing; the worker decides again. Callers own
the transaction.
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
from app.services.asset_data import AssetDataClient
from app.services.evidence import Provenance
from app.services.renewal_checks import RenewalChecks
from app.services.ssi_applications import ASSET_DATA, ApplicationService

log = get_logger(__name__)


@dataclass(frozen=True)
class AssetsChecked:
    """How many people were asked about, how many couldn't be for want of a Social Security
    number. ``rows``: what was read and written, for the audit log."""

    asked: int
    without_ssn: int
    rows: list[Base]


class SsiAssetService:
    def __init__(self, applications: ApplicationService[Any, Any], client: AssetDataClient):
        self.applications = applications
        self.client = client

    def check_assets(self, application_id: uuid.UUID, month: date | None = None) -> AssetsChecked:
        """Ask the AVS about each person on the application with a Social Security number on
        the application date, for ``month`` (``RenewalChecks``). Raises
        ``ApplicationNotFoundError``, or the client's ``AssetDataRefusedError`` before
        anything is recorded."""
        application, listed = self.applications.get(application_id)
        on = application.application_date
        today = datetime.now(RHODE_ISLAND).date()
        found = Provenance(
            source=EvidenceSource.AVS,
            verification_status=VerificationStatus.VERIFIED,
            reported_on=today,
        )
        people = self.applications.people
        asked = without = 0
        rows: list[Base] = [application, *listed]
        for person in listed:
            number = self._number(person.person_id, on)
            if number is None:
                without += 1
                continue
            accounts = self.client.accounts(people.reveal_identifier(number))
            asked += 1
            balances = {a.account: str(a.balance) for a in accounts}
            rows += [
                number,
                self.applications.answers.record(
                    person.person_id,
                    ASSET_DATA,
                    {"balances": balances, "asked_on": today.isoformat()},
                    found,
                    on,
                ),
            ]
        if asked:
            everyone = [p.person_id for p in listed]
            checks = RenewalChecks(self.applications.session)
            rows += checks.record(application, everyone, month, "assets", today)
        log.info("assets_checked", application_id=str(application.id))
        return AssetsChecked(asked=asked, without_ssn=without, rows=rows)

    def _number(self, person: uuid.UUID, on: date) -> PersonIdentifier | None:
        numbers = self.applications.people.identifiers.as_of(
            on, where=(PersonIdentifier.person_id == person,), id_type=IdentifierType.SSN
        )
        return numbers[0] if numbers else None
