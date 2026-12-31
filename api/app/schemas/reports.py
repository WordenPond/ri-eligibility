"""Reports and metrics (ADR 0012, #332): docs/architecture/reports.md. Totals only: never a row
about a person, or a person's id."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# Told by the rule that decides them: EAD and LTSS are one program elsewhere.
type ReportedProgram = Literal["snap", "magi", "ead", "ltss", "msp"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReportOut(_Out):
    """What every report says of itself. ``as_of``: it counts what was recorded by then.
    ``demo_decisions_left_out``: decisions made in the period in DEMO MODE, which never count.
    ``demo``: the system is in DEMO MODE, so the report can't be submitted. ``counted_at``: when
    the worker finished counting it (#399); ``preparing``: a newer count is being prepared."""

    report: str
    since: date
    until: date  # both days in Rhode Island, inclusive
    as_of: datetime
    demo: bool
    demo_decisions_left_out: int
    disclaimer: str
    counted_at: datetime | None = None
    preparing: bool = False


class RenewalsOut(_Out):
    """Periods of eligibility that ended in the period, by what was decided on the month after:
    in time (before the period ended), late, or not yet."""

    due: int
    renewed_in_time: int
    ended_in_time: int
    decided_late: int
    not_decided: int
    in_time_rate: float | None  # of those due; null when none was


class ProgramOut(_Out):
    """One program's caseload. ``unit``: what is decided, a household (SNAP) or a person applying
    (Medicaid). Applications are counted, whoever is on them, in ``applications_filed`` and
    ``applications_waiting``. A rate or a median of nothing is null."""

    program: ReportedProgram
    unit: Literal["household", "individual"]
    applications_filed: int
    applications_waiting: int  # at the end of the period
    decided: int
    approved: int
    denied: int
    denied_procedural: int  # of those denied: only for what never came (app/reports/reasons.py)
    approval_rate: float | None
    days_to_decide_median: float | None
    days_to_decide_longest: int | None
    notices_given: int  # of the decisions counted in ``decided``
    days_to_notice_median: float | None
    renewals: RenewalsOut


class CaseloadOut(ReportOut):
    programs: list[ProgramOut]


class FigureOut(_Out):
    """One entry of a federal form. ``value`` is null when it can't be measured, never zero, and
    ``blank`` says why. ``note``: how the value departs from the form's definition. Both are keys
    of the report's ``explanations``."""

    line: str
    title: str
    value: int | float | str | None
    blank: str | None = None
    note: str | None = None


class FormOut(ReportOut):
    """A federal report's own lines. ``edition``: the edition of the form or its definitions."""

    edition: str
    source: str
    version: int  # of these definitions
    figures: list[FigureOut]
    explanations: dict[str, str]


class MeasureOut(_Out):
    """How one time limit was kept, for one program: what was due in the period, whether done in
    time, late, or not yet (as of the report), or past its day for a delay the law excuses. All
    null, with ``blank``, when the limit can't be told. ``in_time``, ``late`` and the rate alone
    are null when the rule sets no number of days. ``not_complete`` and ``asked_late`` are only
    for a limit that runs from a complete application, and null for every other."""

    measure: str
    title: str
    program: ReportedProgram
    source: str  # the law that sets the limit
    parameters: list[str]  # the dated figures it is measured against
    due: int | None
    in_time: int | None
    excused: int | None  # past the last day, done or not, within what the law allows for the delay
    late: int | None
    not_done: int | None
    in_time_rate: float | None  # of those due but the excused; null when there were none
    longest_late_days: int | None
    # Not in ``due``: something asked for had not come, so the time to decide had not begun. They
    # are in the period they would be due in without it.
    not_complete: int | None = None
    # Of those due or not complete: something was first asked for when the time was up already.
    asked_late: int | None = None
    blank: str | None = None  # keys of the report's ``explanations``, as is ``note``
    note: str | None = None


class ComplianceOut(ReportOut):
    measures: list[MeasureOut]
    explanations: dict[str, str]


class _RunIn(BaseModel):
    """``updates``: the earlier run of the same period that this one is submitted in place of."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    as_of: datetime | None = None
    updates: uuid.UUID | None = None


class QuarterRunIn(_RunIn):
    """A form for a quarter of a federal fiscal year."""

    report: Literal["fns_366b"]
    fiscal_year: int = Field(ge=2000, le=2100)
    quarter: int = Field(ge=1, le=4)


class MonthRunIn(_RunIn):
    """A form for a calendar month."""

    report: Literal[
        "performance_indicators", "eligibility_processing", "eligibility_processing_update"
    ]
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)


type RunIn = Annotated[QuarterRunIn | MonthRunIn, Field(discriminator="report")]


class RunSummaryOut(_Out):
    """A report that was run to be submitted, without its figures. ``run_by``: an actor id."""

    id: uuid.UUID
    report: str
    version: int
    since: date
    until: date
    as_of: datetime
    run_at: datetime
    run_by: str
    release: str | None
    demo: bool
    updates: uuid.UUID | None


class RunOut(RunSummaryOut):
    form: FormOut


class RunsOut(_Out):
    runs: list[RunSummaryOut]
    more: bool  # there are older ones


class RequestOut(_Out):
    """A report asked to be counted (#399). ``state``: ``preparing`` until the worker has counted
    it, then ``counted``, or ``refused`` with the reason. ``run``: the run it was kept as, when it
    was asked to be kept."""

    id: uuid.UUID
    report: str
    since: date
    until: date
    as_of: datetime
    asked_at: datetime
    state: Literal["preparing", "counted", "refused"]
    refused: str | None
    run: uuid.UUID | None
