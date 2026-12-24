"""Where a person lives or gets mail, recorded by a worker (#50)."""

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ResidenceAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line1: Line
    line2: Line | None = None
    city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    state: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    zip5: Annotated[str, StringConstraints(pattern=r"^[0-9]{5}$")]
    zip4: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}$")] | None = None


class ResidenceIn(BaseModel):
    """``kind``: the home, a temporary place, or where mail goes. ``address`` may be left out
    only for a home of someone homeless. It holds from ``valid_from``, ending the one before."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["home", "temporary", "mailing"]
    living_arrangement: Literal[
        "private_residence",
        "nursing_facility",
        "icf_iid",
        "assisted_living",
        "group_home",
        "hospital",
        "shelter",
        "homeless",
        "incarcerated",
        "other",
    ]
    address: ResidenceAddress | None
    valid_from: date
    source: Literal["self_attested", "document", "caseworker"]


class ResidenceOut(BaseModel):
    id: uuid.UUID
    kind: str
    living_arrangement: str
    address: ResidenceAddress | None
    valid_from: date | None
    valid_to: date | None


class ResidencesOut(BaseModel):
    residences: list[ResidenceOut]
