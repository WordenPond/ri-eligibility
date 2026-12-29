"""A person's case view (#48): docs/architecture/case-view.md."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.application import ApplicationStatus
from app.rules import Outcome, Program
from app.schemas.snap_answers import RecordHistoryOut

# The worker's pages that show an application: SNAP's, the three of the SSI method, and MAGI's.
type ApplicationKind = Literal["snap", "msp", "ead", "ltss", "magi"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CaseApplicationOut(_Model):
    application_id: uuid.UUID
    program: Program
    kind: ApplicationKind | None  # None: no page shows it, or it can't be told which one does
    application_date: date
    status: ApplicationStatus
    applicant: bool  # they applied, rather than being on someone's application


class CoverageOut(_Model):
    """A period a decision made them eligible for, from ``start`` until the day before ``end``,
    as on record now."""

    program: Program
    eligibility_group: str | None
    start: date
    end: date | None
    determination_id: uuid.UUID
    ended_by_determination_id: uuid.UUID | None  # a later decision cut it short
    # Medicaid that ended by its own term goes on while its renewal is not decided
    # (42 CFR 435.930(b); #45): worked out on each read, never stored.
    goes_on: bool = False


class CaseDeterminationOut(_Model):
    determination_id: uuid.UUID
    application_id: uuid.UUID | None
    program: Program
    rule_id: str
    month: date | None
    created_at: datetime
    outcome: Outcome
    demo: bool
    about_them: bool  # False: about someone else, with facts about them in it


class CaseOut(_Model):
    """Who they are, the applications they are on, their coverage and every decision that read
    facts about them, the newest first."""

    person_id: uuid.UUID
    given_name: str | None
    family_name: str | None
    applications: list[CaseApplicationOut]
    coverage: list[CoverageOut]
    determinations: list[CaseDeterminationOut]


class CaseHistoryOut(_Model):
    records: list[RecordHistoryOut]
