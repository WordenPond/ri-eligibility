"""Fair hearings and appeals (#47): docs/architecture/appeals.md.

Recording a request and scheduling it (``hearing:record``) is a worker's or supervisor's act;
deciding one (``hearing:decide``) is a hearing officer's, kept separate (42 CFR 431.10(b))."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.models.determinations import FtiNotVisibleError
from app.models.hearings import HearingDecision, HearingRequest, HearingSchedule
from app.routes.security import authorize
from app.schemas.determination import ReplayOut
from app.schemas.hearing import (
    DecideHearingIn,
    HearingDecisionOut,
    HearingOfficerViewOut,
    HearingRequestOut,
    HearingScheduleOut,
    HearingViewOut,
    RequestHearingIn,
    ScheduleHearingIn,
)
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService
from app.services.hearings import AlreadyDecidedError, HearingError, HearingService

router = APIRouter(prefix="/v1/hearings", tags=["hearings"])

REQUEST_FIELDS = (
    "program",
    "application_id",
    "determination_id",
    "requested_on",
    "channel",
    "continued_benefits_elected",
    "expedited",
)
SCHEDULE_FIELDS = ("scheduled_for", "adjustment_conference", "location")
DECISION_FIELDS = ("outcome", "decided_on", "redecide_application_id", "redecide_month")


def _find(session: Session, hearing_id: uuid.UUID) -> HearingRequest:
    try:
        return HearingService(session).get(hearing_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="hearing request not found") from None


def _error(exc: HearingError) -> HTTPException:
    status_code = status.HTTP_409_CONFLICT if isinstance(exc, AlreadyDecidedError) else 422
    problem = {"type": exc.code, "loc": ["body"], "msg": str(exc)}
    return HTTPException(status_code, detail=[problem])


@router.post("", status_code=status.HTTP_201_CREATED)
async def request_hearing(
    body: RequestHearingIn,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingRequestOut:
    """Record that a household asked for a fair hearing on a determination. Recorded even when
    late: lateness decides whether benefits continue, never whether the request is kept."""

    def run() -> HearingRequestOut:
        determinations = DeterminationService(session)
        try:
            determination = determinations.get(body.determination_id)
        except LookupError:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail="determination not found"
            ) from None
        try:
            row = HearingService(session).request(
                determination,
                person_id=body.person_id or determination.person_id,
                requested_on=body.requested_on,
                channel=body.channel,
                reason=body.reason,
                continued_benefits_elected=body.continued_benefits_elected,
                expedited=body.expedited,
            )
        except HearingError as exc:
            raise _error(exc) from None
        shown = HearingRequestOut.of(row)
        default_audit_log().record_disclosure(session, [row], fields=REQUEST_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{hearing_id}")
async def read_hearing(
    hearing_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingViewOut:
    """The hearing request with its latest schedule and decision, if any."""

    def run() -> HearingViewOut:
        view = HearingService(session).view(hearing_id)
        rows: list[HearingRequest | HearingSchedule | HearingDecision] = [view.request]
        if view.schedule is not None:
            rows.append(view.schedule)
        if view.decision is not None:
            rows.append(view.decision)
        for row in rows:
            fields = (
                REQUEST_FIELDS
                if isinstance(row, HearingRequest)
                else SCHEDULE_FIELDS
                if isinstance(row, HearingSchedule)
                else DECISION_FIELDS
            )
            default_audit_log().record_disclosure(session, [row], fields=fields)
        return HearingViewOut(
            request=HearingRequestOut.of(view.request),
            schedule=HearingScheduleOut.of(view.schedule) if view.schedule else None,
            decision=HearingDecisionOut.of(view.decision) if view.decision else None,
        )

    try:
        return await run_in_threadpool(run)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="hearing request not found") from None


@router.get("")
async def list_hearings(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[HearingRequestOut]:
    """Every hearing request against an application, earliest first."""

    def run() -> list[HearingRequestOut]:
        rows = HearingService(session).for_application(application_id)
        if rows:
            default_audit_log().record_disclosure(session, rows, fields=REQUEST_FIELDS)
        return [HearingRequestOut.of(r) for r in rows]

    return await run_in_threadpool(run)


@router.post("/{hearing_id}/schedule", status_code=status.HTTP_201_CREATED)
async def schedule_hearing(
    hearing_id: uuid.UUID,
    body: ScheduleHearingIn,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingScheduleOut:
    """Record when the hearing (or an optional Adjustment Conference) is set for. A later call
    for the same request reschedules it; the latest is what shows."""

    def run() -> HearingScheduleOut:
        hearing = _find(session, hearing_id)
        try:
            row = HearingService(session).schedule(
                hearing,
                scheduled_for=body.scheduled_for,
                adjustment_conference=body.adjustment_conference,
                location=body.location,
            )
        except HearingError as exc:
            raise _error(exc) from None
        shown = HearingScheduleOut.of(row)
        default_audit_log().record_disclosure(session, [row], fields=SCHEDULE_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.post("/{hearing_id}/decide", status_code=status.HTTP_201_CREATED)
async def decide_hearing(
    hearing_id: uuid.UUID,
    body: DecideHearingIn,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_DECIDE))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingDecisionOut:
    """Record the hearing officer's decision. A reversal or modification names the month to
    redecide; it never rewrites the determination under appeal. A hearing is decided once (409)."""

    def run() -> HearingDecisionOut:
        hearing = _find(session, hearing_id)
        try:
            row = HearingService(session).decide(
                hearing,
                outcome=body.outcome,
                decided_on_day=body.decided_on,
                rationale=body.rationale,
                redecide_month=body.redecide_month,
            )
        except HearingError as exc:
            raise _error(exc) from None
        shown = HearingDecisionOut.of(row)
        default_audit_log().record_disclosure(session, [row], fields=DECISION_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{hearing_id}/officer-view")
async def hearing_officer_view(
    hearing_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_DECIDE))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingOfficerViewOut:
    """The hearing record beside the replayed trace of the determination under appeal: does
    today's system reproduce it exactly? (``docs/architecture/determinations.md#replay``)."""

    def run() -> HearingOfficerViewOut:
        hearings = HearingService(session)
        try:
            view = hearings.view(hearing_id)
        except LookupError:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail="hearing request not found"
            ) from None
        try:
            result = DeterminationService(session).replay(view.request.determination_id)
        except FtiNotVisibleError:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=(
                    "this determination used federal tax information, "
                    "which this request may not read"
                ),
            ) from None
        default_audit_log().record_disclosure(session, [view.request], fields=REQUEST_FIELDS)
        if view.schedule is not None:
            default_audit_log().record_disclosure(session, [view.schedule], fields=SCHEDULE_FIELDS)
        if view.decision is not None:
            default_audit_log().record_disclosure(session, [view.decision], fields=DECISION_FIELDS)
        return HearingOfficerViewOut(
            view=HearingViewOut(
                request=HearingRequestOut.of(view.request),
                schedule=HearingScheduleOut.of(view.schedule) if view.schedule else None,
                decision=HearingDecisionOut.of(view.decision) if view.decision else None,
            ),
            replay=ReplayOut(**vars(result)),
        )

    return await run_in_threadpool(run)
