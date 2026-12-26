"""Why a deadline was missed, as the API shows it (#367): docs/architecture/delays.md."""

import uuid
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict

from app.models.facts import PersonFact
from app.services.delays import EXCUSES, Deadline, Reason
from app.services.facts import current_attributes


class DelayIn(BaseModel):
    """``person_id``: whom it concerns, when an application has more than one person applying;
    everyone when left out. ``ended_on``: left out while it goes on."""

    model_config = ConfigDict(extra="forbid")

    reason: Reason
    began_on: date
    ended_on: date | None = None
    person_id: uuid.UUID | None = None


class DelayEndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ended_on: date


class ExcuseOut(BaseModel):
    """A reason the law excuses this deadline for."""

    reason: Reason
    citation: str


class DelayOut(BaseModel):
    id: uuid.UUID
    person_id: uuid.UUID | None  # None: everyone applying
    reason: Reason
    began_on: date
    ended_on: date | None

    @classmethod
    def of(cls, row: PersonFact) -> Self:
        said = current_attributes(row)
        return cls(
            id=row.fact_id,
            person_id=None if said["everyone"] else row.person_id,
            reason=said["reason"],
            began_on=said["began_on"],
            ended_on=said.get("ended_on"),
        )


class DelaysOut(BaseModel):
    deadline: Deadline
    reasons: list[ExcuseOut]  # the closed list for this deadline
    delays: list[DelayOut]  # on record, the earliest first

    @classmethod
    def of(cls, deadline: Deadline, rows: list[PersonFact]) -> Self:
        return cls(
            deadline=deadline,
            reasons=[ExcuseOut(reason=r, citation=c) for r, c in EXCUSES[deadline].items()],
            delays=[DelayOut.of(row) for row in rows],
        )
