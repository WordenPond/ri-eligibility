"""Applications for Medicaid for elders and adults with disabilities (#231):
docs/architecture/ead-application.md."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import SsiDeterminationsOut, decide, file
from app.routes.security import authorize
from app.schemas.ead_application import EadApplicationIn
from app.schemas.msp_application import DecideMspIn
from app.schemas.snap_application import SnapApplicationCreated
from app.services.ead_applications import EadApplicationService

router = APIRouter(prefix="/v1/ead/applications", tags=["ead"])
Db = Annotated[Session, Depends(get_db)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: EadApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its facts as evidence, in one transaction. A retry with the
    same ``submission_key`` returns the one recorded, with 200."""
    return await file(EadApplicationService(session), body, response, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying, from the evidence on record: the month of
    application by default, or a later one, or one of the retroactive months. 409 when nothing
    can be decided yet, and then nothing is recorded."""
    service = EadApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)
