"""Every version of the records about the people on a SNAP application, for hearings (#156):
docs/architecture/snap-answers.md.

For those who may see a determination. Assisters may not: they would see a match in the
disqualification records.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.routes.snap_answers import disclose
from app.schemas.snap_answers import HistoryOut
from app.services.snap_applications import ApplicationNotFoundError
from app.services.snap_history import SnapHistory

router = APIRouter(prefix="/v1/snap/applications/{application_id}", tags=["snap"])


@router.get("/history")
async def read_history(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
    record_id: uuid.UUID | None = None,
) -> HistoryOut:
    """What was recorded, by whom and when, also what was ruled out since. With ``record_id``,
    only that record."""

    def run() -> HistoryOut:
        not_found = HTTPException(status.HTTP_404_NOT_FOUND, detail="not found")
        try:
            history = SnapHistory(session, application_id)
        except ApplicationNotFoundError:
            raise not_found from None
        found = history.read(record_id)
        if record_id and not found:
            raise not_found
        disclose(session, [row for each in found for row in each.rows])
        return HistoryOut(records=history.out(found))

    return await run_in_threadpool(run)
