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
from app.models.determinations import Determination, FtiNotVisibleError
from app.notices import Language
from app.routes.security import authorize
from app.rules import Outcome
from app.schemas.determination import DeterminationOut
from app.schemas.notice import DeliveryOut, NoticeOut, RecordDeliveryIn
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService
from app.services.notices import DeliveryError, NoNoticeError, NoticeService

router = APIRouter(prefix="/v1/determinations", tags=["determinations"])

# What the response shows (column names only), for the audit log.
DISCLOSED_FIELDS = ("application_id", "dates", "outcome", "reason_codes", "trace", "created_at")
DISCLOSED_NAME_FIELDS = ("given_name", "middle_name", "family_name", "suffix")  # in a notice
# A record that a notice was given (no applicant values, only how and when).
# Whom a copy of a notice goes to (#42): the representative's name and organization.
DISCLOSED_COPY_FIELDS = ("attributes.name", "attributes.organization")
DISCLOSED_DELIVERY_FIELDS = (
    "representative_lineage_id",
    "language",
    "wording_version",
    "kind",
    "method",
    "given_on",
    "effective_on",
)


def _find(session: Session, determination_id: uuid.UUID) -> Determination:
    try:
        return DeterminationService(session).get(determination_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="determination not found") from None


def _fti_refused() -> HTTPException:
    """403: the determination used federal tax information, and this request may not read it:
    the role lacks ``fti:read``, or the purpose isn't one FTI may be used for (#88)."""
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        detail="this determination used federal tax information, which this request may not read",
    )


def disclose(session: Session, row: Determination) -> DeterminationOut:
    """The determination as a response, recorded as shown to the user. The trace has facts about
    everyone on the application, and the audit event names all of them. Built before the event
    is recorded: what can't be shown is not recorded as shown."""
    try:
        shown = DeterminationOut.of(row)
    except FtiNotVisibleError:
        raise _fti_refused() from None
    default_audit_log().record_disclosure(session, [row], fields=DISCLOSED_FIELDS)
    return shown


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
    representative: uuid.UUID | None = None,
) -> NoticeOut:
    """The notice of a SNAP decision, in English or Spanish: an approval, a denial, or a change of
    what was approved before. With ``representative``, the copy for that authorized
    representative (#42); ``copies`` names everyone who gets one. 409 when there is none to give
    (``not_a_representative`` for a copy nobody gets). The reason has the form of a validation
    error."""

    def run() -> NoticeOut:
        row = _find(session, determination_id)
        try:
            notice = NoticeService(session).notice(row, language, representative)
        except NoNoticeError as exc:
            problem = {"type": exc.code, "loc": ["path", "determination_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        log = default_audit_log()
        log.record_disclosure(session, [row], fields=DISCLOSED_FIELDS)
        log.record_disclosure(session, notice.names, fields=DISCLOSED_NAME_FIELDS)
        if notice.designations:
            log.record_disclosure(session, notice.designations, fields=DISCLOSED_COPY_FIELDS)
        return notice.out

    return await run_in_threadpool(run)


@router.post("/{determination_id}/notice/given", status_code=status.HTTP_201_CREATED)
async def record_notice_given(
    determination_id: uuid.UUID,
    body: RecordDeliveryIn,
    _: Annotated[Principal, Depends(authorize(Permission.NOTICE_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> DeliveryOut:
    """Record that the household was given this SNAP notice, in which language, when and how; or,
    with ``representative``, the copy for that authorized representative (#42).
    409 when there is no such notice to give (same reasons as reading it); 422 when the date is
    in the future or before the decision. A notice that benefits are reduced or ended makes that
    take effect, on the day it names. So it is refused when a later decision was made (409), or
    when the household would have less than the notice period (422)."""

    def run() -> DeliveryOut:
        row = _find(session, determination_id)
        try:
            record = NoticeService(session).record_given(
                row, body.language, body.method, body.given_on, body.representative
            )
        except NoNoticeError as exc:
            problem = {"type": exc.code, "loc": ["path", "determination_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        except DeliveryError as exc:
            problem = {"type": "invalid_date", "loc": ["body", "given_on"], "msg": str(exc)}
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=[problem]) from None
        shown = DeliveryOut.of(record)  # before the commit: unrecorded, nothing is saved
        default_audit_log().record_disclosure(session, [record], fields=DISCLOSED_DELIVERY_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{determination_id}/notice/given")
async def list_notice_given(
    determination_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[DeliveryOut]:
    """Every record of this determination's notice being given, earliest first."""

    def run() -> list[DeliveryOut]:
        _find(session, determination_id)
        records = NoticeService(session).deliveries(determination_id)
        if records:
            default_audit_log().record_disclosure(
                session, records, fields=DISCLOSED_DELIVERY_FIELDS
            )
        return [DeliveryOut.of(r) for r in records]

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
        try:
            result = DeterminationService(session).replay(determination_id)
        except FtiNotVisibleError:  # replay reads the FTI part only with FTI access
            raise _fti_refused() from None
        # The outcomes are about a person: record that they left the server.
        default_audit_log().record_disclosure(session, [row], fields=["outcome"])
        return ReplayOut(**vars(result))

    return await run_in_threadpool(run)
