"""File a SNAP application and read it back (#112): docs/architecture/snap-application.md. Decide
it (#113): docs/architecture/snap-determination.md.

For staff and assisters; only staff decide. Applicants get no access until records can be scoped
to their own household.
"""

import uuid
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.params import ParameterError, UnreviewedParameterError
from app.routes.determinations import disclose
from app.routes.security import authorize
from app.schemas.determination import DeterminationOut, DetermineIn
from app.schemas.snap_application import (
    PersonRefOut,
    SnapApplicationCreated,
    SnapApplicationIn,
    SnapApplicationListIn,
    SnapApplicationOut,
    SnapApplicationPage,
    SnapDeterminationSummary,
)
from app.schemas.snap_application_v2 import SnapApplicationV2In
from app.schemas.snap_clock import AskedOut, OpenFactOut, SnapClockOut
from app.services.audit import default_audit_log
from app.services.snap_applications import (
    ApplicationNotFoundError,
    ResourceUseError,
    SnapApplicationService,
    SubmissionConflictError,
)
from app.services.snap_clock import SnapClock
from app.services.snap_determinations import CannotDecideError, SnapDeterminationService

router = APIRouter(prefix="/v1/snap/applications", tags=["snap"])

# What GET shows from each table (column names only), for the audit log.
DISCLOSED_FIELDS = {
    "application": ("application_date", "applicant_person_id", "status", "created_at"),
    "application_person": ("person_id", "ref"),
    "person_name": ("given_name", "family_name"),
    "person_demographic": ("date_of_birth",),
    "immigration_status": ("status",),
    "disability": ("disability_type",),
    "relationship": ("from_person_id", "to_person_id", "rel_type"),
    "parental_control": ("controlling_person_id", "child_person_id"),
    "living_group_member": ("person_id",),
    "meal_group_member": ("person_id",),
    "income": ("income_type", "amount", "frequency"),
    "expense": ("expense_type", "amount", "frequency"),
    "resource_ownership": ("person_id",),
    "resource_valuation": ("resource_type", "fair_market_value"),
}
# What a list row shows: the applicant's name is the only personal data in it.
LIST_DISCLOSED_FIELDS = {
    "application": ("application_date", "applicant_person_id", "status", "created_at"),
    "person_name": ("given_name", "family_name"),
}


def submission_changed() -> HTTPException:
    """409: the key was already used for different answers, and nothing was recorded (#127)."""
    problem = {
        "type": "submission_changed",
        "loc": ["body", "submission_key"],
        "msg": "This submission was already recorded with different answers",
    }
    return HTTPException(status.HTTP_409_CONFLICT, detail=[problem])


def resource_use_refused(error: ResourceUseError) -> HTTPException:
    """422: a use this kind of resource can't have (#183)."""
    mismatch: dict[str, object] = {
        "type": "answers_conflict",
        "loc": ["body", "resources", error.index, error.name],
        "msg": "Only a vehicle is licensed"
        if error.name == "licensed"
        else "That is not a use this kind of resource can have",
    }
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[mismatch])


def file_application(
    body: SnapApplicationIn | SnapApplicationV2In, response: Response, session: Session
) -> SnapApplicationCreated:
    """Record an application of any version of the contract."""
    try:
        application, listed, replayed = SnapApplicationService(session).submit(body)
    except SubmissionConflictError:
        raise submission_changed() from None
    except ResourceUseError as error:
        raise resource_use_refused(error) from None
    if replayed:
        response.status_code = status.HTTP_200_OK
    # The ids are about to leave the server. Recorded before the commit: if it cannot be
    # recorded, nothing is saved.
    default_audit_log().record_disclosure(
        session, listed, fields=["application_id", "person_id", "ref"]
    )
    session.commit()
    return SnapApplicationCreated(
        application_id=application.id,
        people=[PersonRefOut(ref=p.ref, person_id=p.person_id) for p in listed],
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: SnapApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Annotated[Session, Depends(get_db)],
) -> SnapApplicationCreated:
    """Record the application. A retry with the same ``submission_key`` and the same content
    returns the one already recorded (200, not 201); the same key with other content is a 409 and
    records nothing (#127)."""

    return await run_in_threadpool(file_application, body, response, session)


