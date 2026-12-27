"""Why a deadline was missed, when the law excuses it (#367): docs/architecture/delays.md.

A worker who records evidence says why a Medicaid application was late; whoever records and
schedules hearings says why one was. The hearing officer only reads it."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.security import authorize
from app.schemas.delay import DelayEndIn, DelayIn, DelaysOut
from app.services.audit import default_audit_log
from app.services.delays import DelayRefusedError, Delays, Subject
from app.services.hearings import HearingService

applications = APIRouter(
    prefix="/v1/medicaid/applications/{application_id}/delays", tags=["delays"]
)
hearings = APIRouter(prefix="/v1/hearings/{hearing_id}/delays", tags=["delays"])
Db = Annotated[Session, Depends(get_db)]
Reader = Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))]
Worker = Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))]
Scheduler = Annotated[Principal, Depends(authorize(Permission.HEARING_RECORD))]
FIELDS = ("reason", "everyone", "began_on", "ended_on")
# Refused for what is on record already, not for what was asked.
CONFLICTS = frozenset({"already_postponed", "already_ended"})


async def _answer(
    session: Session,
    find: Callable[[Delays], Subject],
    act: Callable[[Delays, Subject], object] | None = None,
) -> DelaysOut:
    """Do what was asked, if anything, and show the delays on record after it."""

    def run() -> DelaysOut:
        delays = Delays(session)
        try:
            subject = find(delays)
            if act is not None:
                act(delays, subject)
        except LookupError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        except DelayRefusedError as refused:
            code = (
                status.HTTP_409_CONFLICT
                if refused.code in CONFLICTS
                else status.HTTP_422_UNPROCESSABLE_CONTENT
            )
            problem = {"type": refused.code, "loc": ["body"], "msg": str(refused)}
            raise HTTPException(code, detail=[problem]) from None
        rows = delays.on_record(subject)
        shown = DelaysOut.of(subject.deadline, rows)
        if rows:
            default_audit_log().record_disclosure(session, rows, fields=FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


def _application(application_id: uuid.UUID) -> Callable[[Delays], Subject]:
    return lambda delays: delays.of_application(application_id)


def _hearing(hearing_id: uuid.UUID) -> Callable[[Delays], Subject]:
    return lambda delays: delays.of_hearing(HearingService(delays.session).get(hearing_id))


def _record(body: DelayIn) -> Callable[[Delays, Subject], object]:
    return lambda delays, subject: delays.record(
        subject, body.reason, body.began_on, body.ended_on, body.person_id
    )


@applications.get("")
async def read_application_delays(application_id: uuid.UUID, _: Reader, session: Db) -> DelaysOut:
    """The excused delays recorded on a Medicaid application, and the reasons the law allows (42
    CFR 435.912(e)). 404 for a SNAP application: whose delay that was is worked out, at
    ``/v1/snap/applications/{id}/clock``."""
    return await _answer(session, _application(application_id))


@applications.post("", status_code=status.HTTP_201_CREATED)
async def record_application_delay(
    application_id: uuid.UUID, body: DelayIn, _: Worker, session: Db
) -> DelaysOut:
    """Record why the application can't be, or wasn't, decided in time. 422
    ``reason_not_allowed``, ``not_about_person``, ``before_start``, ``ends_before_it_begins`` or
    ``future_date``."""
    return await _answer(session, _application(application_id), _record(body))


@applications.post("/{delay_id}/end")
async def end_application_delay(
    application_id: uuid.UUID, delay_id: uuid.UUID, body: DelayEndIn, _: Worker, session: Db
) -> DelaysOut:
    """Record the day a delay that went on ended. 409 ``already_ended``."""
    return await _answer(
        session, _application(application_id), lambda d, s: d.end(s, delay_id, body.ended_on)
    )


@applications.post("/{delay_id}/retraction")
async def retract_application_delay(
    application_id: uuid.UUID, delay_id: uuid.UUID, _: Worker, session: Db
) -> DelaysOut:
    """The delay was recorded in error. Its history is kept."""
    return await _answer(session, _application(application_id), lambda d, s: d.retract(s, delay_id))


@hearings.get("")
async def read_hearing_delays(hearing_id: uuid.UUID, _: Reader, session: Db) -> DelaysOut:
    """The excused delays recorded on a hearing, and the reasons the law allows (42 CFR
    431.244(f)(4); 7 CFR 273.15(c)(4))."""
    return await _answer(session, _hearing(hearing_id))


@hearings.post("", status_code=status.HTTP_201_CREATED)
async def record_hearing_delay(
    hearing_id: uuid.UUID, body: DelayIn, _: Scheduler, session: Db
) -> DelaysOut:
    """Record why the hearing can't be, or wasn't, decided in time: for SNAP, the household's one
    postponement, from the day the hearing was set for to the day it was put off to. 422 as for an
    application, and ``new_day_needed`` or ``not_scheduled``; 409 ``already_postponed``."""
    return await _answer(session, _hearing(hearing_id), _record(body))


@hearings.post("/{delay_id}/end")
async def end_hearing_delay(
    hearing_id: uuid.UUID, delay_id: uuid.UUID, body: DelayEndIn, _: Scheduler, session: Db
) -> DelaysOut:
    """Record the day a delay that went on ended. 409 ``already_ended``."""
    return await _answer(
        session, _hearing(hearing_id), lambda d, s: d.end(s, delay_id, body.ended_on)
    )


@hearings.post("/{delay_id}/retraction")
async def retract_hearing_delay(
    hearing_id: uuid.UUID, delay_id: uuid.UUID, _: Scheduler, session: Db
) -> DelaysOut:
    """The delay was recorded in error. Its history is kept."""
    return await _answer(session, _hearing(hearing_id), lambda d, s: d.retract(s, delay_id))
