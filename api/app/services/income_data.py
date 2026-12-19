"""Electronic income data for MAGI verification (#43): 42 CFR 435.948, 435.949;
docs/architecture/magi-application.md#electronic-income-data.

The State asks its data sources (state wage data, The Work Number) what a person earns before it
asks the person for proof. The only client here is :class:`SyntheticIncomeData`: it answers from
what a test or a demo put in it, takes only synthetic Social Security numbers, so a real one can
never be sent anywhere from here, and refuses to run in production. Never add a client for a real
source without a decision to (#43). Federal tax information (the IRS through the Hub) is never
asked here: what it returns could not be kept outside the ``fti`` schema.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, Protocol

from app.core.config import get_settings
from app.db.temporal import EvidenceSource
from app.services.identifiers import is_synthetic_ssn

DataSource = Literal["swica", "work_number"]
SOURCES: dict[DataSource, EvidenceSource] = {
    "swica": EvidenceSource.SWICA,
    "work_number": EvidenceSource.WORK_NUMBER,
}


class IncomeDataRefusedError(Exception):
    """The source would not be asked: production, or a number that isn't synthetic."""


@dataclass(frozen=True)
class IncomeFound:
    """What a source found for one person: their income a month, and which source said so."""

    monthly_amount: Decimal
    source: DataSource


class IncomeDataClient(Protocol):
    def income(self, ssn: str) -> IncomeFound | None:
        """What the source found for this number, or ``None`` when it has no record of it."""
        ...


@dataclass
class SyntheticIncomeData:
    """A stand-in for the State's income data sources, answering from ``records``: what a test or
    a demo put in it, by synthetic Social Security number. ``asked`` counts the questions, never
    keeping a number."""

    records: dict[str, IncomeFound] = field(default_factory=dict)
    asked: int = 0

    def income(self, ssn: str) -> IncomeFound | None:
        if get_settings().is_production:
            raise IncomeDataRefusedError("The synthetic income data does not run in production")
        if not is_synthetic_ssn(ssn):
            raise IncomeDataRefusedError(
                "The synthetic income data takes only synthetic Social Security numbers"
            )
        self.asked += 1
        return self.records.get(ssn)


_SYNTHETIC = SyntheticIncomeData()


def get_income_data_client() -> IncomeDataClient:
    """The income data the API asks: only ever the synthetic one, empty unless a test fills it."""
    return _SYNTHETIC
