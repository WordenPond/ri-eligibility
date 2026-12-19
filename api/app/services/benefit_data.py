"""Social Security benefit data for applications decided by the SSI method (#43): 42 CFR
435.948(a)(2), 435.949; docs/architecture/msp-application.md#electronic-income-checks.

The State asks the Social Security Administration (through the Hub, or SVES and SOLQ) what Social
Security and SSI a person gets before it asks them for an award letter. The only client here is
:class:`SyntheticBenefitData`: it answers from what a test or a demo put in it, by synthetic Social
Security number only, so a real one can never be sent anywhere from here, and it refuses to run in
production. Never add a client for a real source without a decision to (#43).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from app.core.config import get_settings
from app.services.identifiers import is_synthetic_ssn


class BenefitDataRefusedError(Exception):
    """The source would not be asked: production, or a number that isn't synthetic."""


@dataclass(frozen=True)
class BenefitsFound:
    """What SSA pays the person a month: Social Security (retirement, survivors or disability)
    and SSI."""

    social_security: Decimal = Decimal(0)
    ssi: Decimal = Decimal(0)


class BenefitDataClient(Protocol):
    def benefits(self, ssn: str) -> BenefitsFound | None:
        """What SSA pays this number, or ``None`` when it has no record of it."""
        ...


@dataclass
class SyntheticBenefitData:
    """A stand-in for SSA, answering from ``records``: what a test or a demo put in it, by
    synthetic Social Security number. ``asked`` counts the questions, never keeping a number."""

    records: dict[str, BenefitsFound] = field(default_factory=dict)
    asked: int = 0

    def benefits(self, ssn: str) -> BenefitsFound | None:
        if get_settings().is_production:
            raise BenefitDataRefusedError("The synthetic benefit data does not run in production")
        if not is_synthetic_ssn(ssn):
            raise BenefitDataRefusedError(
                "The synthetic benefit data takes only synthetic Social Security numbers"
            )
        self.asked += 1
        return self.records.get(ssn)


_SYNTHETIC = SyntheticBenefitData()


def get_benefit_data_client() -> BenefitDataClient:
    """The benefit data the API asks: only ever the synthetic one, empty unless a test fills it."""
    return _SYNTHETIC
