"""The supervisor's dashboard: what each worker did, and what is waiting (ADR 0011, #337).
docs/architecture/worker-activity.md."""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.notices.snap import RHODE_ISLAND
from app.routes.security import authorize
from app.schemas.worker_activity import WorkerActivityOut
from app.services.audit import default_audit_log
from app.services.worker_activity import PeriodError, WorkerActivity, period

router = APIRouter(prefix="/v1/supervisor", tags=["supervisor"])


@router.get("/worker-activity")
async def worker_activity(
    _: Annotated[Principal, Depends(authorize(Permission.WORKER_ACTIVITY_READ))],
    session: Annotated[Session, Depends(get_db)],
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
) -> WorkerActivityOut:
    """Every worker's counts for a period of days in Rhode Island (by default the last 30, at
    most 92), and every queue's depth statewide. Counts only: no person, no value."""
    try:
        since, until = period(since, until, datetime.now(RHODE_ISLAND).date())
    except PeriodError as refused:
        raise HTTPException(422, str(refused)) from None

    def run() -> WorkerActivityOut:
        out, shown = WorkerActivity(session).read(since, until)
        # No person is disclosed: the event names the staff rows shown, and nobody's records.
        default_audit_log().record(AuditAction.READ, "worker_activity", shown)
        return out

    return await run_in_threadpool(run)
