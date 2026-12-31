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
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Purpose, acting_as, current_context
from app.core.auth import Permission, Principal
from app.core.config import get_settings
from app.db.session import get_db
from app.models.report_run import ReportCount, ReportRequest, ReportRun
from app.notices.snap import RHODE_ISLAND
from app.params import ParameterError
from app.reports.eligibility_processing import (
    outcomes_day,
)
from app.reports.fns_366b import quarter
from app.reports.performance_indicators import month_of
from app.reports.records import end_of
from app.reports.worksheet import Copy, form_of, worksheet
from app.routes.security import authorize
from app.schemas.reports import (
    CaseloadOut,
    ComplianceOut,
    FormOut,
    QuarterRunIn,
    RequestOut,
    RunIn,
    RunOut,
    RunsOut,
    RunSummaryOut,
)
from app.services.audit import default_audit_log
from app.services.parameters import parameter_set
from app.services.report_requests import ReportRequests, shown
from app.services.report_runs import ReportRuns, takes_place_of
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


async def _shown(
    session: Session, report: str, since: date, until: date, as_of: datetime | None
) -> Any:
    """The latest count of a report and period (with ``as_of``, of that moment): 200 with it, 202
    while only one is being prepared, 204 when none was asked for. Nothing counted yet is no
    error: a page that opens a report nobody asked for shows a button, not a refusal."""

    def read() -> Any:
        latest = ReportRequests(session).latest(report, since, until, as_of)
        if latest.count is not None:
            default_audit_log().record(AuditAction.READ, "report", (), fields=[report])
            return shown(latest.count, latest.waiting)
        if latest.waiting is not None:
            return JSONResponse(_request(latest.waiting, None).model_dump(mode="json"), 202)
        return Response(status_code=204)

    return await _reporting(read)


async def _asked(
    session: Session,
    principal: Principal,
    report: str,
    since: date,
    until: date,
    as_of: datetime | None,
    **kept: Any,
) -> RequestOut:
    """Ask for a report to be counted, as of ``as_of`` or now: the worker counts it."""

    def ask() -> RequestOut:
        row = ReportRequests(session).ask(report, since, until, principal.subject, as_of, **kept)
        session.commit()
        return _request(row, None)

    return await _reporting(ask)


def _request(row: ReportRequest, count: ReportCount | None) -> RequestOut:
    state = "preparing" if count is None else "refused" if count.refused else "counted"
    return RequestOut(
        id=row.id,
        report=row.report,
        since=row.since,
        until=row.until,
        as_of=row.as_of,
        asked_at=row.created_at,
        state=state,
        refused=count.refused if count else None,
        run=count.run_id if count else None,
    )


async def _reporting[R](work: Callable[[], R]) -> R:
    """Do it for the purpose of reporting, whatever the request said: never with tax information."""
    context = dataclasses.replace(current_context(), purpose=Purpose.REPORTING, fti_access=False)

    def run() -> R:
        with acting_as(context):
            return work()

    return await run_in_threadpool(run)


Session_ = Annotated[Session, Depends(get_db)]
Since = Annotated[date | None, Query()]
Until = Annotated[date | None, Query()]
Year = Annotated[int, YEARS]
Month = Annotated[int, Query(ge=1, le=12)]
Quarter = Annotated[int, Query(alias="quarter", ge=1, le=4)]
COUNTED: dict[int | str, dict[str, Any]] = {
    202: {"model": RequestOut, "description": "Being counted; nothing counted before"},
    204: {"description": "Nobody asked for it to be counted"},
}


def _caseload_days(
    since: date | None, until: date | None, as_of: datetime | None
) -> tuple[date, date]:
    return _days(since, until, _moment(as_of))


@router.get("/caseload", response_model=CaseloadOut, responses=COUNTED)
async def read_caseload(
    _: Supervisor, session: Session_, since: Since = None, until: Until = None, as_of: AsOf = None
) -> Any:
    """Volume, processing time, approvals and denials, and renewals, by program, for a period of
    days in Rhode Island (by default the last 30, at most 92), as last counted."""
    return await _shown(session, "caseload", *_caseload_days(since, until, as_of), as_of)


@router.post("/caseload", status_code=202)
async def count_caseload(
    principal: Supervisor,
    session: Session_,
    since: Since = None,
    until: Until = None,
    as_of: AsOf = None,
) -> RequestOut:
    """Count the caseload report again, as of now unless asked."""
    days = _caseload_days(since, until, as_of)
    return await _asked(session, principal, "caseload", *days, as_of)


@router.get("/compliance", response_model=ComplianceOut, responses=COUNTED)
async def read_compliance(
    _: Supervisor, session: Session_, since: Since = None, until: Until = None, as_of: AsOf = None
) -> Any:
    """How the time limits in the law were kept, by program, for what was due in a period of days
    in Rhode Island (by default the last 30, at most 92), as last counted."""
    return await _shown(session, "compliance", *_caseload_days(since, until, as_of), as_of)


@router.post("/compliance", status_code=202)
async def count_compliance(
    principal: Supervisor,
    session: Session_,
    since: Since = None,
    until: Until = None,
    as_of: AsOf = None,
) -> RequestOut:
    """Count the compliance report again, as of now unless asked."""
    days = _caseload_days(since, until, as_of)
    return await _asked(session, principal, "compliance", *days, as_of)


