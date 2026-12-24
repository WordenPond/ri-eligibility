"""Where a person lives or gets mail, recorded by a worker (#50):
docs/architecture/tmsis.md#what-a-worker-records."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.base import Base
from app.db.session import get_db
from app.db.temporal import EvidenceSource
from app.models.household import Address, LivingArrangement, Residence, ResidenceType
from app.notices.snap import RHODE_ISLAND
from app.routes.security import authorize
from app.schemas.residences import ResidenceAddress, ResidenceIn, ResidenceOut, ResidencesOut
from app.services.audit import default_audit_log
from app.services.evidence import Provenance
from app.services.household import AddressIn, GraphConflictError, GraphError
from app.services.person import PersonNotFoundError
from app.services.residences import Residences

router = APIRouter(prefix="/v1/people/{person_id}/residences", tags=["people"])
Db = Annotated[Session, Depends(get_db)]
LINES = ("line1", "line2", "city", "state", "zip5", "zip4")


def _out(row: Residence, place: Address | None) -> ResidenceOut:
    return ResidenceOut(
        id=row.id,
        kind=row.residence_type.value,
        living_arrangement=row.living_arrangement.value,
        address=ResidenceAddress(**{f: getattr(place, f) for f in LINES}) if place else None,
        valid_from=row.valid_period.lower,
        valid_to=row.valid_period.upper,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_residence(
    person_id: uuid.UUID,
    body: ResidenceIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> ResidenceOut:
    """Record the person's home, temporary place or mailing address from ``valid_from``,
    ending the one of that kind before it. 404 for an unknown person; 422 for an address that
    can't be, or a home with none of someone not homeless (``address_invalid``); 409 if one of
    this kind is already recorded from a later day (``residence_conflict``)."""

    def run() -> ResidenceOut:
        said = Provenance(
            source=EvidenceSource(body.source), reported_on=datetime.now(RHODE_ISLAND).date()
        )
        address = AddressIn(**body.address.model_dump()) if body.address else None
        try:
            row = Residences(session).record(
                person_id,
                ResidenceType(body.kind),
                LivingArrangement(body.living_arrangement),
                address,
                body.valid_from,
                said,
            )
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        except GraphError as error:
            detail = [{"type": "address_invalid", "loc": ["body", "address"], "msg": str(error)}]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from None
        except GraphConflictError:
            session.rollback()
            conflict = {"type": "residence_conflict", "msg": "One is recorded from a later day"}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=conflict) from None
        session.commit()
        place = session.get(Address, row.address_id) if row.address_id else None
        return _out(row, place)

    return await run_in_threadpool(run)


@router.get("")
async def list_residences(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> ResidencesOut:
    """Every residence on record, in force or ended, the earliest first."""

    def run() -> ResidencesOut:
        try:
            rows = Residences(session).listed(person_id)
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        places = {r.id: session.get(Address, r.address_id) if r.address_id else None for r in rows}
        shown: list[Base] = [*rows, *[p for p in places.values() if p is not None]]
        if shown:
            default_audit_log().record_disclosure(session, shown)
        return ResidencesOut(residences=[_out(r, places[r.id]) for r in rows])

    return await run_in_threadpool(run)
