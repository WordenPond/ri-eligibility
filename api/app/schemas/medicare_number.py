"""A person's Medicare Beneficiary Identifier (#50): docs/architecture/tmsis.md."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr


class MedicareNumberIn(BaseModel):
    """``source``: the Medicare card or a letter from CMS or SSA seen (``document``), the
    State's data exchange with CMS (``cms_mma``), both of which verify it, or what the person
    said (``self_attested``)."""

    model_config = ConfigDict(extra="forbid")

    number: SecretStr
    source: Literal["document", "cms_mma", "self_attested"]


class MedicareNumberOut(BaseModel):
    """What was recorded, never the number: ``changed`` is false when it was already on
    record."""

    model_config = ConfigDict(extra="forbid")

    changed: bool
    verified: bool
