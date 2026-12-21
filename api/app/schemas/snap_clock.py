"""How long a SNAP application has waited, and for whom (#159): docs/architecture/snap-clock.md."""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.rules import Outcome


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OpenFactOut(_Model):
    """Something the household owes: an answer or proof, about a person or the household. People
    are named by person id, never by name."""

    fact: str
    person: str | None
    fact_id: uuid.UUID | None


class AskedOut(_Model):
    """A notice of what is missing that the household was given."""

    determination_id: uuid.UUID
    given_on: date
    due_on: date
    facts: list[OpenFactOut]


class MissedInterviewOut(_Model):
    """The interview the household missed, while one is still needed (#45): whether it was given
    the notice of missed interview, whether it got in touch since, and from when the application
    may be denied for it (only when the delay is the household's)."""

    missed_on: date
    notice_given_on: date | None
    contacted_on: date | None
    due_on: date | None
    may_deny_from: date | None


class SnapClockOut(_Model):
    application_id: uuid.UUID
    filed_on: date
    today: date
    days_since_filing: int
    decide_by: date
    deny_after: date
    decided: bool
    latest_determination_id: uuid.UUID | None
    latest_outcome: Outcome | None
    asked: list[AskedOut]
    waiting_on: Literal["household", "agency"] | None
    still_missing: list[OpenFactOut]
    may_deny_from: date | None
    missed_interview: MissedInterviewOut | None = None
