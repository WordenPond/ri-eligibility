"""A determination as the API shows it (#113): docs/architecture/determinations.md."""

import uuid
from datetime import date, datetime
from typing import Any, Self

from pydantic import BaseModel

from app.models.determinations import Determination
from app.rules import Outcome, Program
from app.services.determinations import conclusions


class OpenFactOut(BaseModel):
    """A fact the decision waits for. ``fact_id`` is the evidence to verify or complete; without
    one, nothing is on record."""

    fact: str
    person: str | None  # the id of the person it is about, when it is about one
    fact_id: uuid.UUID | None


class DeterminationOut(BaseModel):
    determination_id: uuid.UUID
    application_id: uuid.UUID | None
    program: Program
    rule_id: str
    rule_version: int
    dates: dict[str, date | None]
    created_at: datetime
    outcome: Outcome
    reason_codes: list[str]
    values: dict[str, Any]  # what the rule concluded, by name; amounts are decimal strings
    facts_needed: list[OpenFactOut]
    facts_to_verify: list[OpenFactOut]
    trace: dict[str, Any]

    @classmethod
    def of(cls, row: Determination) -> Self:
        values = conclusions(row)
        return cls(
            determination_id=row.id,
            application_id=row.application_id,
            program=row.program,
            rule_id=row.rule_id,
            rule_version=row.rule_version,
            dates=row.dates,
            created_at=row.created_at,
            outcome=row.outcome,
            reason_codes=row.reason_codes,
            facts_needed=values.pop("facts_needed", []),
            facts_to_verify=values.pop("facts_to_verify", []),
            values=values,
            trace=row.trace,
        )
