"""A determination as the API shows it (#113): docs/architecture/determinations.md."""

import uuid
from datetime import date, datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.determinations import Determination
from app.rules import Outcome, Program
from app.services.determinations import conclusions


class DetermineIn(BaseModel):
    """How to decide. ``leave_out_unverified``: go on without the bills, disabilities and members
    that still have to be verified. Only once the household has been told that it can be decided
    without them, or its 30 days are over (7 CFR 273.2(f)(3)(ii)).

    ``month``: the first day of a later month of the certification period, to decide again when
    something changes by then (7 CFR 273.12(c)). Without it, the month of application."""

    model_config = ConfigDict(extra="forbid")

    leave_out_unverified: bool = False
    month: date | None = Field(default=None, lt=date(9999, 1, 1))

    @field_validator("month")
    @classmethod
    def _first_day(cls, month: date | None) -> date | None:
        if month and month.day != 1:
            raise ValueError("must be the first day of a month")
        return month


class OpenFactOut(BaseModel):
    """A fact the decision waits for, or was made without. ``fact_id`` is the evidence to verify
    or complete; without one, nothing is on record."""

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
    demo: bool  # made in DEMO MODE: not a real decision, and it makes nobody eligible
    draft_parameters: list[str]  # the figures it used that nobody had reviewed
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
            demo=row.demo,
            draft_parameters=row.draft_parameters,
            outcome=row.outcome,
            reason_codes=row.reason_codes,
            facts_needed=values.pop("facts_needed", []),
            facts_to_verify=values.pop("facts_to_verify", []),
            values=values,
            trace=row.trace,
        )
