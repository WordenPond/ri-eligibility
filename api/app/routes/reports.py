"""Reports and metrics for supervisors (ADR 0012, #332 to #334): docs/architecture/reports.md.

Totals only. Each read is one audit event about the report, with no person in it, for the purpose
of reporting, which never has access to federal tax information."""

import dataclasses
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Purpose, acting_as, current_context
from app.core.auth import Permission, Principal
from app.core.config import get_settings
from app.db.session import get_db
from app.models.report_run import ReportRun
from app.notices.snap import RHODE_ISLAND
from app.params import ParameterError
from app.reports.caseload import caseload
from app.reports.compliance import compliance
from app.reports.eligibility_processing import (
    eligibility_processing,
    eligibility_processing_update,
    outcomes_day,
)
from app.reports.fns_366b import fns_366b, quarter
from app.reports.forms import FORMS
from app.reports.performance_indicators import month_of, performance_indicators
from app.reports.records import end_of
from app.reports.worksheet import Copy, form_of, worksheet
from app.routes.security import authorize
from app.schemas.reports import (
    CaseloadOut,
    ComplianceOut,
    FormOut,
    QuarterRunIn,
    ReportOut,
    RunIn,
    RunOut,
    RunsOut,
    RunSummaryOut,
)
from app.services.audit import default_audit_log
from app.services.parameters import parameter_set
from app.services.report_runs import NotAnEarlierRunError, ReportRuns
from app.services.worker_activity import PeriodError, period

router = APIRouter(prefix="/v1/reports", tags=["reports"])

Supervisor = Annotated[Principal, Depends(authorize(Permission.REPORT_RUN))]
AsOf = Annotated[datetime | None, Query()]
YEARS = Query(ge=2000, le=2100)
# The runs of one page of the list.
PAGE = 100


def _moment(as_of: datetime | None) -> datetime:
    """The moment to count from: now unless asked. One without an offset, or not here yet, is
    refused."""
    now = datetime.now(RHODE_ISLAND)
    if as_of is None:
        return now
    if as_of.tzinfo is None:
        raise HTTPException(422, "as_of_needs_offset")
    if as_of > now:
        raise HTTPException(422, "as_of_in_future")
    return as_of


def _over(until: date, as_of: datetime) -> None:
    """A form is about a whole month or quarter, so only once it is over."""
    if as_of < end_of(until):
        raise HTTPException(422, "period_not_over")


def _days(since: date | None, until: date | None, as_of: datetime) -> tuple[date, date]:
    """The days asked for, none after ``as_of``."""
    today = as_of.astimezone(RHODE_ISLAND).date()
    try:
        first, last = period(since, until, today)
    except PeriodError as refused:
        raise HTTPException(422, str(refused)) from None
    if last > today:
        raise HTTPException(422, "period_not_over")
    return first, last


async def _run[R: ReportOut](
    make: Callable[[Session, date, date, datetime], R],
    session: Session,
    since: date,
    until: date,
    as_of: datetime,
) -> R:
    def run() -> R:
        out = make(session, since, until, as_of)
        default_audit_log().record(AuditAction.READ, "report", (), fields=[out.report])
        return out

    return await _reporting(run)


async def _reporting[R](work: Callable[[], R]) -> R:
    """Do it for the purpose of reporting, whatever the request said: never with tax information."""
    context = dataclasses.replace(current_context(), purpose=Purpose.REPORTING, fti_access=False)

    def run() -> R:
        with acting_as(context):
            return work()

    return await run_in_threadpool(run)


@router.get("/caseload")
async def read_caseload(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    as_of: AsOf = None,
) -> CaseloadOut:
    """Volume, processing time, approvals and denials, and renewals, by program, for a period of
    days in Rhode Island (by default the last 30, at most 92)."""
    moment = _moment(as_of)
    return await _run(caseload, session, *_days(since, until, moment), moment)


@router.get("/compliance")
async def read_compliance(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    as_of: AsOf = None,
) -> ComplianceOut:
    """How the time limits in the law were kept, by program, for what was due in a period of days
    in Rhode Island (by default the last 30, at most 92)."""
    moment = _moment(as_of)
    return await _run(compliance, session, *_days(since, until, moment), moment)


@router.get("/fns-366b")
async def read_fns_366b(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    fiscal_year: Annotated[int, YEARS],
    quarter_number: Annotated[int, Query(alias="quarter", ge=1, le=4)],
    as_of: AsOf = None,
) -> FormOut:
    """Certification and fair hearings of FNS-366B, for a quarter of a federal fiscal year."""
    moment = _moment(as_of)
    first, last = quarter(fiscal_year, quarter_number)
    _over(last, moment)
    return await _run(fns_366b, session, first, last, moment)


@router.get("/performance-indicators")
async def read_performance_indicators(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    year: Annotated[int, YEARS],
    month: Annotated[int, Query(ge=1, le=12)],
    as_of: AsOf = None,
) -> FormOut:
    """CMS Performance Indicators 5 and 7 to 12 for a calendar month."""
    moment = _moment(as_of)
    first, last = month_of(date(year, month, 1))
    _over(last, moment)
    return await _run(performance_indicators, session, first, last, moment)


