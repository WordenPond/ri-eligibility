"""Facts a worker records about a person for the T-MSIS Eligible file (#50):
docs/architecture/tmsis.md#what-a-worker-records. Contact, the voluntary section 4302 questions,
and enrollment the State runs outside eligibility, one registered fact type each."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.db.temporal import EvidenceSource
from app.models.facts import PersonFact
from app.notices.snap import RHODE_ISLAND
from app.routes.security import authorize
from app.schemas.person_facts import PersonFactEndIn, PersonFactIn, PersonFactOut, PersonFactsOut
from app.services.audit import default_audit_log
from app.services.evidence import FactNotFoundError
from app.services.person import PersonNotFoundError
from app.services.person_facts import (
    RECORDABLE,
    PersonFactNotFoundError,
    PersonFactRefusedError,
    PersonFacts,
)

router = APIRouter(prefix="/v1/people/{person_id}/facts", tags=["people"])
Db = Annotated[Session, Depends(get_db)]
Code = Annotated[str, Path(pattern="^(" + "|".join(RECORDABLE) + ")$")]


def _today() -> datetime:
    return datetime.now(RHODE_ISLAND)


def _refused(error: PersonFactRefusedError) -> HTTPException:
    detail = [
        {"type": kind, "loc": ["body", *loc], "msg": msg} for kind, loc, msg in error.problems
    ]
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _out(row: PersonFact, attributes: dict[str, object]) -> PersonFactOut:
    return PersonFactOut(
        lineage_id=row.lineage_id,
        attributes=attributes,
        valid_from=row.valid_period.lower,
        valid_to=row.valid_period.upper,
    )


@router.post("/{code}", status_code=status.HTTP_201_CREATED)
async def record_fact(
    person_id: uuid.UUID,
    code: Code,
    body: PersonFactIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> PersonFactOut:
    """Record a fact of kind ``code`` about the person. 404 for an unknown person; 422 with each
    reason it is refused (``invalid``, ``not_a_cms_code``, ``dates_out_of_order``,
    ``ends_with_its_end``, ``why_it_ended``, ``who_asked``), never the value."""

    def run() -> PersonFactOut:
        try:
            row = PersonFacts(session).record(
                person_id,
                code,
                body.attributes,
                body.valid_from,
                body.valid_to,
                EvidenceSource(body.source),
                _today().date(),
            )
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        except PersonFactRefusedError as error:
            raise _refused(error) from None
        session.commit()
        return _out(row, row.attributes)

    return await run_in_threadpool(run)


@router.get("/{code}")
async def list_facts(
    person_id: uuid.UUID,
    code: Code,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> PersonFactsOut:
    """Every fact of kind ``code`` about the person, in force or ended, the earliest first."""

    def run() -> PersonFactsOut:
        try:
            found = PersonFacts(session).listed(person_id, code)
        except PersonNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="person not found") from None
        if found:
            fields = ("attributes", "valid_period")
            default_audit_log().record_disclosure(session, [f.row for f in found], fields=fields)
        return PersonFactsOut(facts=[_out(f.row, f.attributes) for f in found])

    return await run_in_threadpool(run)


@router.post("/{code}/{lineage_id}/end", status_code=status.HTTP_204_NO_CONTENT)
async def end_fact(
    person_id: uuid.UUID,
    code: Code,
    lineage_id: uuid.UUID,
    body: PersonFactEndIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """It no longer holds from ``ended_on``. 404 if no fact of this kind and lineage holds that
    day for the person; 422 for Money Follows the Person without why it ended."""

    def run() -> Response:
        try:
            PersonFacts(session).end(
                person_id, code, lineage_id, body.ended_on, body.attributes, _today().date()
            )
        except (PersonNotFoundError, PersonFactNotFoundError, FactNotFoundError):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        except PersonFactRefusedError as error:
            raise _refused(error) from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)
