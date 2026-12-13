"""Show a stored determination (#113), and replay it (#23): does today's system reproduce it
exactly?"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.models.determinations import Determination
from app.routes.security import authorize
from app.rules import Outcome
from app.schemas.determination import DeterminationOut
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService

router = APIRouter(prefix="/v1/determinations", tags=["determinations"])

# What the response shows (column names only), for the audit log.
DISCLOSED_FIELDS = ("application_id", "dates", "outcome", "reason_codes", "trace", "created_at")


def disclose(session: Session, row: Determination) -> DeterminationOut:
    """The determination as a response, recorded as shown to the user. The trace has facts about
    everyone on the application, and the audit event names all of them."""
    default_audit_log().record_disclosure(session, [row], fields=DISCLOSED_FIELDS)
    return DeterminationOut.of(row)


@router.get("/{determination_id}")
async def read_determination(
    determination_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> DeterminationOut:
    def run() -> DeterminationOut:
        try:
            row = DeterminationService(session).get(determination_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="determination not found") from None
        return disclose(session, row)

    return await run_in_threadpool(run)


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
