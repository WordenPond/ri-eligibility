"""Reports and metrics for supervisors (ADR 0012, #332, #333): docs/architecture/reports.md.

Totals only. Each read is one audit event about the report, with no person in it, for the purpose
of reporting, which never has access to federal tax information."""

import dataclasses
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Purpose, acting_as, current_context
from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.notices.snap import RHODE_ISLAND
from app.reports.caseload import caseload
from app.reports.compliance import compliance
from app.reports.eligibility_processing import eligibility_processing
from app.reports.fns_366b import fns_366b, quarter
from app.reports.performance_indicators import month_of, performance_indicators
from app.reports.records import end_of
from app.routes.security import authorize
from app.schemas.reports import CaseloadOut, ComplianceOut, FormOut, ReportOut
from app.services.audit import default_audit_log
from app.services.worker_activity import PeriodError, period

router = APIRouter(prefix="/v1/reports", tags=["reports"])

Supervisor = Annotated[Principal, Depends(authorize(Permission.REPORT_RUN))]
AsOf = Annotated[datetime | None, Query()]
YEARS = Query(ge=2000, le=2100)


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
    context = dataclasses.replace(current_context(), purpose=Purpose.REPORTING, fti_access=False)

    def run() -> R:
        with acting_as(context):
            out = make(session, since, until, as_of)
            default_audit_log().record(AuditAction.READ, "report", (), fields=[out.report])
        return out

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
