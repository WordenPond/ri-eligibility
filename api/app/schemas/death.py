"""A person's death (#52): docs/architecture/death.md."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

# How the worker knows: a death certificate or other document, their own finding, someone who
# knows (a facility, family), or SSA's data.
Source = Literal["document", "caseworker", "collateral_contact", "ssa_sves"]


class DeathIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    died_on: date
    reported_by: Literal["ssa", "vital_records", "facility", "family", "other"]
    source: Source


class DeathOut(BaseModel):
    """Only the record's id: nothing about the person is sent back."""

    lineage_id: uuid.UUID


class DeathRetractionIn(BaseModel):
    """The death was reported in error: the person is alive. ``source`` is what shows it."""

    model_config = ConfigDict(extra="forbid")

    source: Source
