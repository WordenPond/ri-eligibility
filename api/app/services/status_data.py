"""Electronic verification of citizenship and immigration status for MAGI (#43): 42 CFR 435.949,
435.956(a); 210-RICR-10-00-3 section 3.7(G);
docs/architecture/magi-application.md#electronic-status-checks.

The State asks SSA whether someone is a citizen, and DHS (SAVE, through VLP) about a non-citizen's
status. The only client here is :class:`SyntheticStatusData`: it answers from what a test or a demo
put in it, by synthetic Social Security number only, so a real one can never be sent anywhere from
here, and it refuses to run in production. Never add a client for a real source without a
decision to (#43). The real services are asked with a name, a birth date and a document number
too; this stand-in needs only the number.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from app.core.config import get_settings
from app.db.temporal import EvidenceSource
from app.models.status import CITIZEN_STATUSES, ImmigrationStatus
from app.services.identifiers import is_synthetic_ssn


class StatusDataRefusedError(Exception):
    """The source would not be asked: production, or a number that isn't synthetic."""


@dataclass(frozen=True)
class StatusFound:
    """What the sources found for one person: their status, and since when for a non-citizen."""

    status: ImmigrationStatus
    status_since: date | None = None

    @property
    def source(self) -> EvidenceSource:
        """SSA answers for citizens and nationals, DHS (VLP) for everyone else."""
        return (
            EvidenceSource.FDSH_SSA if self.status in CITIZEN_STATUSES else EvidenceSource.FDSH_VLP
        )


class StatusDataClient(Protocol):
    def status(self, ssn: str) -> StatusFound | None:
        """What the sources found for this number, or ``None`` when they couldn't confirm any."""
        ...


@dataclass
class SyntheticStatusData:
    """A stand-in for SSA and SAVE, answering from ``records``: what a test or a demo put in it,
    by synthetic Social Security number. ``asked`` counts the questions, never keeping a
    number."""

    records: dict[str, StatusFound] = field(default_factory=dict)
    asked: int = 0

    def status(self, ssn: str) -> StatusFound | None:
        if get_settings().is_production:
            raise StatusDataRefusedError("The synthetic status data does not run in production")
        if not is_synthetic_ssn(ssn):
            raise StatusDataRefusedError(
                "The synthetic status data takes only synthetic Social Security numbers"
            )
        self.asked += 1
        return self.records.get(ssn)


_SYNTHETIC = SyntheticStatusData()


def get_status_data_client() -> StatusDataClient:
    """The status data the API asks: only ever the synthetic one, empty unless a test fills it."""
    return _SYNTHETIC
