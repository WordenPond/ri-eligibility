"""Replaying a stored determination (#23): does today's system reproduce it exactly?"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.rules import Outcome
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService

router = APIRouter(prefix="/v1/determinations", tags=["determinations"])


class ReplayOut(BaseModel):
    determination_id: uuid.UUID
    identical: bool
    outcome: Outcome
    original_outcome: Outcome
    code_changed: bool
    differences: list[str]  # paths in the explanation trace, never values


@router.post("/{determination_id}/replay")
async def replay(
    determination_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_REPLAY))],
    session: Annotated[Session, Depends(get_db)],
) -> ReplayOut:
    def run() -> ReplayOut:
        service = DeterminationService(session)
        try:
            result = service.replay(determination_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="determination not found") from None
        # The outcomes are about a person: record that they left the server.
        default_audit_log().record_disclosure(
            session, [service.get(determination_id)], fields=["outcome"]
        )
        return ReplayOut(**vars(result))

    return await run_in_threadpool(run)
