"""Medicare Savings Program applications (#231): docs/architecture/msp-application.md. The work
of both endpoints is shared with the other applications decided by the SSI method."""

import uuid
from datetime import date
from itertools import groupby
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.determinations import disclose
from app.routes.security import authorize
from app.schemas.determination import DeterminationOut
from app.schemas.msp_application import (
    DecideMspIn,
    MspApplicationIn,
    SsiApplicationListIn,
    SsiApplicationOut,
    SsiApplicationPage,
    SsiDeterminationSummary,
)
from app.schemas.snap_application import PersonRefOut, SnapApplicationCreated
from app.services.audit import default_audit_log
from app.services.msp_applications import MspApplicationService
from app.services.snap_applications import ApplicationNotFoundError, SubmissionConflictError
from app.services.snap_determinations import CannotDecideError
from app.services.ssi_applications import SsiApplicationService

router = APIRouter(prefix="/v1/msp/applications", tags=["msp"])
Db = Annotated[Session, Depends(get_db)]


SEGMENT_FIELDS = ["person_id", "eligibility_group", "period", "determination_id"]
# What each read shows from each table (column names only), for the audit log.
LIST_DISCLOSED_FIELDS = {
    "application": ("application_date", "applicant_person_id", "status", "created_at"),
    "person_name": ("given_name", "family_name"),
}
DISCLOSED_FIELDS = {
    **LIST_DISCLOSED_FIELDS,
    "application_person": ("person_id", "ref"),
    "person_fact": ("applying",),
}
DETERMINATION_LIST_FIELDS = ["person_id", "dates", "outcome", "created_at"]


class GrantedOut(BaseModel):
    """A period a decision made someone eligible for, from ``start`` until the day before
    ``end``."""

    person_id: uuid.UUID
    determination_id: uuid.UUID
    eligibility_group: str
    start: date
    end: date


class SsiDeterminationsOut(BaseModel):
    """One determination for each person applying, the applicant first, and the eligibility
    those that passed granted: none for a decision that gives nothing more than is on record."""

    determinations: list[DeterminationOut]
    granted: list[GrantedOut]


async def file(
    service: SsiApplicationService[Any, Any], body: Any, response: Response, session: Session
) -> SnapApplicationCreated:
    """Record an application, or return the one recorded with the same key (200)."""

    def run() -> SnapApplicationCreated:
        try:
            application, listed, replayed = service.submit(body)
        except SubmissionConflictError:
            problem = {
                "type": "submission_changed",
                "loc": ["body", "submission_key"],
                "msg": "This submission was already recorded with different answers",
            }
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        if replayed:
            response.status_code = status.HTTP_200_OK
        default_audit_log().record_disclosure(
            session, listed, fields=["application_id", "person_id", "ref"]
        )
        session.commit()
        return SnapApplicationCreated(
            application_id=application.id,
            people=[PersonRefOut(ref=p.ref, person_id=p.person_id) for p in listed],
        )

    return await run_in_threadpool(run)


def disclosed(session: Session, rows: list[Any], fields: dict[str, tuple[str, ...]]) -> None:
    """Record what a read showed, one event for each table."""
    ordered = sorted(rows, key=lambda row: row.__tablename__)
    for table, same in groupby(ordered, key=lambda row: row.__tablename__):
        default_audit_log().record_disclosure(session, list(same), fields=fields[table])


async def listed(
    service: SsiApplicationService[Any, Any], how: SsiApplicationListIn, session: Session
) -> SsiApplicationPage:
    def run() -> SsiApplicationPage:
        found = service.list_applications(how)
        disclosed(session, found.rows, LIST_DISCLOSED_FIELDS)
        return found.out

    return await run_in_threadpool(run)


async def recorded(
    service: SsiApplicationService[Any, Any], application_id: uuid.UUID, session: Session
) -> SsiApplicationOut:
    def run() -> SsiApplicationOut:
        try:
            found = service.as_recorded(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        disclosed(session, found.rows, DISCLOSED_FIELDS)
        return found.out

    return await run_in_threadpool(run)


async def decisions(
    service: SsiApplicationService[Any, Any], application_id: uuid.UUID, session: Session
) -> list[SsiDeterminationSummary]:
    def run() -> list[SsiDeterminationSummary]:
        try:
            found = service.list_determinations(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        if found.rows:
            default_audit_log().record_disclosure(
                session, found.rows, fields=DETERMINATION_LIST_FIELDS
            )
        return found.out

    return await run_in_threadpool(run)


async def decide(
    service: SsiApplicationService[Any, Any],
    application_id: uuid.UUID,
    how: DecideMspIn,
    session: Session,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying; 409, with nothing recorded, when nothing can be
    decided yet."""

    def run() -> SsiDeterminationsOut:
        try:
            rows, granted = service.determine(application_id, how.month)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except CannotDecideError as exc:
            problem = {"type": exc.code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        shown = [disclose(session, row) for row in rows]  # before the commit
        if granted:
            default_audit_log().record_disclosure(
                session, [g.segment for g in granted], fields=SEGMENT_FIELDS
            )
        session.commit()
        return SsiDeterminationsOut(
            determinations=shown,
            granted=[
                GrantedOut(
                    person_id=g.person_id,
                    determination_id=g.determination_id,
                    eligibility_group=g.eligibility_group,
                    start=g.start,
                    end=g.end,
                )
                for g in granted
            ],
        )

    return await run_in_threadpool(run)


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: MspApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its facts as evidence, in one transaction. A retry with the
    same ``submission_key`` returns the one recorded, with 200."""
    return await file(MspApplicationService(session), body, response, session)


@router.get("")
async def list_applications(
    how: Annotated[SsiApplicationListIn, Query()],
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationPage:
    """A page of applications, newest first, for a worker looking for one. Filters by date filed
    and by whether it is decided. Each row shows only the applicant's name, the dates and whether
    it is decided."""
    return await listed(MspApplicationService(session), how, session)


@router.get("/{application_id}")
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationOut:
    """The application's dates and its people, with whether each one applies. 404 if unknown."""
    return await recorded(MspApplicationService(session), application_id, session)


@router.get("/{application_id}/determinations")
async def list_determinations(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Db,
) -> list[SsiDeterminationSummary]:
    """The decisions on the application, newest first: whom and which month each is about, and
    its outcome. 404 if unknown."""
    return await decisions(MspApplicationService(session), application_id, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying, from the evidence on record. 409 when nothing
    can be decided yet, and then nothing is recorded."""
    service = MspApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)
