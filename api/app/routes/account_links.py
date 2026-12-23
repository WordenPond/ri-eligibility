"""Sign-ins linked to people (#20): docs/architecture/account-links.md.

Staff (``account:link``) give a person, or their authorized representative, a one-time code and
end links. Signed in, the person types the code (``own_record:link``) and reads their records
(``own_record:read``); row-level security shows them nobody else's.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.models.account_link import AccountLink
from app.models.person import PersonName
from app.notices import Language
from app.notices.snap import RHODE_ISLAND
from app.routes.determinations import (
    DISCLOSED_COPY_FIELDS,
    DISCLOSED_DELIVERY_FIELDS,
    DISCLOSED_FIELDS,
    DISCLOSED_NAME_FIELDS,
)
from app.routes.msp_applications import disclosed
from app.routes.people import CASE_DISCLOSED_FIELDS
from app.routes.security import authorize
from app.schemas.account_links import (
    LinkClaimIn,
    LinkIssuedOut,
    LinkIssueIn,
    LinkOut,
    LinksOut,
    MyNoticeOut,
    MyNoticesOut,
    MyNoticeTextOut,
    MyPeopleOut,
    MyPersonOut,
)
from app.schemas.person_case import CaseOut
from app.services.account_links import (
    AccountLinks,
    CodeNotUsableError,
    LinkNotFoundError,
    NotARepresentativeError,
    TooManyTriesError,
)
from app.services.audit import default_audit_log
from app.services.my_notices import Given, MyNoticeNotFoundError, MyNotices
from app.services.notices import NoNoticeError
from app.services.person import PersonNotFoundError
from app.services.person_case import PersonCase
from app.services.person_case import PersonNotFoundError as CaseNotFoundError

staff = APIRouter(prefix="/v1/people/{person_id}/account-links", tags=["people"])
mine = APIRouter(prefix="/v1/me", tags=["identity"])
Db = Annotated[Session, Depends(get_db)]
# What a list of notices shows of each decision: which program and whether it is a demo.
LISTED_FIELDS = ("program", "demo")


def _today() -> datetime:
    return datetime.now(RHODE_ISLAND)


def _not_found(what: str = "person not found") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail=what)


def _out(row: AccountLink) -> LinkOut:
    return LinkOut(
        link_id=row.id,
        person_id=row.person_id,
        kind=row.kind,
        representative=row.representative_lineage_id,
        issued_at=row.created_at,
        expires_at=row.expires_at,
        linked=row.subject is not None,
        linked_at=row.linked_at,
        ended_at=row.ended_at,
    )


@staff.post("", status_code=status.HTTP_201_CREATED)
async def issue_link(
    person_id: uuid.UUID,
    body: LinkIssueIn,
    _: Annotated[Principal, Depends(authorize(Permission.ACCOUNT_LINK))],
    session: Db,
) -> LinkIssuedOut:
    """A one-time code for the person, or their representative, once a worker has checked who
    they are. 404 for an unknown person; 422 ``not_a_representative`` when no designation of
    theirs is in force under ``representative``."""

    def run() -> LinkIssuedOut:
        links = AccountLinks(session)
        try:
            row, code = links.issue(person_id, body.kind, _today().date(), body.representative)
        except PersonNotFoundError:
            raise _not_found() from None
        except NotARepresentativeError:
            detail = [
                {
                    "type": "not_a_representative",
                    "loc": ["body", "representative"],
                    "msg": "No designation of this person in force has that id",
                }
            ]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from None
        session.commit()
        return LinkIssuedOut(**_out(row).model_dump(), code=code)

    return await run_in_threadpool(run)


@staff.get("")
async def list_links(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.ACCOUNT_LINK))],
    session: Db,
) -> LinksOut:
    """Every link of theirs, used or not, in force or ended, the newest first."""

    def run() -> LinksOut:
        try:
            found = AccountLinks(session).listed(person_id)
        except PersonNotFoundError:
            raise _not_found() from None
        return LinksOut(links=[_out(row) for row in found])

    return await run_in_threadpool(run)


@staff.post("/{link_id}/end")
async def end_link(
    person_id: uuid.UUID,
    link_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.ACCOUNT_LINK))],
    session: Db,
) -> LinkOut:
    """From now on it shows nothing, and its code can't be used. 404 when no link of theirs is
    in force with that id."""

    def run() -> LinkOut:
        try:
            row = AccountLinks(session).end(person_id, link_id)
        except (PersonNotFoundError, LinkNotFoundError):
            raise _not_found("link not found") from None
        session.commit()
        return _out(row)

    return await run_in_threadpool(run)


@mine.post("/account-links", status_code=status.HTTP_201_CREATED)
async def claim_link(
    body: LinkClaimIn,
    _: Annotated[Principal, Depends(authorize(Permission.OWN_RECORD_LINK))],
    session: Db,
) -> MyPersonOut:
    """Link this sign-in with the code a worker gave. 404 ``code_not_usable`` for a code that is
    wrong, used, ended or expired, all alike; 429 after too many wrong codes in a day."""

    def run() -> MyPersonOut:
        links = AccountLinks(session)
        try:
            row = links.claim(body.code)
        except TooManyTriesError:
            session.rollback()
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, detail="too_many_tries"
            ) from None
        except CodeNotUsableError:
            session.rollback()
            raise _not_found("code_not_usable") from None
        session.commit()
        return _person(session, row)

    return await run_in_threadpool(run)


def _person(session: Session, row: AccountLink) -> MyPersonOut:
    name = _name(session, row.person_id)
    return MyPersonOut(
        person_id=row.person_id,
        kind=row.kind,
        given_name=name.given_name if name else None,
        family_name=name.family_name if name else None,
    )


def _name(session: Session, person_id: uuid.UUID) -> PersonName | None:
    found = AccountLinks(session).people.names.as_of(_today().date(), person_id=person_id)
    if found:
        default_audit_log().record_disclosure(
            session, found[:1], fields=("given_name", "family_name")
        )
    return found[0] if found else None


@mine.get("/people")
async def my_people(
    _: Annotated[Principal, Depends(authorize(Permission.OWN_RECORD_READ))],
    session: Db,
) -> MyPeopleOut:
    """Whom this sign-in is linked to: themself, or someone they represent."""

    def run() -> MyPeopleOut:
        return MyPeopleOut(people=[_person(session, row) for row in AccountLinks(session).mine()])

    return await run_in_threadpool(run)


@mine.get("/people/{person_id}")
async def my_case(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.OWN_RECORD_READ))],
    session: Db,
) -> CaseOut:
    """The case view of someone this sign-in may see: themself, someone on an application they
    made, or someone they represent. 404 for anyone else, as for nobody."""

    def run() -> CaseOut:
        try:
            found = PersonCase(session, person_id).read()
        except CaseNotFoundError:
            raise _not_found() from None
        disclosed(session, found.rows, CASE_DISCLOSED_FIELDS)
        return found.out

    return await run_in_threadpool(run)


def _given(found: Given) -> MyNoticeOut:
    d = found.delivery
    return MyNoticeOut(
        notice_id=d.id,
        determination_id=d.determination_id,
        program=found.decision.program,
        kind=d.kind,  # recorded from a NoticeOut's kind, so one of them
        language=Language(d.language),
        method=d.method,
        given_on=d.given_on,
        effective_on=d.effective_on,
        copy_for_representative=d.representative_lineage_id is not None,
        demo=found.decision.demo,
    )


@mine.get("/people/{person_id}/notices")
async def my_notices(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.OWN_RECORD_READ))],
    session: Db,
) -> MyNoticesOut:
    """The notices of decisions given about someone this sign-in may see, the latest first: only
    those recorded as given. 404 for anyone else, as for nobody."""

    def run() -> MyNoticesOut:
        try:
            given = MyNotices(session, person_id).given()
        except CaseNotFoundError:
            raise _not_found() from None
        if given:
            log = default_audit_log()
            log.record_disclosure(
                session, [g.delivery for g in given], fields=DISCLOSED_DELIVERY_FIELDS
            )
            log.record_disclosure(session, [g.decision for g in given], fields=LISTED_FIELDS)
        return MyNoticesOut(notices=[_given(g) for g in given])

    return await run_in_threadpool(run)


@mine.get("/people/{person_id}/notices/{notice_id}")
async def my_notice(
    person_id: uuid.UUID,
    notice_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.OWN_RECORD_READ))],
    session: Db,
) -> MyNoticeTextOut:
    """A notice given about someone this sign-in may see, in the words and language it was given
    in. 404 for a notice not given about them; 409 when it can't be written again as it was
    given (``wording_changed``, or ``name_missing`` when it names someone this sign-in may not
    see): the person asks their worker for a copy."""

    def run() -> MyNoticeTextOut:
        try:
            written = MyNotices(session, person_id).written(notice_id)
        except (CaseNotFoundError, MyNoticeNotFoundError):
            raise _not_found("notice not found") from None
        except NoNoticeError as exc:
            problem = {"type": exc.code, "loc": ["path", "notice_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        given, notice = written.given, written.notice
        log = default_audit_log()
        log.record_disclosure(session, [given.delivery], fields=DISCLOSED_DELIVERY_FIELDS)
        log.record_disclosure(session, [given.decision], fields=DISCLOSED_FIELDS)
        log.record_disclosure(session, notice.names, fields=DISCLOSED_NAME_FIELDS)
        if notice.designations:
            log.record_disclosure(session, notice.designations, fields=DISCLOSED_COPY_FIELDS)
        return MyNoticeTextOut(given=_given(given), notice=notice.out)

    return await run_in_threadpool(run)
