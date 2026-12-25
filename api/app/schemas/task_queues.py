"""What is waiting on a worker (#48): docs/architecture/task-queues.md."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.application_draft import DraftForm
from app.rules import Outcome, Program
from app.schemas.person_case import ApplicationKind


class _Task(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    application_id: uuid.UUID
    kind: ApplicationKind  # which worker's pages show it
    person_id: uuid.UUID  # the applicant, or whom the decision is about
    given_name: str | None = None  # their legal name today, if one is on record
    family_name: str | None = None


class DecideTaskOut(_Task):
    """An application not approved or denied yet. The days are SNAP's (snap-clock.md); null for
    other programs, or when the days to decide are not on record."""

    application_date: date
    waiting_on: Literal["household", "agency"] | None
    decide_by: date | None
    may_deny_from: date | None
    still_missing: int | None  # what the household was asked for in writing and still owes


class NoticeTaskOut(_Task):
    """A decision whose notice is not recorded as given. A reduction or an end of benefits takes
    effect only once it is."""

    determination_id: uuid.UUID
    month: date | None
    outcome: Outcome  # one not decided yet is SNAP's notice of what is missing
    decided_at: datetime
    demo: bool


class ChangeTaskOut(_Task):
    """An approved application about whose people something was recorded, corrected or ended
    since its latest decision read the evidence."""

    determination_id: uuid.UUID  # that decision
    decided_at: datetime
    changed_at: datetime  # the latest such change
    changes: int  # how many records


class RestoreTaskOut(_Task):
    """A SNAP approval that owes a month before its month of application: filed after the
    household's period ended, delayed by the agency's fault, the new period should have begun
    then (7 CFR 273.14(e)(3); 218-RICR-20-00-1 section 1.7(D)(3)(d); #45). Shown until a
    restoration check is recorded for that month."""

    determination_id: uuid.UUID  # the approval that says so
    month: date  # the month owed
    decided_at: datetime
    demo: bool


class ReminderTaskOut(_Task):
    """A household certified as migrant or seasonal farmworkers in the month its
    mid-certification reminder letter is sent, while no letter is recorded as given for it
    (218-RICR-20-00-1 sections 1.7(C)(3), 1.13.1(A)(1)(e); #45)."""

    case_id: uuid.UUID
    due: date  # the day it is sent on or about


class HearingTaskOut(_Task):
    """A fair hearing not over yet (#47, #48). ``step``: ``schedule`` while no day is set for the
    hearing itself (an adjustment conference is not it), ``decide`` once one is, and ``redecide``
    when the hearing officer reversed or modified the decision and the month they named has not
    been decided again, and ``notice`` when all that is left is to tell the household how
    it ended. ``notice_due``: the notice of the day set, or of the decision, was not given yet to
    everyone who gets it, and is to be given by ``notice_by`` if it has a last day. ``decide_by``
    and ``on_hold``: as on the hearing (appeals.md)."""

    hearing_id: uuid.UUID
    step: Literal["schedule", "decide", "redecide", "notice"]
    requested_on: date
    expedited: bool
    scheduled_for: datetime | None
    decide_by: date | None  # null once it is decided
    on_hold: bool
    redecide_month: date | None
    notice_due: bool
    notice_by: date | None
    demo: bool  # the decision appealed is a demo's


class RenewalTaskOut(BaseModel):
    """A case whose renewal is due within its program's notice lead time (#45, ADR 0008).
    ``kind``: ``None`` when EAD/LTSS can't be told apart; ``program`` is always there, for such a
    case to still name its program. ``application_id``: the one
    to redecide for the renewal, ex parte — the case's most recently linked filing, from whatever
    evidence is on record now. ``None`` only if the case somehow has no linked application."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: uuid.UUID
    program: Program
    kind: ApplicationKind | None
    person_id: uuid.UUID
    given_name: str | None = None
    family_name: str | None = None
    renewal_due_date: date
    # SNAP only (#45): the last day a notice of expiration was given for the period, if one was.
    expiration_notice_given_on: date | None = None
    application_id: uuid.UUID | None


class UnfinishedTaskOut(BaseModel):
    """An application saved to finish later and not filed yet (#42). Its days run from the
    application date typed, if one was. Nobody's name is shown here; the list of drafts shows
    them to those who may finish one."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    submission_key: uuid.UUID
    form: DraftForm
    application_date: date | None
    saved_at: datetime


class TasksOut(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    to_decide: list[DecideTaskOut]  # the oldest first
    notices: list[NoticeTaskOut]  # the longest waiting first
    changes: list[ChangeTaskOut]  # the longest waiting first
    renewals: list[RenewalTaskOut]  # the soonest due first
    restorations: list[RestoreTaskOut]  # the longest waiting first
    reminders: list[ReminderTaskOut]  # the soonest due first
    hearings: list[HearingTaskOut]  # to redecide first, then the soonest to decide by
    unfinished: list[UnfinishedTaskOut]  # the oldest application date first, then undated
