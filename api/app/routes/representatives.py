"""Authorized representatives (#42): docs/architecture/authorized-representatives.md. A worker
records who acts for a person, or for a SNAP household's applicant, and when it ends."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.db.temporal import EvidenceSource
from app.notices.snap import RHODE_ISLAND
from app.routes.security import authorize
from app.schemas.representatives import (
    RepresentativeEndIn,
    RepresentativeIn,
    RepresentativeOut,
    RepresentativesOut,
)
from app.services.audit import default_audit_log
from app.services.evidence import FactNotFoundError
from app.services.person import PersonNotFoundError
from app.services.representatives import (
    RepresentativeNotFoundError,
    RepresentativeRefusedError,
    Representatives,
)

router = APIRouter(prefix="/v1/people/{person_id}/representatives", tags=["people"])
Db = Annotated[Session, Depends(get_db)]
NOT_KEPT = {"source", "disqualified_for_fraud"}


def _today() -> datetime:
    return datetime.now(RHODE_ISLAND)


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_representative(
    person_id: uuid.UUID,
    body: RepresentativeIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> RepresentativeOut:
    """Record a designation, in force from ``signed_on``. 404 for an unknown person; 422 with
    every reason the law doesn't allow it (``confidentiality_not_affirmed``,
    ``written_approval_needed``, ``representative_disqualified``, ``future_date``)."""

    def run() -> RepresentativeOut:
        try:
            row = Representatives(session).record(
                person_id,
                body.model_dump(mode="json", exclude=NOT_KEPT),
                EvidenceSource(body.source),
                body.disqualified_for_fraud,
                _today().date(),
            )
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        except RepresentativeRefusedError as error:
            detail = [
                {"type": kind, "loc": ["body", *loc], "msg": msg}
                for kind, loc, msg in error.problems
            ]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from None
        session.commit()
        return RepresentativeOut(
            **body.model_dump(exclude=NOT_KEPT),
            lineage_id=row.lineage_id,
            valid_from=row.valid_period.lower,
            valid_to=row.valid_period.upper,
        )

    return await run_in_threadpool(run)


@router.get("")
async def list_representatives(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> RepresentativesOut:
    """Every designation, in force or ended, the earliest first. 404 for an unknown person."""

    def run() -> RepresentativesOut:
        try:
            found = Representatives(session).listed(person_id)
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        if found:
            fields = ("attributes", "valid_period")
            default_audit_log().record_disclosure(session, [d.row for d in found], fields=fields)
        return RepresentativesOut(
            representatives=[
                RepresentativeOut(
                    **d.value.model_dump(),
                    lineage_id=d.row.lineage_id,
                    valid_from=d.row.valid_period.lower,
                    valid_to=d.row.valid_period.upper,
                )
                for d in found
            ]
        )

    return await run_in_threadpool(run)


@router.post("/{lineage_id}/end", status_code=status.HTTP_204_NO_CONTENT)
async def end_representative(
    person_id: uuid.UUID,
    lineage_id: uuid.UUID,
    body: RepresentativeEndIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """It no longer holds from ``ended_on`` (42 CFR 435.923(c)): withdrawn, given up, or the
    legal authority changed, on the day said, past or coming. 404 if the person is unknown, or
    no designation of theirs holds on that day."""

    def run() -> Response:
        try:
            Representatives(session).end(person_id, lineage_id, body.ended_on, _today().date())
        except (PersonNotFoundError, RepresentativeNotFoundError, FactNotFoundError):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)
