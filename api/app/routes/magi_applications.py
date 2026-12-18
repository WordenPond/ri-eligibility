"""MAGI Medicaid applications (#42): docs/architecture/magi-application.md. The work of each
endpoint is shared with the other applications decided from the evidence."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import (
    SsiDeterminationsOut,
    decide,
    decisions,
    file,
    listed,
    recorded,
)
from app.routes.security import authorize
from app.schemas.magi_application import MagiApplicationIn
from app.schemas.msp_application import (
    DecideMspIn,
    SsiApplicationListIn,
    SsiApplicationOut,
    SsiApplicationPage,
    SsiDeterminationSummary,
)
from app.schemas.snap_application import SnapApplicationCreated
from app.services.magi_applications import MagiApplicationService

router = APIRouter(prefix="/v1/magi/applications", tags=["magi"])
Db = Annotated[Session, Depends(get_db)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: MagiApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its household's facts as evidence, in one transaction. A
    retry with the same ``submission_key`` returns the one recorded, with 200."""
    return await file(MagiApplicationService(session), body, response, session)


@router.get("")
async def list_applications(
    how: Annotated[SsiApplicationListIn, Query()],
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationPage:
    """A page of applications, newest first. Each row shows only the applicant's name, the
    dates and whether it is decided."""
    return await listed(MagiApplicationService(session), how, session)


@router.get("/{application_id}")
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationOut:
    """The application's dates and its people, with whether each one applies. 404 if unknown."""
    return await recorded(MagiApplicationService(session), application_id, session)


@router.get("/{application_id}/determinations")
async def list_determinations(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Db,
) -> list[SsiDeterminationSummary]:
    """The decisions on the application, newest first. 404 if unknown."""
    return await decisions(MagiApplicationService(session), application_id, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying, from the evidence on record, and grant a period
    to each one who passes. 409 when nothing can be decided yet, and then nothing is recorded."""
    service = MagiApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)
