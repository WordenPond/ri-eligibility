"""A person's Medicare Beneficiary Identifier (#50): docs/architecture/tmsis.md. A worker records
it; T-MSIS needs it for everyone on Medicare. It is never returned."""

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
from app.schemas.medicare_number import MedicareNumberIn, MedicareNumberOut
from app.services.medicare_number import MedicareNumberError, MedicareNumbers
from app.services.person import PersonNotFoundError

router = APIRouter(prefix="/v1/people/{person_id}/medicare-number", tags=["people"])
Db = Annotated[Session, Depends(get_db)]
VERIFYING = {EvidenceSource.DOCUMENT, EvidenceSource.CMS_MMA}
REFUSED = {
    "medicare_number_invalid": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "medicare_number_in_use": status.HTTP_409_CONFLICT,
    "being_changed": status.HTTP_409_CONFLICT,
}


@router.put("")
async def record_medicare_number(
    person_id: uuid.UUID,
    body: MedicareNumberIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> MedicareNumberOut:
    """Record the person's MBI from today. 404 for an unknown person; 422
    ``medicare_number_invalid``; 409 ``medicare_number_in_use`` when it is someone else's, or
    ``being_changed``; 429 ``too_many_numbers`` past the user's limit, with ``Retry-After``."""

    def run() -> MedicareNumberOut:
        source = EvidenceSource(body.source)
        try:
            done = MedicareNumbers(session).record(
                person_id,
                body.number.get_secret_value(),
                source,
                source in VERIFYING,
                datetime.now(RHODE_ISLAND).date(),
            )
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        except MedicareNumberError as error:
            session.rollback()  # nothing is recorded; the count is in the audit log already
            detail = {"type": error.kind, "msg": str(error)}
            if error.retry_after is not None:
                wait = {"Retry-After": str(error.retry_after)}
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS, detail=detail, headers=wait
                ) from None
            raise HTTPException(REFUSED[error.kind], detail=detail) from None
        session.commit()
        verified = done.row.verification_status is VerificationStatus.VERIFIED
        return MedicareNumberOut(changed=done.changed, verified=verified)

    return await run_in_threadpool(run)
