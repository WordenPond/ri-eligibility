"""A person's sex assigned at birth (#51): docs/architecture/x12-834.md. Voluntary, as on the one
application: a worker records it when the person tells them, or corrects it. A managed care plan
is paid by it for some rate cells, and T-MSIS reports it. It decides no one's eligibility."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.person import SexAtBirth
from app.routes.security import authorize
from app.services.evidence import Provenance
from app.services.person import PersonNotFoundError, PersonService

router = APIRouter(prefix="/v1/people/{person_id}/sex-at-birth", tags=["people"])
Db = Annotated[Session, Depends(get_db)]


class SexAtBirthIn(BaseModel):
    """``unknown`` when the person would rather not say. ``source``: what shows it."""

    model_config = ConfigDict(extra="forbid")

    sex_at_birth: Literal["female", "male", "unknown"]
    source: Literal["self_attested", "document", "caseworker"]


@router.put("", status_code=status.HTTP_204_NO_CONTENT)
async def record_sex_at_birth(
    person_id: uuid.UUID,
    body: SexAtBirthIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record it on the person's record, or the one it was merged into. 404 for an unknown
    person. Never returned."""

    def run() -> None:
        people = PersonService(session)
        source = EvidenceSource(body.source)
        proof = Provenance(
            source,
            VerificationStatus.VERIFIED
            if source is EvidenceSource.DOCUMENT
            else VerificationStatus.UNVERIFIED,
        )
        try:
            survivor = people.resolve(person_id).id
            people.correct_sex_at_birth(survivor, SexAtBirth(body.sex_at_birth), proof)
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        session.commit()

    await run_in_threadpool(run)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
