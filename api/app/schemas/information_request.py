"""What was asked for to decide an application, as the API shows it (#366):
docs/architecture/complete-applications.md."""

import uuid
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict

from app.models.facts import PersonFact
from app.services.facts import current_attributes
from app.services.information_requests import Item


class InformationRequestIn(BaseModel):
    """``person_id``: whom it concerns, when more than one person is on the application; everyone
    when left out. ``received_on``: left out until it comes."""

    model_config = ConfigDict(extra="forbid")

    item: Item
    asked_on: date
    received_on: date | None = None
    person_id: uuid.UUID | None = None


class ReceivedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    received_on: date


class InformationRequestOut(BaseModel):
    id: uuid.UUID
    person_id: uuid.UUID | None  # None: everyone applying
    item: Item
    asked_on: date
    received_on: date | None

    @classmethod
    def of(cls, row: PersonFact) -> Self:
        said = current_attributes(row)
        return cls(
            id=row.fact_id,
            person_id=None if said["everyone"] else row.person_id,
            item=said["item"],
            asked_on=said["asked_on"],
            received_on=said.get("received_on"),
        )


class InformationRequestsOut(BaseModel):
    requests: list[InformationRequestOut]  # on record, the earliest first
