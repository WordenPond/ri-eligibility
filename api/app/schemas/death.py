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


class DecidedOut(BaseModel):
    """One application decided for the month after the death, or why it couldn't be yet."""

    application_id: uuid.UUID
    month: date
    determination_ids: list[uuid.UUID]
    waiting: str | None


class DeathOut(BaseModel):
    """The record's id, and each application decided because of it (a confirmed death only):
    ids and codes, nothing about the person."""

    lineage_id: uuid.UUID
    decided: list[DecidedOut]


class RestoredOut(BaseModel):
    """Each month that failed for the death, decided again."""

    decided: list[DecidedOut]


class DeathRetractionIn(BaseModel):
    """The death was reported in error: the person is alive. ``source`` is what shows it."""

    model_config = ConfigDict(extra="forbid")

    source: Source
