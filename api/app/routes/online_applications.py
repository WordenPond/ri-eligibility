"""Applying online (#20, #42): docs/architecture/apply-online.md.

A signed-in applicant (``own_application:file``) files the one application for several programs
themself, signed, and may save one to finish later that nobody else sees. So does a representative,
for someone who named them.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.audit import RecordScope, acting_as, current_context
from app.core.auth import Permission, Principal, Role
from app.core.logging import get_logger
from app.db.session import get_db
from app.models.online_application import SignedAs
from app.notices.snap import RHODE_ISLAND
from app.routes.msp_applications import disclosed
from app.routes.one_application import DISCLOSED_FIELDS, created, refused
from app.routes.security import authorize
from app.schemas.online_application import (
    OnlineApplicationIn,
    OnlineFiledOut,
    OwnDraftIn,
    OwnDraftOut,
    OwnDraftSavedOut,
)
from app.schemas.snap_application import IsoDate
from app.schemas.snap_application_v2 import SnapIntakeAgesOut
from app.services.audit import default_audit_log
from app.services.online_applications import (
    AnotherDraftError,
    DraftClosedError,
    DraftNotFoundError,
    DraftStaleError,
    NotDesignatedError,
    OnlineApplications,
    TooManyFilingsError,
)
from app.services.snap_intake import intake_ages

log = get_logger(__name__)
router = APIRouter(prefix="/v1/me", tags=["identity"])
Db = Annotated[Session, Depends(get_db)]
# An applicant, or an authorized representative.
Filer = Annotated[Principal, Depends(authorize(Permission.OWN_APPLICATION_FILE))]
DRAFT_FIELDS = ("content", "version", "saved_at")


def received_on() -> date:
    """The day an application is received: today in Rhode Island, never UTC."""
    return datetime.now(RHODE_ISLAND).date()


def _problem(code: int, kind: str, loc: list[str], msg: str) -> HTTPException:
    return HTTPException(code, detail=[{"type": kind, "loc": loc, "msg": msg}])


SIGNS_AS = {
    SignedAs.APPLICANT: Role.APPLICANT,
    SignedAs.REPRESENTATIVE: Role.AUTHORIZED_REPRESENTATIVE,
}


@contextmanager
def _filing() -> Iterator[None]:
    """While it is filed, whoever files sees what they are filing. An applicant always does. A
    representative doesn't afterwards: what they may see ends with the designation (42 CFR
    435.923(c)), so a worker's code links them for as long as it holds (account-links.md)."""
    context = current_context()
    with acting_as(replace(context, scope=context.scope | {RecordScope.FILED})):
        yield


@router.post("/applications", status_code=status.HTTP_201_CREATED)
async def apply_online(
    body: OnlineApplicationIn, response: Response, who: Filer, session: Db
) -> OnlineFiledOut:
    """File the application, signed, as of the day it is received. A retry with the same
    ``submission_key`` returns what it filed, with 200. A representative signs as one, and is
    named on it to sign for each program asked for: else 422 ``wrong_signer`` or
    ``not_designated_medicaid``, ``not_designated_snap``. 429 ``too_many_filings`` past the day's
    limit; otherwise as ``POST /v1/applications``."""
    if SIGNS_AS[body.signature.signed_as] not in who.roles:
        raise _problem(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "wrong_signer",
            ["body", "signature", "attestation"],
            "This sign-in signs with the other wording: as an applicant, or as a representative",
        )

    def run() -> OnlineFiledOut:
        with _filing():
            return file()

    def file() -> OnlineFiledOut:
        try:
            with refused():
                found = OnlineApplications(session).file(body, received_on())
        except NotDesignatedError as error:
            session.rollback()
            detail = [
                {
                    "type": f"not_designated_{program}",
                    "loc": ["body", "representatives"],
                    "msg": "Nobody by the name signed is named to sign for this program",
                }
                for program in error.programs
            ]
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail) from None
        except TooManyFilingsError:
            session.rollback()
            log.warning("online_filing_limited")
            raise _problem(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "too_many_filings",
                ["body"],
                "Too many applications filed today from this sign-in",
            ) from None
        if found.filed.replayed:
            response.status_code = status.HTTP_200_OK
        disclosed(session, found.filed.rows, DISCLOSED_FIELDS)
        session.commit()
        return OnlineFiledOut(**created(found.body, found.filed).model_dump(), linked=found.linked)

    return await run_in_threadpool(run)


@router.get("/intake-ages")
async def read_intake_ages(on: IsoDate, _: Filer, session: Db) -> SnapIntakeAgesOut:
    """The ages at which answers can matter, as for a worker's form: policy figures, nobody's
    data."""
    return await run_in_threadpool(lambda: SnapIntakeAgesOut(ages=intake_ages(session, on)))


@router.get("/application-draft")
async def open_own_draft(_: Filer, session: Db) -> OwnDraftOut:
    """The application this sign-in saved to finish later. 404 if there is none."""

    def run() -> OwnDraftOut:
        found = OnlineApplications(session).draft()
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="draft not found")
        row, content = found
        default_audit_log().record_disclosure(session, [row], fields=DRAFT_FIELDS)
        return OwnDraftOut(
            submission_key=row.submission_key,
            version=row.version,
            saved_at=row.saved_at,
            content=content,
        )

    return await run_in_threadpool(run)


def _draft_refused(error: Exception) -> HTTPException:
    if isinstance(error, DraftClosedError):
        return HTTPException(status.HTTP_410_GONE, detail=f"draft {error.closed_as.value}")
    if isinstance(error, DraftStaleError):
        return _problem(
            status.HTTP_409_CONFLICT, "stale", ["body", "version"], "Saved since it was opened"
        )
    if isinstance(error, AnotherDraftError):
        return _problem(
            status.HTTP_409_CONFLICT,
            "another_draft",
            ["path", "submission_key"],
            "Another application is saved to finish later",
        )
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="draft not found")


@router.put("/application-draft/{submission_key}")
async def save_own_draft(
    submission_key: uuid.UUID, body: OwnDraftIn, response: Response, _: Filer, session: Db
) -> OwnDraftSavedOut:
    """Save it over the version it was opened at (0: never saved; 201 then). One at a time: 409
    ``another_draft`` while another is saved; 409 ``stale`` if saved since, unless this is the
    same save resent; 404 if unknown; 410 once filed or discarded."""

    def run() -> OwnDraftSavedOut:
        try:
            row, changed = OnlineApplications(session).save(
                submission_key, body.version, body.content
            )
        except (DraftNotFoundError, DraftClosedError, DraftStaleError, AnotherDraftError) as e:
            raise _draft_refused(e) from None
        if changed and row.version == 1:
            response.status_code = status.HTTP_201_CREATED
        session.commit()
        return OwnDraftSavedOut(
            submission_key=row.submission_key, version=row.version, saved_at=row.saved_at
        )

    return await run_in_threadpool(run)


@router.post("/application-draft/{submission_key}/discard", status_code=status.HTTP_204_NO_CONTENT)
async def discard_own_draft(submission_key: uuid.UUID, _: Filer, session: Db) -> None:
    """Throw it away, erasing what was typed. 404 if unknown; 410 once filed or discarded."""

    def run() -> None:
        try:
            OnlineApplications(session).discard(submission_key)
        except (DraftNotFoundError, DraftClosedError) as error:
            raise _draft_refused(error) from None
        session.commit()

    await run_in_threadpool(run)
