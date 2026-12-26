"""Reports and metrics (ADR 0012, #332): docs/architecture/reports.md. Totals only: never a row
about a person, or a person's id."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

# Told by the rule that decides them: EAD and LTSS are one program elsewhere.
type ReportedProgram = Literal["snap", "magi", "ead", "ltss", "msp"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReportOut(_Out):
    """What every report says of itself. ``as_of``: it counts what was recorded by then.
    ``demo_decisions_left_out``: decisions made in the period in DEMO MODE, which never count.
    ``demo``: the system is in DEMO MODE, so the report can't be submitted."""

    report: str
    since: date
    until: date  # both days in Rhode Island, inclusive
    as_of: datetime
    demo: bool
    demo_decisions_left_out: int
    disclaimer: str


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