@router.get("/eligibility-processing")
async def read_eligibility_processing(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    year: Annotated[int, YEARS],
    month: Annotated[int, Query(ge=1, le=12)],
    as_of: AsOf = None,
) -> FormOut:
    """CMS Eligibility Processing Data, the monthly report: renewals due and what became of them,
    and hearings pending, as of the last day of a calendar month."""
    moment = _moment(as_of)
    first, last = month_of(date(year, month, 1))
    _over(last, moment)
    return await _run(eligibility_processing, session, first, last, moment)


@router.get("/eligibility-processing-update")
async def read_eligibility_processing_update(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    year: Annotated[int, YEARS],
    month: Annotated[int, Query(ge=1, le=12)],
    as_of: AsOf = None,
) -> FormOut:
    """The Eligibility Processing report of a month again, with what became of the renewals that
    were pending by the end of the third month after it. Refused until that month is over."""
    moment = _moment(as_of)
    first, last = month_of(date(year, month, 1))
    _over(outcomes_day(first), moment)
    return await _run(eligibility_processing_update, session, first, last, moment)


# -- reports run to be submitted ------------------------------------------------------------------


@router.post("/runs", status_code=201)
async def run_report(
    principal: Supervisor, session: Annotated[Session, Depends(get_db)], asked: RunIn
) -> RunOut:
    """Run a federal report and keep it as it is, to submit it. Nothing is sent."""
    moment = _moment(asked.as_of)
    if isinstance(asked, QuarterRunIn):
        first, last = quarter(asked.fiscal_year, asked.quarter)
    else:
        first, last = month_of(date(asked.year, asked.month, 1))
    updated = asked.report == "eligibility_processing_update"
    _over(outcomes_day(first) if updated else last, moment)

    def run() -> RunOut:
        runs = ReportRuns(session)
        earlier = runs.get(asked.updates) if asked.updates else None
        if asked.updates and earlier is None:
            raise HTTPException(404, "run_not_found")
        read_at = datetime.now(RHODE_ISLAND)
        out = FORMS[asked.report].make(session, first, last, moment)
        try:
            row = runs.keep(out, read_at, principal.subject, earlier)
        except NotAnEarlierRunError:
            raise HTTPException(422, "updates_another_report") from None
        default_audit_log().record(AuditAction.CREATE, "report_run", [row.id], fields=[row.report])
        session.commit()
        return RunOut(**_summary(row), form=form_of(row))

    return await _reporting(run)


@router.get("/runs")
async def list_runs(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    before: Annotated[uuid.UUID | None, Query()] = None,
) -> RunsOut:
    """Reports run to be submitted, newest first; ``before``: those older than this one."""

    def run() -> RunsOut:
        runs = ReportRuns(session)
        last = runs.get(before) if before else None
        if before and last is None:
            raise HTTPException(404, "run_not_found")
        rows = runs.newest(PAGE + 1, last)
        shown = rows[:PAGE]
        default_audit_log().record(AuditAction.READ, "report_run", [r.id for r in shown])
        return RunsOut(
            runs=[RunSummaryOut(**_summary(r)) for r in shown], more=len(rows) > len(shown)
        )

    return await _reporting(run)


@router.get("/runs/{run_id}")
async def read_run(
    _: Supervisor, session: Annotated[Session, Depends(get_db)], run_id: uuid.UUID
) -> RunOut:
    """A report as it was run."""

    def run() -> RunOut:
        row = _found(session, run_id)
        default_audit_log().record(AuditAction.READ, "report_run", [row.id], fields=[row.report])
        return RunOut(**_summary(row), form=form_of(row))

    return await _reporting(run)


@router.get("/runs/{run_id}/worksheet", response_class=Response)
async def read_worksheet(
    _: Supervisor,
    session: Annotated[Session, Depends(get_db)],
    run_id: uuid.UUID,
    copy: Annotated[Copy, Query()] = "others",
) -> Response:
    """A report as it was run, as CSV with the form's own line numbers. The agency's copy, to enter
    it from, shows everything; one for others, which is what is given unless asked, hides small
    counts. Refused while nobody has reviewed how small that is."""

    def run() -> Response:
        row = _found(session, run_id)
        largest = None
        if copy == "others":
            try:
                params = parameter_set(session, allow_drafts=get_settings().demo_mode)
                today = datetime.now(RHODE_ISLAND).date()
                largest = int(params.get("reporting.small_count", today).number())
            except ParameterError:
                raise HTTPException(409, "small_count_not_reviewed") from None
        written = worksheet(row, largest)
        default_audit_log().record(
            AuditAction.READ, "report_run", [row.id], fields=[row.report, f"copy:{copy}"]
        )
        name = f"{row.report}-{row.since}-{copy}.csv"
        return Response(
            written,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    return await _reporting(run)


def _found(session: Session, run_id: uuid.UUID) -> ReportRun:
    row = ReportRuns(session).get(run_id)
    if row is None:
        raise HTTPException(404, "run_not_found")
    return row


def _summary(row: ReportRun) -> dict[str, Any]:
    return {
        "id": row.id,
        "report": row.report,
        "version": row.version,
        "since": row.since,
        "until": row.until,
        "as_of": row.as_of,
        "run_at": row.created_at,
        "run_by": row.created_by,
        "release": row.release_ref,
        "demo": row.demo,
        "updates": row.updates_id,
    }
