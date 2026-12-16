"""Check a SNAP application for benefits lost in a past month (7 CFR 273.17; 218-RICR-20-00-1
section 1.19, #171): docs/architecture/snap-restoration.md.

A worker asks explicitly; nothing checks for this on its own. Reads everyone's facts to work out
what should have been paid, so it needs the same permission as deciding an application.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.notices import Language
from app.params import ParameterError, UnreviewedParameterError
from app.routes.security import authorize
from app.schemas.snap_restoration import CheckRestorationIn, RestorationNoticeOut, RestorationOut
from app.services.audit import default_audit_log
from app.services.snap_applications import ApplicationNotFoundError
from app.services.snap_restoration import RestorationError, RestorationService
from app.services.snap_restoration_notice import NoRestorationNoticeError, RestorationNoticeService

router = APIRouter(prefix="/v1/snap/applications/{application_id}", tags=["snap"])

# What the response discloses from each table, for the audit log.
DISCLOSED_RESTORATION_FIELDS = (
    "benefit_month",
    "actual_amount",
    "correct_amount",
    "restorable",
    "restored_amount",
    "reason",
    "demo",
)
DISCLOSED_DETERMINATION_FIELDS = ("dates", "outcome", "reason_codes", "trace", "created_at")
DISCLOSED_NAME_FIELDS = ("given_name", "middle_name", "family_name", "suffix")


@router.post("/restoration", status_code=status.HTTP_201_CREATED)
async def check_restoration(
    application_id: uuid.UUID,
    body: CheckRestorationIn,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Annotated[Session, Depends(get_db)],
) -> RestorationOut:
    """Whether ``benefit_month`` was underpaid, and why: benefits lost through the agency's error,
    a reversed disqualification, or the agency acting too late on a reported change are restored
    as a lump sum added to the next issuance; benefits the household's own fault lost are not
    (218-RICR-20-00-1 section 1.19(D)). Records the check (``RestorationRecord``) whatever it
    finds; nothing here changes eligibility or asks for a notice. 409 when it can't be checked yet,
    and then nothing is recorded. The reason has the form of a validation error."""

    def run() -> RestorationOut:
        try:
            result = RestorationService(session).check(
                application_id, body.benefit_month, requested_on=body.requested_on
            )
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except RestorationError as exc:
            problem = {"type": exc.code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        except UnreviewedParameterError as exc:
            problem = {
                "type": "parameters_not_reviewed",
                "loc": ["path", "application_id"],
                "msg": str(exc),
            }
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        except ParameterError as exc:
            problem = {
                "type": "parameters_missing",
                "loc": ["path", "application_id"],
                "msg": str(exc),
            }
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        shown = RestorationOut.of(result)  # before the commit: unrecorded, nothing is saved
        log = default_audit_log()
        log.record_disclosure(session, [result.record], fields=DISCLOSED_RESTORATION_FIELDS)
        rows = [r for r in (result.original, result.correct) if r is not None]
        log.record_disclosure(session, rows, fields=DISCLOSED_DETERMINATION_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/restoration/{restoration_id}/notice")
async def read_restoration_notice(
    application_id: uuid.UUID,
    restoration_id: uuid.UUID,
    language: Language,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> RestorationNoticeOut:
    """The notice of a restoration check, in English or Spanish: what was restored and why, or
    why it was not (7 CFR 273.17(f); 218-RICR-20-00-1 section 1.19(H)). 404 when there is no such
    check on this application."""

    def run() -> RestorationNoticeOut:
        service = RestorationNoticeService(session)
        try:
            row = service.get_on(application_id, restoration_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="restoration check not found") from None
        try:
            written = service.notice(row, language)
        except NoRestorationNoticeError as exc:
            problem = {"type": exc.code, "loc": ["path", "restoration_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        log = default_audit_log()
        log.record_disclosure(session, [row], fields=DISCLOSED_RESTORATION_FIELDS)
        log.record_disclosure(session, [written.name], fields=DISCLOSED_NAME_FIELDS)
        return written.out

    return await run_in_threadpool(run)
