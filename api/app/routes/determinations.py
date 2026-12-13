"""Show a stored determination (#113) and its notice (#114), and replay it (#23): does today's
system reproduce it exactly?"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.models.determinations import Determination
from app.notices import Language
from app.routes.security import authorize
from app.rules import Outcome
from app.schemas.determination import DeterminationOut
from app.schemas.notice import NoticeOut
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService
from app.services.notices import NoNoticeError, NoticeService

router = APIRouter(prefix="/v1/determinations", tags=["determinations"])

# What the response shows (column names only), for the audit log.
DISCLOSED_FIELDS = ("application_id", "dates", "outcome", "reason_codes", "trace", "created_at")
DISCLOSED_NAME_FIELDS = ("given_name", "middle_name", "family_name", "suffix")  # in a notice


def _find(session: Session, determination_id: uuid.UUID) -> Determination:
    try:
        return DeterminationService(session).get(determination_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="determination not found") from None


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
        return disclose(session, _find(session, determination_id))

    return await run_in_threadpool(run)


@router.get("/{determination_id}/notice")
async def read_notice(
    determination_id: uuid.UUID,
    language: Language,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> NoticeOut:
    """The approval or denial notice of a SNAP decision, in English or Spanish. 409 when there is
    none to give. The reason has the form of a validation error."""

    def run() -> NoticeOut:
        row = _find(session, determination_id)
        try:
            notice = NoticeService(session).notice(row, language)
        except NoNoticeError as exc:
            problem = {"type": exc.code, "loc": ["path", "determination_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        log = default_audit_log()
        log.record_disclosure(session, [row], fields=DISCLOSED_FIELDS)
        log.record_disclosure(session, notice.names, fields=DISCLOSED_NAME_FIELDS)
        return notice.out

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
        row = _find(session, determination_id)
        result = DeterminationService(session).replay(determination_id)
        # The outcomes are about a person: record that they left the server.
        default_audit_log().record_disclosure(session, [row], fields=["outcome"])
        return ReplayOut(**vars(result))

    return await run_in_threadpool(run)