def _quarter(fiscal_year: int, number: int, as_of: datetime | None) -> tuple[date, date]:
    first, last = quarter(fiscal_year, number)
    _over(last, _moment(as_of))
    return first, last


def _month(
    year: int, month: int, as_of: datetime | None, *, update: bool = False
) -> tuple[date, date]:
    first, last = month_of(date(year, month, 1))
    _over(outcomes_day(first) if update else last, _moment(as_of))
    return first, last


@router.get("/fns-366b", response_model=FormOut, responses=COUNTED)
async def read_fns_366b(
    _: Supervisor, session: Session_, fiscal_year: Year, quarter_number: Quarter, as_of: AsOf = None
) -> Any:
    """Certification and fair hearings of FNS-366B, for a quarter of a federal fiscal year, as
    last counted."""
    days = _quarter(fiscal_year, quarter_number, as_of)
    return await _shown(session, "fns_366b", *days, as_of)


@router.post("/fns-366b", status_code=202)
async def count_fns_366b(
    principal: Supervisor,
    session: Session_,
    fiscal_year: Year,
    quarter_number: Quarter,
    as_of: AsOf = None,
) -> RequestOut:
    """Count FNS-366B again, as of now unless asked."""
    days = _quarter(fiscal_year, quarter_number, as_of)
    return await _asked(session, principal, "fns_366b", *days, as_of)


@router.get("/performance-indicators", response_model=FormOut, responses=COUNTED)
async def read_performance_indicators(
    _: Supervisor, session: Session_, year: Year, month: Month, as_of: AsOf = None
) -> Any:
    """CMS Performance Indicators 5 and 7 to 12 for a calendar month, as last counted."""
    days = _month(year, month, as_of)
    return await _shown(session, "performance_indicators", *days, as_of)


@router.post("/performance-indicators", status_code=202)
async def count_performance_indicators(
    principal: Supervisor, session: Session_, year: Year, month: Month, as_of: AsOf = None
) -> RequestOut:
    """Count the Performance Indicators again, as of now unless asked."""
    days = _month(year, month, as_of)
    return await _asked(session, principal, "performance_indicators", *days, as_of)


@router.get("/eligibility-processing", response_model=FormOut, responses=COUNTED)
async def read_eligibility_processing(
    _: Supervisor, session: Session_, year: Year, month: Month, as_of: AsOf = None
) -> Any:
    """CMS Eligibility Processing Data, the monthly report: renewals due and what became of them,
    and hearings pending, as of the last day of a calendar month, as last counted."""
    days = _month(year, month, as_of)
    return await _shown(session, "eligibility_processing", *days, as_of)


@router.post("/eligibility-processing", status_code=202)
async def count_eligibility_processing(
    principal: Supervisor, session: Session_, year: Year, month: Month, as_of: AsOf = None
) -> RequestOut:
    """Count the Eligibility Processing report again, as of now unless asked."""
    days = _month(year, month, as_of)
    return await _asked(session, principal, "eligibility_processing", *days, as_of)


@router.get("/eligibility-processing-update", response_model=FormOut, responses=COUNTED)
async def read_eligibility_processing_update(
    _: Supervisor, session: Session_, year: Year, month: Month, as_of: AsOf = None
) -> Any:
    """The Eligibility Processing report of a month again, with what became of the renewals that
    were pending by the end of the third month after it, as last counted. Refused until that month
    is over."""
    days = _month(year, month, as_of, update=True)
    return await _shown(session, "eligibility_processing_update", *days, as_of)


@router.post("/eligibility-processing-update", status_code=202)
async def count_eligibility_processing_update(
    principal: Supervisor, session: Session_, year: Year, month: Month, as_of: AsOf = None
) -> RequestOut:
    """Count the three-month update again, as of now unless asked."""
    days = _month(year, month, as_of, update=True)
    return await _asked(session, principal, "eligibility_processing_update", *days, as_of)


@router.get("/requests/{request_id}")
async def read_request(_: Supervisor, session: Session_, request_id: uuid.UUID) -> RequestOut:
    """A report asked to be counted: still being prepared, counted, or refused, and the run it was
    kept as."""

    def read() -> RequestOut:
        found = ReportRequests(session).get(request_id)
        if found is None:
            raise HTTPException(404, "request_not_found")
        return _request(*found)

    return await _reporting(read)


# -- reports run to be submitted ------------------------------------------------------------------


@router.post("/runs", status_code=202)
async def run_report(principal: Supervisor, session: Session_, asked: RunIn) -> RequestOut:
    """Run a federal report and keep it as it is, to submit it: the worker counts it, and the
    request names the run once it is kept. Nothing is sent."""
    if isinstance(asked, QuarterRunIn):
        days = _quarter(asked.fiscal_year, asked.quarter, asked.as_of)
    else:
        update = asked.report == "eligibility_processing_update"
        days = _month(asked.year, asked.month, asked.as_of, update=update)

    def ask() -> RequestOut:
        if asked.updates:
            earlier = ReportRuns(session).get(asked.updates)
            if earlier is None:
                raise HTTPException(404, "run_not_found")
            if not takes_place_of(earlier, asked.report, *days, get_settings().demo_mode):
                raise HTTPException(422, "updates_another_report")
        row = ReportRequests(session).ask(
            asked.report,
            *days,
            principal.subject,
            asked.as_of,
            keep=True,
            updates=asked.updates,
        )
        session.commit()
        return _request(row, None)

    return await _reporting(ask)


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
