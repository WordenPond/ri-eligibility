"""A person's death (#52): docs/architecture/death.md. A worker records that someone died, or
that a death on record was reported in error."""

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
from app.schemas.death import DeathIn, DeathOut, DeathRetractionIn
from app.services.deaths import DeathNotFoundError, DeathRefusedError, Deaths
from app.services.person import PersonNotFoundError

router = APIRouter(prefix="/v1/people/{person_id}/death", tags=["people"])
Db = Annotated[Session, Depends(get_db)]


def _today() -> datetime:
    return datetime.now(RHODE_ISLAND)


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_death(
    person_id: uuid.UUID,
    body: DeathIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> DeathOut:
    """Record that the person died on ``died_on``. 404 for an unknown person; 409
    ``already_recorded`` when a death is on record (retract it first); 422 ``future_date`` or
    ``before_birth``."""

    def run() -> DeathOut:
        try:
            row = Deaths(session).record(
                person_id,
                body.died_on,
                body.reported_by,
                EvidenceSource(body.source),
                _today().date(),
            )
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        except DeathRefusedError as refused:
            code = (
                status.HTTP_409_CONFLICT
                if refused.reason == "already_recorded"
                else status.HTTP_422_UNPROCESSABLE_CONTENT
            )
            raise HTTPException(code, detail=refused.reason) from None
        session.commit()
        return DeathOut(lineage_id=row.lineage_id)

    return await run_in_threadpool(run)


@router.post("/retraction", status_code=status.HTTP_204_NO_CONTENT)
async def retract_death(
    person_id: uuid.UUID,
    body: DeathRetractionIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """The death on record was reported in error. 404 for an unknown person, or one with no
    death on record."""

    def run() -> Response:
        try:
            Deaths(session).retract(person_id, EvidenceSource(body.source), _today().date())
        except (PersonNotFoundError, DeathNotFoundError):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)
