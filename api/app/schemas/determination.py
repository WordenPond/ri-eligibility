"""A determination as the API shows it (#113): docs/architecture/determinations.md."""

import uuid
from datetime import date, datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.determinations import Determination
from app.rules import Outcome, Program
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.snap_answers import RecordAction, RecordKind
from app.services.determinations import conclusions
from app.services.snap_open_facts import records_in, settle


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


class AnswerWithOut(BaseModel):
    """A request that records an answer (#124): docs/architecture/snap-answers.md."""

    request: RecordKind
    person_id: uuid.UUID | None  # None: it is about the household
    record_id: uuid.UUID | None  # None: there is no record to correct yet


class OpenFactOut(BaseModel):
    """A fact the decision waits for, or was made without. ``fact_id`` is the evidence to verify
    or complete; without one, nothing is on record."""

    fact: str
    person: str | None  # the id of the person it is about, when it is about one
    fact_id: uuid.UUID | None
    answer_with: list[AnswerWithOut] = []  # the requests that record the answer, usual one first
    record_actions: list[RecordAction] = []  # what can be done with ``fact_id`` as it is
    not_recordable_yet: bool = False  # #148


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
    # Not verified and not counted, but with proof the decision would be the same (#144).
    facts_without_effect: list[OpenFactOut]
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
            facts_needed=_where_to_settle(row, values.pop("facts_needed", [])),
            facts_to_verify=_where_to_settle(row, values.pop("facts_to_verify", [])),
            facts_without_effect=_where_to_settle(row, values.pop("facts_without_effect", [])),
            values=values,
            trace=row.trace,
        )


class ReplayOut(BaseModel):
    """Whether today's system reproduces a stored determination exactly (#23)."""

    determination_id: uuid.UUID
    identical: bool
    outcome: Outcome
    original_outcome: Outcome
    code_changed: bool  # a different release or rule declarations than when recorded
    differences: list[str]  # paths in the explanation trace, never values


def _where_to_settle(row: Determination, facts: list[dict[str, Any]]) -> list[OpenFactOut]:
    """The open facts, each with the requests that settle it if they are about SNAP."""
    if row.rule_id != snap_eligibility.id:
        return [OpenFactOut(**f) for f in facts]
    given = row.input_snapshot
    records = records_in(given)
    return [
        OpenFactOut(**f, **vars(settle(**f, applicant=given["applicant"], records=records)))
        for f in facts
    ]
