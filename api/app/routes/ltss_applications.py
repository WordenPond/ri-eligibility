"""Applications for Medicaid long-term services and supports (#231):
docs/architecture/ltss-application.md."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import SsiDeterminationsOut, decide, file
from app.routes.security import authorize
from app.schemas.ltss_application import LtssApplicationIn
from app.schemas.msp_application import DecideMspIn
from app.schemas.snap_application import SnapApplicationCreated
from app.services.ltss_applications import LtssApplicationService

router = APIRouter(prefix="/v1/ltss/applications", tags=["ltss"])
Db = Annotated[Session, Depends(get_db)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: LtssApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its facts as evidence, in one transaction. A retry with the
    same ``submission_key`` returns the one recorded, with 200."""
    return await file(LtssApplicationService(session), body, response, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for the applicant, from the evidence on record: the month of application
    by default, or a later one, or one before it that the application asked for. 409 when
    nothing can be decided yet, and then nothing is recorded."""
    service = LtssApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)
