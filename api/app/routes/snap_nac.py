"""Query the National Accuracy Clearinghouse about a SNAP application, and resolve its matches
(#37): docs/architecture/nac.md. For the staff who decide applications, never assisters."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission
from app.db.session import get_db
from app.models.facts import PersonFact
from app.routes.security import authorize
from app.schemas.snap_nac import NacMatchOut, NacOut, NacPersonOut, NacResolutionIn
from app.services.audit import default_audit_log
from app.services.facts import current_attributes
from app.services.nac import NacClient, NacRefusedError, get_nac_client
from app.services.nac_queries import SENT, NacQueries, NacQueryError, Queried
from app.services.snap_answers import AnswerError, NotFoundError, alone
from app.services.snap_applications import ApplicationNotFoundError
from app.services.snap_clock import SnapClock

router = APIRouter(
    prefix="/v1/snap/applications/{application_id}/nac",
    tags=["snap"],
    dependencies=[Depends(authorize(Permission.EVIDENCE_RECORD))],
)
Db = Annotated[Session, Depends(get_db)]
Nac = Annotated[NacClient, Depends(get_nac_client)]
SHOWN = ("fact_type_code", "attributes")


def _matches(row: PersonFact | None) -> list[NacMatchOut]:
    if row is None:
        return []
    return [
        NacMatchOut.model_validate({k: v for k, v in m.items() if k != "state"})
        for m in current_attributes(row)["matches"]
    ]


def _out(session: Session, done: Queried) -> NacOut:
    log = default_audit_log()
    if done.sent:
        log.record_disclosure(session, done.sent, fields=SENT)  # what left for the NAC
    if done.rows:
        log.record_disclosure(session, done.rows, fields=SHOWN)
    return NacOut(
        people=[
            NacPersonOut(
                person_id=p.person_id,
                event=p.event,
                queried_on=current_attributes(p.query)["queried_on"] if p.query else None,
                waiting_for=p.waiting_for,
                matches=_matches(p.query),
            )
            for p in done.people
        ]
    )


def _refused(exc: Exception) -> HTTPException:
    if isinstance(exc, NacRefusedError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="nac_unavailable")
    if isinstance(exc, NacQueryError) and exc.code != "not_found":
        problem = {"type": exc.code, "loc": ["body", "resolved_on"], "msg": str(exc)}
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[problem])
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="not found")


async def _locked(
    session: Session, application_id: uuid.UUID, work: Callable[[], NacOut]
) -> NacOut:
    def run() -> NacOut:
        try:
            out = alone(session, application_id, lambda _: work())
        except (
            NacQueryError,
            NacRefusedError,
            AnswerError,
            NotFoundError,
            ApplicationNotFoundError,
        ) as exc:
            session.rollback()
            raise _refused(exc) from None
        session.commit()
        return out

    return await run_in_threadpool(run)


@router.get("")
async def read_nac(application_id: uuid.UUID, session: Db, nac: Nac) -> NacOut:
    """Where the NAC queries about everyone on the application stand, and their matches."""

    def run() -> NacOut:
        try:
            done = NacQueries(session, nac).status(application_id, SnapClock(session).today())
        except NacQueryError as exc:
            raise _refused(exc) from None
        return _out(session, done)

    return await run_in_threadpool(run)


@router.post("/query")
async def query_nac(application_id: uuid.UUID, session: Db, nac: Nac) -> NacOut:
    """Query the NAC about everyone who can be and hasn't been (272.18(c)(2))."""

    def work() -> NacOut:
        queries = NacQueries(session, nac)
        return _out(session, queries.query(application_id, SnapClock(session).today()))

    return await _locked(session, application_id, work)


@router.post("/people/{person_id}/matches/{match_id}/resolution")
async def resolve_match(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    match_id: str,
    body: NacResolutionIn,
    session: Db,
    nac: Nac,
) -> NacOut:
    """How a match was resolved, shared with the other State at once (272.18(c)(3)(iv))."""

    def work() -> NacOut:
        queries = NacQueries(session, nac)
        today = SnapClock(session).today()
        queries.resolve(
            application_id, person_id, match_id, body.resolution, body.resolved_on, today
        )
        return _out(session, queries.status(application_id, today))

    return await _locked(session, application_id, work)
