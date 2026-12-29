"""One application for several programs (#42): docs/architecture/one-application.md. Each
application it opens is then read and decided at its own program's endpoints."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import disclosed
from app.routes.security import authorize
from app.routes.snap_applications import resource_use_refused, submission_changed
from app.routes.snap_applications_v2 import address_refused
from app.schemas.one_application import (
    MASKED_SSN,
    FiledNowOut,
    FilingCreated,
    FilingOut,
    OneApplicationIn,
    WaitingOut,
)
from app.services.application_drafts import ApplicationDrafts
from app.services.one_application import Filed, OneApplicationService
from app.services.snap_applications import (
    AddressNotUsableError,
    ApplicationNotFoundError,
    ResourceUseError,
    SubmissionConflictError,
)

router = APIRouter(prefix="/v1/applications", tags=["applications"])
Db = Annotated[Session, Depends(get_db)]

DISCLOSED_FIELDS = {
    "application_filing": ("application_date", "created_at"),
    "application": ("program", "applicant_person_id"),
    "application_person": ("application_id", "person_id", "ref"),
    "application_signature": ("signed_as", "signed_name", "attestation", "language", "signed_at"),
}


def _unmasked(session: Session, body: OneApplicationIn) -> OneApplicationIn:
    """``body`` with each Social Security number that came back masked replaced by the number in
    the saved draft it is filed from: someone who may not see the number can still file what a
    colleague typed (docs/architecture/application-drafts.md). 422 ``ssn_invalid`` if a mask is
    not that of the number the draft has for that person, or there is no such draft."""
    hidden = [
        i
        for i, p in enumerate(body.people)
        if p.ssn is not None and MASKED_SSN.fullmatch(p.ssn.get_secret_value())
    ]
    if not hidden:
        return body
    drafts = ApplicationDrafts(session)
    raw = body.model_dump()
    for i in hidden:
        person = body.people[i]
        shown = person.ssn.get_secret_value() if person.ssn is not None else ""
        number = (
            drafts.number_on_draft(body.submission_key, ["about", person.ref, "ssn"], shown)
            if body.submission_key is not None
            else None
        )
        if number is None:
            problem = {
                "type": "ssn_invalid",
                "loc": ["body", "people", i, "ssn"],
                "msg": "Type the whole number: it isn't in the saved application any more",
            }
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[problem])
        raw["people"][i]["ssn"] = number
    return OneApplicationIn.model_validate(raw)


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: OneApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> FilingCreated:
    """Record the household once and open an application for each program asked for, in one
    transaction. A retry with the same ``submission_key`` returns what it opened, with 200."""

    def run() -> FilingCreated:
        filing = _unmasked(session, body)
        with refused():
            filed = OneApplicationService(session).submit(filing)
        if filed.replayed:
            response.status_code = status.HTTP_200_OK
        # Recorded before the commit: if it can't be, nothing is saved.
        disclosed(session, filed.rows, DISCLOSED_FIELDS)
        session.commit()
        return created(filing, filed)

    return await run_in_threadpool(run)


@contextmanager
def refused() -> Iterator[None]:
    """What filing can refuse, as the API says it."""
    try:
        yield
    except SubmissionConflictError:
        raise submission_changed() from None
    except ResourceUseError as error:
        raise resource_use_refused(error) from None
    except AddressNotUsableError:
        raise address_refused("snap", "household", "home", "address") from None


def created(body: OneApplicationIn, filed: Filed) -> FilingCreated:
    """What was filed, and what each application waits on."""
    ids = {p.ref: p.person_id for p in filed.out.people}
    waiting = {(part.kind, ids[part.applicant]): part.waiting for part in body.parts}
    return FilingCreated(
        filing_id=filed.out.filing_id,
        people=filed.out.people,
        applications=[
            FiledNowOut(
                **a.model_dump(),
                waiting=[
                    WaitingOut(type=code, loc=["body", *loc], msg=message)
                    for code, loc, message in waiting[a.kind, a.applicant]
                ],
            )
            for a in filed.out.applications
        ],
    )


@router.get("/{filing_id}")
async def read_application(
    filing_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> FilingOut:
    """When it was filed, and the applications it opened. 404 if unknown."""

    def run() -> FilingOut:
        try:
            filed = OneApplicationService(session).read(filing_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        disclosed(session, filed.rows, DISCLOSED_FIELDS)
        return filed.out

    return await run_in_threadpool(run)
