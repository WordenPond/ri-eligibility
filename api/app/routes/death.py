"""A person's death (#52): docs/architecture/death.md. A worker records that someone died, or
that a death on record was reported in error."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.db.temporal import EvidenceSource, VerificationStatus
from app.notices.snap import RHODE_ISLAND
from app.routes.security import authorize
from app.schemas.death import DeathIn, DeathOut, DeathRetractionIn, DecidedOut, RestoredOut
from app.services.death_endings import DeathEndings, Decided
from app.services.deaths import DeathNotFoundError, DeathRefusedError, Deaths
from app.services.person import PersonNotFoundError

router = APIRouter(prefix="/v1/people/{person_id}/death", tags=["people"])
Db = Annotated[Session, Depends(get_db)]


def _today() -> datetime:
    return datetime.now(RHODE_ISLAND)


def _shown(decided: list[Decided]) -> list[DecidedOut]:
    return [
        DecidedOut(
            application_id=d.application_id,
            month=d.month,
            determination_ids=list(d.determination_ids),
            waiting=d.waiting,
        )
        for d in decided
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_death(
    person_id: uuid.UUID,
    body: DeathIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    __: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
) -> DeathOut:
    """Record that the person died on ``died_on``. A confirmed death (a document or SSA's data)
    decides at once the month after it on each application that still gives the person Medicaid
    then (``decided``): the decision fails, and its notice, once given, ends the coverage from
    that month. 404 for an unknown person; 409 ``already_recorded`` when a death is on record
    (retract it first); 422 ``future_date`` or ``before_birth``."""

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
        decided = (
            DeathEndings(session).end(person_id, body.died_on)
            if row.verification_status is VerificationStatus.VERIFIED
            else []
        )
        session.commit()
        return DeathOut(lineage_id=row.lineage_id, decided=_shown(decided))

    return await run_in_threadpool(run)


@router.post("/retraction")
async def retract_death(
    person_id: uuid.UUID,
    body: DeathRetractionIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    __: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
) -> RestoredOut:
    """The death on record was reported in error. Each month decided as failing for it is
    decided again (``decided``), and what passes is granted again. 404 for an unknown person, or
    one with no death on record."""

    def run() -> RestoredOut:
        try:
            Deaths(session).retract(person_id, EvidenceSource(body.source), _today().date())
        except (PersonNotFoundError, DeathNotFoundError):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        decided = DeathEndings(session).restore(person_id)
        session.commit()
        return RestoredOut(decided=_shown(decided))

    return await run_in_threadpool(run)
