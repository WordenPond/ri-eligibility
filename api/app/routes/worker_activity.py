"""The supervisor's dashboard: what each worker did, and what is waiting (ADR 0011, #337).
docs/architecture/worker-activity.md."""

import uuid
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
from app.schemas.worker_activity import WorkerActivityOut, WorkerEventsOut
from app.services.audit import default_audit_log
from app.services.worker_activity import (
    PeriodError,
    StaffNotFoundError,
    WorkerActivity,
    period,
)

router = APIRouter(prefix="/v1/supervisor", tags=["supervisor"])

# The columns of an audit event the drill-down shows (never a value: the log holds none).
EVENT_FIELDS = frozenset(
    {
        "occurred_at",
        "action",
        "purpose",
        "reason",
        "outcome",
        "resource_type",
        "resource_ids",
        "subject_person_ids",
        "data_classes",
    }
)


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


@router.get("/worker-activity/{staff_id}/events")
async def worker_events(
    _: Annotated[Principal, Depends(authorize(Permission.WORKER_ACTIVITY_READ))],
    session: Annotated[Session, Depends(get_db)],
    staff_id: uuid.UUID,
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> WorkerEventsOut:
    """What one worker did in a period, newest first, a page at a time: each action, why, on
    which rows and about whom, by id. Reading it is a disclosure about those people, recorded so
    that each one's access history shows it."""
    try:
        since, until = period(since, until, datetime.now(RHODE_ISLAND).date())
    except PeriodError as refused:
        raise HTTPException(422, str(refused)) from None

    def run() -> WorkerEventsOut:
        try:
            out, shown = WorkerActivity(session).events(staff_id, since, until, before)
        except StaffNotFoundError:
            raise HTTPException(404, "staff member not found") from None
        log = default_audit_log()
        log.record(AuditAction.READ, "worker_activity", [staff_id])
        if shown:
            log.record(
                AuditAction.READ,
                "audit_event",
                [e.event_id for e in shown],
                subject_person_ids=[p for e in shown for p in e.subject_person_ids],
                fields=sorted(EVENT_FIELDS),
            )
        return out

    return await run_in_threadpool(run)
