"""Facts a worker records about a person for the T-MSIS Eligible file (#50):
docs/architecture/tmsis.md#what-a-worker-records."""

import uuid
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class PersonFactIn(BaseModel):
    """``attributes``: as the fact type ``code`` defines them (``app/facts/enrollment.py``);
    ``valid_from``, ``valid_to``: the days it holds, the end exclusive and open if left out;
    ``source``: who said so (``caseworker`` for the State's own records)."""

    model_config = ConfigDict(extra="forbid")

    attributes: dict[str, Any]
    valid_from: date
    valid_to: date | None = None
    source: Literal["self_attested", "document", "caseworker"]


class PersonFactEndIn(BaseModel):
    """``ended_on``: the first day it no longer holds. ``attributes``: what is said with the end
    (for Money Follows the Person, ``ended_reason`` and ``reinstitutionalized_reason``)."""

    model_config = ConfigDict(extra="forbid")

    ended_on: date
    attributes: dict[str, Any] | None = None


class PersonFactOut(BaseModel):
    lineage_id: uuid.UUID
    attributes: dict[str, Any]
    valid_from: date | None
    valid_to: date | None


class PersonFactsOut(BaseModel):
    facts: list[PersonFactOut]
