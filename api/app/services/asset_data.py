"""The asset verification system for applications decided by the SSI method (#43): Social Security
Act section 1940; 42 CFR 435.948(a), 435.952(c); docs/architecture/msp-application.md
#electronic-asset-checks.

Each State verifies the resources of aged, blind and disabled applicants by asking financial
institutions electronically (an asset verification system, AVS). The only client here is
:class:`SyntheticAssetData`: it answers from what a test or a demo put in it, by synthetic Social
Security number only, so a real one can never be sent anywhere from here, and it refuses to run in
production. Never add a client for a real source without a decision to (#43). A real AVS is asked
with the person's written authorization (1940(b)), a name and an address too; this stand-in needs
only the number.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from app.core.config import get_settings
from app.services.identifiers import is_synthetic_ssn


class AssetDataRefusedError(Exception):
    """The source would not be asked: production, or a number that isn't synthetic."""


@dataclass(frozen=True)
class AccountFound:
    """One account at a financial institution that names the person as an owner. ``account``
    tells the same account apart when two people own it; it is the source's own reference, never
    an account number."""

    account: str
    balance: Decimal


class AssetDataClient(Protocol):
    def accounts(self, ssn: str) -> list[AccountFound]:
        """The accounts the institutions found for this number: none is an answer."""
        ...


@dataclass
class SyntheticAssetData:
    """A stand-in for an asset verification system, answering from ``records``: what a test or a
    demo put in it, by synthetic Social Security number. ``asked`` counts the questions, never
    keeping a number."""

    records: dict[str, list[AccountFound]] = field(default_factory=dict)
    asked: int = 0

    def accounts(self, ssn: str) -> list[AccountFound]:
        if get_settings().is_production:
            raise AssetDataRefusedError("The synthetic asset data does not run in production")
        if not is_synthetic_ssn(ssn):
            raise AssetDataRefusedError(
                "The synthetic asset data takes only synthetic Social Security numbers"
            )
        self.asked += 1
        return list(self.records.get(ssn, []))


_SYNTHETIC = SyntheticAssetData()


def get_asset_data_client() -> AssetDataClient:
    """The asset data the API asks: only ever the synthetic one, empty unless a test fills it."""
    return _SYNTHETIC
