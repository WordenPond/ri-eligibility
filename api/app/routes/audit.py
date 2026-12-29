"""Accounting of access: who touched a person's record, and why (never the data itself)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.schemas.access_history import AccessHistoryOut
from app.services.access_history import AccessHistory

router = APIRouter(prefix="/v1/audit", tags=["audit"])


@router.get("/people/{person_id}/access-history")
async def access_history(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.AUDIT_READ))],
    session: Annotated[Session, Depends(get_db)],
    before: Annotated[int | None, Query(ge=1)] = None,
) -> AccessHistoryOut:
    """Everyone who touched this person's record, newest first, a page at a time. Reading it is
    itself recorded against them."""
    return await run_in_threadpool(AccessHistory(session).read, person_id, before)
