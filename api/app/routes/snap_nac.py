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
from app.notices import Language
from app.routes.security import authorize
from app.schemas.snap_nac import (
    NacMatchOut,
    NacNoticeOut,
    NacOut,
    NacPersonOut,
    NacResolutionIn,
)
from app.services.audit import default_audit_log
from app.services.facts import current_attributes
from app.services.nac import NacClient, NacRefusedError, get_nac_client
from app.services.nac_queries import (
    SENT,
    NacNotices,
    NacQueries,
    NacQueryError,
    Queried,
    TooManyQueriesError,
)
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
NAME_FIELDS = ("given_name", "middle_name", "family_name", "suffix")
# What can't be done with this match as it stands.
CONFLICTS = {"no_notice_needed", "already_given", "figures_not_reviewed", "name_missing"}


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
    if isinstance(exc, TooManyQueriesError):
        problem = {"type": "too_many_queries", "loc": ["path"], "msg": str(exc)}
        wait = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=[problem], headers=wait)
    if isinstance(exc, NacRefusedError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="nac_unavailable")
    if isinstance(exc, NacQueryError) and exc.code in CONFLICTS:
        problem = {"type": exc.code, "loc": ["path", "match_id"], "msg": str(exc)}
        return HTTPException(status.HTTP_409_CONFLICT, detail=[problem])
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
            TooManyQueriesError,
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


@router.get("/people/{person_id}/matches/{match_id}/notice")
async def read_match_notice(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    match_id: str,
    language: Language,
    session: Db,
) -> NacNoticeOut:
    """The notice of match results, in English or Spanish (272.18(c)(3)(iii)(A)). Dated today
    until it is recorded as given, and the day it was given after. It never says where."""

    def run() -> NacNoticeOut:
        try:
            written = NacNotices(session).notice(
                application_id, person_id, match_id, language, SnapClock(session).today()
            )
        except NacQueryError as exc:
            raise _refused(exc) from None
        log = default_audit_log()
        log.record_disclosure(session, [written.row], fields=SHOWN)
        log.record_disclosure(session, written.names, fields=NAME_FIELDS)
        return written.out

    return await run_in_threadpool(run)


@router.post("/people/{person_id}/matches/{match_id}/notice/given")
async def record_match_notice_given(
    application_id: uuid.UUID, person_id: uuid.UUID, match_id: str, session: Db, nac: Nac
) -> NacOut:
    """The household was given the notice of match results today: its days to answer start
    (272.18(c)(3)(iii)(A)). Once only."""

    def work() -> NacOut:
        today = SnapClock(session).today()
        NacNotices(session).given(application_id, person_id, match_id, today)
        return _out(session, NacQueries(session, nac).status(application_id, today))

    return await _locked(session, application_id, work)
