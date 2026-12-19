"""Unemployment and TANF benefit data for SNAP (#43): 7 CFR 272.8(a)(1)(iv), (2)(i),
273.2(f)(9)(iii); docs/architecture/snap-answers.md#electronic-income-checks.

The State asks the agencies that administer unemployment insurance and TANF (RI Works) what they pay
a person. The only client here is :class:`SyntheticStateBenefitData`: it answers from what a test or
a demo put in it, by synthetic Social Security number only, so a real one can never be sent anywhere
from here, and it refuses to run in production. Never add a client for a real source without a
decision to (#43).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from app.core.config import get_settings
from app.services.identifiers import is_synthetic_ssn


class StateBenefitDataRefusedError(Exception):
    """The source would not be asked: production, or a number that isn't synthetic."""


@dataclass(frozen=True)
class StateBenefitsFound:
    """What is paid to the person: unemployment insurance a week, and TANF a month."""

    unemployment_weekly: Decimal = Decimal(0)
    tanf_monthly: Decimal = Decimal(0)


class StateBenefitDataClient(Protocol):
    def benefits(self, ssn: str) -> StateBenefitsFound | None:
        """What is paid to this number, or ``None`` when neither agency has a record of it."""
        ...


@dataclass
class SyntheticStateBenefitData:
    """A stand-in for both agencies, answering from ``records``: what a test or a demo put in it,
    by synthetic Social Security number. ``asked`` counts the questions, never keeping a number."""

    records: dict[str, StateBenefitsFound] = field(default_factory=dict)
    asked: int = 0

    def benefits(self, ssn: str) -> StateBenefitsFound | None:
        if get_settings().is_production:
            raise StateBenefitDataRefusedError(
                "The synthetic state benefit data does not run in production"
            )
        if not is_synthetic_ssn(ssn):
            raise StateBenefitDataRefusedError(
                "The synthetic state benefit data takes only synthetic Social Security numbers"
            )
        self.asked += 1
        return self.records.get(ssn)


_SYNTHETIC = SyntheticStateBenefitData()


def get_state_benefit_data_client() -> StateBenefitDataClient:
    """The benefit data the API asks: only ever the synthetic one, empty unless a test fills it."""
    return _SYNTHETIC
