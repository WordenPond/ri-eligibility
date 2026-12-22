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
from app.notices import Language
from app.params import ParameterError, UnreviewedParameterError
from app.routes.determinations import (
    DISCLOSED_DELIVERY_FIELDS,
    DISCLOSED_NAME_FIELDS,
    disclose,
)
from app.routes.determinations import DISCLOSED_FIELDS as NOTICE_DISCLOSED_FIELDS
from app.routes.security import authorize
from app.schemas.determination import DeterminationOut, DetermineIn
from app.schemas.notice import DeliveryOut, NoticeOut, RecordDeliveryIn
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
from app.schemas.snap_clock import AskedOut, MissedInterviewOut, OpenFactOut, SnapClockOut
from app.services.audit import default_audit_log
from app.services.notices import DeliveryError, NoNoticeError, NoticeService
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


@router.post("/{application_id}/deny-for-missed-interview", status_code=status.HTTP_201_CREATED)
async def deny_for_missed_interview(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Annotated[Session, Depends(get_db)],
) -> DeterminationOut:
    """A worker confirms that the household missed its interview and did not get in touch after
    (#45). The application is denied for it, on day 30 at the earliest (7 CFR 273.2(g)(3);
    218-RICR-20-00-1 section 1.3.7(B)). 409 ``already_decided``, ``no_missed_interview``,
    ``waits_on_agency`` or ``too_early`` (see the clock), or as for ``determine``; then nothing
    is recorded."""

    def run() -> DeterminationOut:
        try:
            row = SnapDeterminationService(session).deny_for_missed_interview(application_id)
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
        given = [r for r in clock.rows if r.__tablename__ == "notice_delivery"]
        if given:
            default_audit_log().record_disclosure(session, given, fields=["kind", "given_on"])
        interviews = [r for r in clock.rows if r.__tablename__ == "person_fact"]
        if interviews:
            default_audit_log().record_disclosure(session, interviews, fields=["attributes"])
        missed = clock.missed_interview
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
            missed_interview=MissedInterviewOut(**vars(missed)) if missed else None,
        )

    return await run_in_threadpool(run)


# -- the notice that the certification period ends (#45) -------------------------------------


def _no_notice(exc: NoNoticeError) -> HTTPException:
    problem = {"type": exc.code, "loc": ["path", "application_id"], "msg": str(exc)}
    return HTTPException(status.HTTP_409_CONFLICT, detail=[problem])


