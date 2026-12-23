"""Applications saved to finish later (#42): docs/architecture/application-drafts.md. Anyone who may
enter applications may save, finish or discard anyone's."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.schemas.application_drafts import (
    DraftIn,
    DraftListOut,
    DraftNameIn,
    DraftOut,
    DraftSavedOut,
    DraftSummaryOut,
)
from app.services.application_drafts import (
    ApplicationDrafts,
    DraftClosedError,
    DraftMaskedError,
    DraftNotFoundError,
    DraftStaleError,
    Opened,
    masked,
)
from app.services.audit import default_audit_log

router = APIRouter(prefix="/v1/application-drafts", tags=["applications"])
Db = Annotated[Session, Depends(get_db)]
Writer = Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))]

LISTED_FIELDS = ("form", "application_date", "names", "saved_by", "saved_at")
OPENED_FIELDS = (*LISTED_FIELDS, "content")
# Opened by someone who may reveal identifiers: the Social Security numbers in it were shown whole.
REVEALED_FIELDS = (*OPENED_FIELDS, "content.ssn")


def _conflict(kind: str, msg: str) -> HTTPException:
    problem = {"type": kind, "loc": ["body", "version"], "msg": msg}
    return HTTPException(status.HTTP_409_CONFLICT, detail=[problem])


def _refused(error: Exception) -> HTTPException:
    if isinstance(error, DraftClosedError):
        # Said as filed or discarded: what was typed is gone either way.
        return HTTPException(status.HTTP_410_GONE, detail=f"draft {error.closed_as.value}")
    if isinstance(error, DraftStaleError):
        return _conflict("stale", "Saved by someone else since it was opened")
    return HTTPException(status.HTTP_404_NOT_FOUND, detail="draft not found")


def _masked(error: DraftMaskedError) -> HTTPException:
    problem = {
        "type": "masked",
        "loc": ["body", "content", *error.loc],
        "msg": "A hidden number can only be kept as it was; type the whole number to change it",
    }
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[problem])


def _summary(found: Opened, me: Principal) -> DraftSummaryOut:
    row = found.row
    return DraftSummaryOut(
        submission_key=row.submission_key,
        form=row.form,
        version=row.version,
        application_date=row.application_date,
        names=[DraftNameIn(**n) for n in found.names],
        created_at=row.created_at,
        saved_at=row.saved_at,
        saved_by_you=row.saved_by == me.subject,
    )


@router.get("")
async def list_drafts(me: Writer, session: Db) -> DraftListOut:
    """Every application saved to finish later and not filed or discarded yet."""

    def run() -> DraftListOut:
        found = ApplicationDrafts(session).listed()
        if found:
            rows = [f.row for f in found]
            default_audit_log().record_disclosure(session, rows, fields=LISTED_FIELDS)
        return DraftListOut(drafts=[_summary(f, me) for f in found])

    return await run_in_threadpool(run)


@router.get("/{submission_key}")
async def open_draft(submission_key: uuid.UUID, me: Writer, session: Db) -> DraftOut:
    """What was typed, to finish it. 404 if unknown; 410 once filed or discarded."""

    def run() -> DraftOut:
        try:
            found = ApplicationDrafts(session).open(submission_key)
        except (DraftNotFoundError, DraftClosedError) as error:
            raise _refused(error) from None
        whole = me.can(Permission.IDENTIFIER_REVEAL)
        fields = REVEALED_FIELDS if whole else OPENED_FIELDS
        default_audit_log().record_disclosure(session, [found.row], fields=fields)
        content = found.content or {}
        return DraftOut(
            **_summary(found, me).model_dump(), content=content if whole else masked(content)
        )

    return await run_in_threadpool(run)


@router.put("/{submission_key}")
async def save_draft(
    submission_key: uuid.UUID, body: DraftIn, response: Response, _: Writer, session: Db
) -> DraftSavedOut:
    """Save it, over the version it was opened at (0: never saved; 201 then). 409 ``stale`` if
    someone saved it since, unless this is the same save resent; 404 if unknown or typed into the
    other form; 410 once filed or discarded."""

    def run() -> DraftSavedOut:
        try:
            row, changed = ApplicationDrafts(session).save(
                submission_key,
                body.form,
                body.version,
                body.application_date,
                [n.model_dump() for n in body.names],
                body.content,
            )
        except DraftMaskedError as error:
            raise _masked(error) from None
        except (DraftNotFoundError, DraftClosedError, DraftStaleError) as error:
            raise _refused(error) from None
        if changed and row.version == 1:
            response.status_code = status.HTTP_201_CREATED
        session.commit()
        return DraftSavedOut(
            submission_key=row.submission_key, version=row.version, saved_at=row.saved_at
        )

    return await run_in_threadpool(run)


@router.post("/{submission_key}/discard", status_code=status.HTTP_204_NO_CONTENT)
async def discard_draft(submission_key: uuid.UUID, _: Writer, session: Db) -> None:
    """Throw it away, erasing what was typed. 404 if unknown; 410 once filed or discarded."""

    def run() -> None:
        try:
            ApplicationDrafts(session).discard(submission_key)
        except (DraftNotFoundError, DraftClosedError) as error:
            raise _refused(error) from None
        session.commit()

    await run_in_threadpool(run)
