"""What is waiting on a worker (#48): docs/architecture/task-queues.md."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.base import Base
from app.db.session import get_db
from app.routes.security import authorize
from app.schemas.task_queues import TasksOut
from app.services.audit import default_audit_log
from app.services.task_queues import TaskQueues

router = APIRouter(prefix="/v1/tasks", tags=["tasks"])

# Determinations' columns shown (names only); a changed record shows only when it changed.
DETERMINATION_FIELDS = ("application_id", "person_id", "dates", "outcome", "created_at")
APPLICATION_FIELDS = ("program", "application_date", "applicant_person_id")
NAME_FIELDS = ("given_name", "family_name")
NOTICE_FIELDS = ("determination_id", "kind", "given_on")
CASE_FIELDS = ("program", "case_head_person_id", "renewal_due_date")
CHANGED_FIELDS = ("recorded_period",)
DRAFT_FIELDS = ("form", "application_date", "saved_at")
HEARING_FIELDS = ("program", "application_id", "determination_id", "requested_on", "expedited")


def _fields(table: str) -> tuple[str, ...]:
    return {
        "determination": DETERMINATION_FIELDS,
        "application": APPLICATION_FIELDS,
        "person_name": NAME_FIELDS,
        "notice_delivery": NOTICE_FIELDS,
        "eligibility_case": CASE_FIELDS,
        "application_draft": DRAFT_FIELDS,
        "hearing_request": HEARING_FIELDS,
        "hearing_schedule": ("scheduled_for",),
        "hearing_decision": ("redecide_application_id", "redecide_month"),
    }.get(table, CHANGED_FIELDS)


@router.get("")
async def read_tasks(
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> TasksOut:
    """Applications to decide, notices to give, changes to decide, renewals due, hearings and
    applications saved to finish later, each the longest waiting first."""

    def run() -> TasksOut:
        found = TaskQueues(session).read()
        by_table: dict[str, dict[object, Base]] = {}
        for row in found.rows:
            by_table.setdefault(row.__tablename__, {})[row.id] = row  # type: ignore[attr-defined]
        for table, rows in sorted(by_table.items()):
            default_audit_log().record_disclosure(
                session, list(rows.values()), fields=_fields(table)
            )
        return found.out

    return await run_in_threadpool(run)