@router.get("/{application_id}/expiration-notice")
async def read_expiration_notice(
    application_id: uuid.UUID,
    language: Language,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> NoticeOut:
    """The notice that the household's certification period ends, dated today, in English or
    Spanish (7 CFR 273.14(b)(1); RICR 1.7(C)). 404 if the application is unknown; 409 when the
    household is not certified today, or was certified for one or two months (its approval told
    it), or the figures it needs are not on record or reviewed."""

    def run() -> NoticeOut:
        try:
            found = NoticeService(session).expiration(application_id, language)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        log = default_audit_log()
        log.record_disclosure(session, [found.row], fields=NOTICE_DISCLOSED_FIELDS)
        log.record_disclosure(session, found.notice.names, fields=DISCLOSED_NAME_FIELDS)
        return found.notice.out

    return await run_in_threadpool(run)


@router.post("/{application_id}/expiration-notice/given", status_code=status.HTTP_201_CREATED)
async def record_expiration_given(
    application_id: uuid.UUID,
    body: RecordDeliveryIn,
    _: Annotated[Principal, Depends(authorize(Permission.NOTICE_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> DeliveryOut:
    """Record that the household was given the notice that its certification period ends, in
    which language, when and how. Only from the first day of the next-to-last month of the period
    until its last month begins (273.14(b)(1)(i)): 422 otherwise, or for a day in the future. 404
    and 409 as for reading it."""

    def run() -> DeliveryOut:
        try:
            record = NoticeService(session).record_expiration_given(
                application_id, body.language, body.method, body.given_on
            )
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        except DeliveryError as exc:
            problem = {"type": "invalid_date", "loc": ["body", "given_on"], "msg": str(exc)}
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=[problem]) from None
        shown = DeliveryOut.of(record)
        default_audit_log().record_disclosure(session, [record], fields=DISCLOSED_DELIVERY_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{application_id}/expiration-notice/given")
async def list_expiration_given(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[DeliveryOut]:
    """Every record of the notice that a certification period ends being given for this
    application, earliest first. 404 if the application is unknown."""

    def run() -> list[DeliveryOut]:
        try:
            SnapApplicationService(session).get(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        records = NoticeService(session).expirations_given(application_id)
        if records:
            default_audit_log().record_disclosure(
                session, records, fields=DISCLOSED_DELIVERY_FIELDS
            )
        return [DeliveryOut.of(r) for r in records]

    return await run_in_threadpool(run)


# -- the notice of missed interview (#45) ------------------------------------------------------


@router.get("/{application_id}/missed-interview-notice")
async def read_missed_interview_notice(
    application_id: uuid.UUID,
    language: Language,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> NoticeOut:
    """The notice that the household missed its interview and that setting a new time is its to
    do, dated today, in English or Spanish (7 CFR 273.2(e)(3), 273.14(b)(3)(iii); RICR
    1.3.4(A)(1)). 404 if the application is unknown; 409 ``already_decided``,
    ``no_missed_interview``, or when the figures it needs are not on record or reviewed."""

    def run() -> NoticeOut:
        try:
            found = NoticeService(session).missed_interview(application_id, language)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        log = default_audit_log()
        log.record_disclosure(session, [found.row], fields=NOTICE_DISCLOSED_FIELDS)
        log.record_disclosure(session, found.notice.names, fields=DISCLOSED_NAME_FIELDS)
        return found.notice.out

    return await run_in_threadpool(run)


@router.post("/{application_id}/missed-interview-notice/given", status_code=status.HTTP_201_CREATED)
async def record_missed_interview_given(
    application_id: uuid.UUID,
    body: RecordDeliveryIn,
    _: Annotated[Principal, Depends(authorize(Permission.NOTICE_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> DeliveryOut:
    """Record that the household was given the notice of missed interview, in which language,
    when and how: on or after the interview it missed. 422 otherwise, or for a day in the future.
    404 and 409 as for reading it."""

    def run() -> DeliveryOut:
        try:
            record = NoticeService(session).record_missed_interview_given(
                application_id, body.language, body.method, body.given_on
            )
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        except DeliveryError as exc:
            problem = {"type": "invalid_date", "loc": ["body", "given_on"], "msg": str(exc)}
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=[problem]) from None
        shown = DeliveryOut.of(record)
        default_audit_log().record_disclosure(session, [record], fields=DISCLOSED_DELIVERY_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{application_id}/missed-interview-notice/given")
async def list_missed_interview_given(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[DeliveryOut]:
    """Every record of the notice of missed interview being given for this application, earliest
    first. 404 if the application is unknown."""

    def run() -> list[DeliveryOut]:
        try:
            SnapApplicationService(session).get(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        records = NoticeService(session).missed_interviews_given(application_id)
        if records:
            default_audit_log().record_disclosure(
                session, records, fields=DISCLOSED_DELIVERY_FIELDS
            )
        return [DeliveryOut.of(r) for r in records]

    return await run_in_threadpool(run)


# -- the migrant reminder letter (#45) ---------------------------------------------------------


@router.get("/{application_id}/migrant-reminder")
async def read_migrant_reminder(
    application_id: uuid.UUID,
    language: Language,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> NoticeOut:
    """The mid-certification reminder letter of a household certified as migrant or seasonal
    farmworkers, dated today, in English or Spanish (218-RICR-20-00-1 sections 1.7(C)(3),
    1.13.1(A)(1)(e)). 404 if the application is unknown; 409 when the household is not certified
    today, is not certified as migrant or seasonal farmworkers, or the figures it needs are not on
    record or reviewed."""

    def run() -> NoticeOut:
        try:
            found = NoticeService(session).migrant_reminder(application_id, language)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        log = default_audit_log()
        log.record_disclosure(session, [found.row], fields=NOTICE_DISCLOSED_FIELDS)
        log.record_disclosure(session, found.notice.names, fields=DISCLOSED_NAME_FIELDS)
        return found.notice.out

    return await run_in_threadpool(run)


@router.post("/{application_id}/migrant-reminder/given", status_code=status.HTTP_201_CREATED)
async def record_migrant_reminder_given(
    application_id: uuid.UUID,
    body: RecordDeliveryIn,
    _: Annotated[Principal, Depends(authorize(Permission.NOTICE_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> DeliveryOut:
    """Record that the household was given its reminder letter, in which language, when and how.
    Only in the month it is sent in (the 12th of the period): 422 otherwise, or for a day in the
    future. 404 and 409 as for reading it."""

    def run() -> DeliveryOut:
        try:
            record = NoticeService(session).record_migrant_reminder_given(
                application_id, body.language, body.method, body.given_on
            )
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        except DeliveryError as exc:
            problem = {"type": "invalid_date", "loc": ["body", "given_on"], "msg": str(exc)}
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=[problem]) from None
        shown = DeliveryOut.of(record)
        default_audit_log().record_disclosure(session, [record], fields=DISCLOSED_DELIVERY_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{application_id}/migrant-reminder/given")
async def list_migrant_reminder_given(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[DeliveryOut]:
    """Every record of the reminder letter being given for this application, earliest first.
    404 if the application is unknown."""

    def run() -> list[DeliveryOut]:
        try:
            SnapApplicationService(session).get(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        records = NoticeService(session).migrant_reminders_given(application_id)
        if records:
            default_audit_log().record_disclosure(
                session, records, fields=DISCLOSED_DELIVERY_FIELDS
            )
        return [DeliveryOut.of(r) for r in records]

    return await run_in_threadpool(run)
