"""Authorized representatives (#42): docs/architecture/authorized-representatives.md."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.facts.types import AuthorizedRepresentativeV1


class RepresentativeIn(AuthorizedRepresentativeV1):
    """A designation, as the fact type holds it, and two things that are not kept: how the worker
    knows (``source``), and whether the representative is disqualified for fraud, which only
    refuses a SNAP designation (218-RICR-20-00-1 section 1.2.11(D)(2))."""

    source: Literal["document", "self_attested", "caseworker"]
    disqualified_for_fraud: bool = False


class RepresentativeEndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ended_on: date  # the first day it no longer holds


class RepresentativeOut(AuthorizedRepresentativeV1):
    """One designation. ``valid_to``: the first day it no longer holds; none while it does."""

    lineage_id: uuid.UUID
    valid_from: date
    valid_to: date | None


class RepresentativesOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    representatives: list[RepresentativeOut] = Field(default_factory=list)
