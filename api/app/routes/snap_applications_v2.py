"""Version 2 of the SNAP application contract (#125): version 1 and the questions it doesn't ask.
docs/architecture/snap-application.md. Everything else about an application stays under ``/v1``.
"""

import uuid
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.routes.snap_applications import DISCLOSED_FIELDS, file_application
from app.schemas.snap_application import IsoDate, SnapApplicationCreated
from app.schemas.snap_application_v2 import (
    SnapApplicationV2In,
    SnapApplicationV2Out,
    SnapIntakeAgesOut,
)
from app.services.audit import default_audit_log
from app.services.snap_applications import (
    AddressNotUsableError,
    ApplicationNotFoundError,
    SnapApplicationService,
)
from app.services.snap_intake import intake_ages

router = APIRouter(prefix="/v2/snap", tags=["snap"])
Db = Annotated[Session, Depends(get_db)]

DISCLOSED = DISCLOSED_FIELDS | {
    "residence": ("living_arrangement", "address_id"),
    "address": ("line1", "line2", "city", "state", "zip5"),
    "person_fact": ("fact_type_code", "attributes"),
}


def address_refused(*where: str) -> HTTPException:
    """422: the address at ``where`` in the body can't be recorded."""
    problem = {
        "type": "address_not_usable",
        "loc": ["body", *where],
        "msg": "Enter the address with its street and city",
    }
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[problem])


@router.post("/applications", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: SnapApplicationV2In,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application, as version 1 does, with the answers it doesn't ask for. One that
    is left out stays open, and is never taken for a "no"."""

    def run() -> SnapApplicationCreated:
        try:
            return file_application(body, response, session)
        except AddressNotUsableError:
            raise address_refused("household", "home", "address") from None

    return await run_in_threadpool(run)


@router.get("/applications/{application_id}", response_model_exclude_none=True)
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SnapApplicationV2Out:
    """The application as recorded. One filed as version 1 has none of the new answers."""

    def run() -> SnapApplicationV2Out:
        try:
            recorded = SnapApplicationService(session).as_recorded_v2(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        for table, rows in groupby(recorded.rows, key=lambda row: row.__tablename__):
            default_audit_log().record_disclosure(session, list(rows), fields=DISCLOSED[table])
        return recorded.out

    return await run_in_threadpool(run)


@router.get("/intake-ages")
async def read_intake_ages(
    on: IsoDate,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapIntakeAgesOut:
    """The ages at which the answers of version 2 can matter, for an application of this date."""
    return await run_in_threadpool(lambda: SnapIntakeAgesOut(ages=intake_ages(session, on)))
