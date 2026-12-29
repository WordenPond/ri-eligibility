"""What was asked for to decide an EAD or LTSS application, and the day it came (#366):
docs/architecture/complete-applications.md."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.schemas.information_request import (
    InformationRequestIn,
    InformationRequestOut,
    InformationRequestsOut,
    ReceivedIn,
)
from app.services.audit import default_audit_log
from app.services.information_requests import Asking, InformationRequests, RequestRefusedError

router = APIRouter(
    prefix="/v1/medicaid/applications/{application_id}/requests", tags=["information requests"]
)
Db = Annotated[Session, Depends(get_db)]
Reader = Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))]
Worker = Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))]
FIELDS = ("item", "everyone", "asked_on", "received_on")


async def _answer(
    session: Session,
    application_id: uuid.UUID,
    act: Callable[[InformationRequests, Asking], object] | None = None,
) -> InformationRequestsOut:
    """Do what was asked, if anything, and show the requests on record after it."""

    def run() -> InformationRequestsOut:
        requests = InformationRequests(session)
        try:
            asking = requests.of_application(application_id)
            if act is not None:
                act(requests, asking)
        except LookupError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        except RequestRefusedError as refused:
            code = (
                status.HTTP_409_CONFLICT
                if refused.code == "already_received"
                else status.HTTP_422_UNPROCESSABLE_CONTENT
            )
            problem = {"type": refused.code, "loc": ["body"], "msg": str(refused)}
            raise HTTPException(code, detail=[problem]) from None
        rows = requests.on_record(asking)
        shown = InformationRequestsOut(requests=[InformationRequestOut.of(row) for row in rows])
        if rows:
            default_audit_log().record_disclosure(session, rows, fields=FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("")
async def read_information_requests(
    application_id: uuid.UUID, _: Reader, session: Db
) -> InformationRequestsOut:
    """What was asked for, and the day each came. 404 for any application but EAD and LTSS: no
    other is complete only once what was asked for has come (210-RICR-40-00-2 section
    2.6(A)(5))."""
    return await _answer(session, application_id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_information_request(
    application_id: uuid.UUID, body: InformationRequestIn, _: Worker, session: Db
) -> InformationRequestsOut:
    """Record that something was asked for. 422 ``not_about_person``, ``before_start``,
    ``received_before_asked`` or ``future_date``."""
    return await _answer(
        session,
        application_id,
        lambda r, a: r.record(a, body.item, body.asked_on, body.received_on, body.person_id),
    )


@router.post("/{request_id}/received")
async def record_information_received(
    application_id: uuid.UUID, request_id: uuid.UUID, body: ReceivedIn, _: Worker, session: Db
) -> InformationRequestsOut:
    """Record the day it came. 409 ``already_received``."""
    return await _answer(
        session, application_id, lambda r, a: r.receive(a, request_id, body.received_on)
    )


@router.post("/{request_id}/retraction")
async def retract_information_request(
    application_id: uuid.UUID, request_id: uuid.UUID, _: Worker, session: Db
) -> InformationRequestsOut:
    """It was recorded in error. Its history is kept."""
    return await _answer(session, application_id, lambda r, a: r.retract(a, request_id))