@router.get("")
async def list_applications(
    how: Annotated[SnapApplicationListIn, Query()],
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> SnapApplicationPage:
    """A page of applications, newest first, for a worker who lost the number. Filters by date
    filed and by whether a decision has been recorded. Each row shows only the applicant's name,
    the dates and whether it is decided."""

    def run() -> SnapApplicationPage:
        found = SnapApplicationService(session).list_applications(how)
        for table, rows in groupby(found.rows, key=lambda row: row.__tablename__):
            default_audit_log().record_disclosure(
                session, list(rows), fields=LIST_DISCLOSED_FIELDS[table]
            )
        return found.out

    return await run_in_threadpool(run)


@router.get("/{application_id}", response_model_exclude_none=True)
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> SnapApplicationOut:
    def run() -> SnapApplicationOut:
        try:
            recorded = SnapApplicationService(session).as_recorded(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        for table, rows in groupby(recorded.rows, key=lambda row: row.__tablename__):
            default_audit_log().record_disclosure(
                session, list(rows), fields=DISCLOSED_FIELDS[table]
            )
        return recorded.out

    return await run_in_threadpool(run)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Annotated[Session, Depends(get_db)],
    body: DetermineIn | None = None,
) -> DeterminationOut:
    """Decide the application from the evidence on record. 409 when nothing can be decided yet,
    and then nothing is recorded. The reason has the form of a validation error."""
    how = body or DetermineIn()

    def run() -> DeterminationOut:
        try:
            row = SnapDeterminationService(session).determine(
                application_id,
                leave_out_unverified=how.leave_out_unverified,
                month=how.month,
            )
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except CannotDecideError as exc:
            problem = {"type": exc.code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        shown = disclose(session, row)  # before the commit: unrecorded, nothing is saved
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.post("/{application_id}/deny-for-missing-proof", status_code=status.HTTP_201_CREATED)
async def deny_for_missing_proof(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Annotated[Session, Depends(get_db)],
) -> DeterminationOut:
    """A worker confirms that the household caused the delay (#159). The application is decided
    without what is not verified, and denied if it still waits for what the household was asked
    for in writing and did not give; approved instead if the household gets something without
    it. 409 ``already_decided``, ``waits_on_agency`` or ``too_early`` (see the clock), or as for
    ``determine``; then nothing is recorded."""

    def run() -> DeterminationOut:
        try:
            row = SnapDeterminationService(session).deny_for_missing_proof(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except CannotDecideError as exc:
            problem = {"type": exc.code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        except ParameterError as exc:
            code = (
                "parameters_not_reviewed"
                if isinstance(exc, UnreviewedParameterError)
                else "parameters_missing"
            )
            problem = {"type": code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        shown = disclose(session, row)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{application_id}/determinations")
async def list_determinations(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[SnapDeterminationSummary]:
    """The decisions on this application, newest first, with date and outcome. 404 if unknown."""

    def run() -> list[SnapDeterminationSummary]:
        try:
            found = SnapApplicationService(session).list_determinations(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        if found.rows:
            default_audit_log().record_disclosure(
                session, found.rows, fields=["outcome", "created_at"]
            )
        return found.out

    return await run_in_threadpool(run)


@router.get("/{application_id}/clock")
async def application_clock(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> SnapClockOut:
    """How long the application has waited, the last day to decide it and the day from which it
    could be denied, what the household was asked for in writing, and whom it waits on: the
    household only if it was asked, offered help and given its days to answer, and these are
    over. Otherwise the agency (#159). 404 if unknown; 409 if the days are not on record, or
    nobody has reviewed them outside DEMO MODE."""

    def run() -> SnapClockOut:
        try:
            application, _ = SnapApplicationService(session).get(application_id)
            clock = SnapClock(session).clock(application)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except ParameterError as exc:
            code = (
                "parameters_not_reviewed"
                if isinstance(exc, UnreviewedParameterError)
                else "parameters_missing"
            )
            problem = {"type": code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        default_audit_log().record_disclosure(session, [application], fields=["application_date"])
        determinations = [r for r in clock.rows if r.__tablename__ == "determination"]
        if determinations:
            default_audit_log().record_disclosure(
                session, determinations, fields=["outcome", "created_at", "trace"]
            )
        given = [r for r in clock.rows if r.__tablename__ != "determination"]
        if given:
            default_audit_log().record_disclosure(session, given, fields=["kind", "given_on"])
        return SnapClockOut(
            application_id=clock.application_id,
            filed_on=clock.filed_on,
            today=clock.today,
            days_since_filing=clock.days_since_filing,
            decide_by=clock.decide_by,
            deny_after=clock.deny_after,
            decided=clock.decided,
            latest_determination_id=clock.latest.id if clock.latest else None,
            latest_outcome=clock.latest.outcome if clock.latest else None,
            asked=[
                AskedOut(
                    determination_id=a.determination_id,
                    given_on=a.given_on,
                    due_on=a.due_on,
                    facts=[OpenFactOut(**f) for f in a.facts],
                )
                for a in clock.asked
            ],
            waiting_on=clock.waiting_on,
            still_missing=[OpenFactOut(**f) for f in clock.still_missing],
            may_deny_from=clock.may_deny_from,
        )

    return await run_in_threadpool(run)
