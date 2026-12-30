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
from app.models.hearings import HearingNoticeKind, HearingRequest, ReopeningReason
from app.notices import Language
from app.routes.security import authorize
from app.schemas.determination import ReplayOut
from app.schemas.hearing import (
    DecideHearingIn,
    HearingDecisionOut,
    HearingOfficerViewOut,
    HearingRequestOut,
    HearingScheduleOut,
    HearingViewOut,
    ReopenHearingIn,
    RequestHearingIn,
    ScheduleHearingIn,
    WrittenDecisionIn,
    WrittenDecisionOut,
)
from app.schemas.hearing_notice import (
    HearingNoticeGivenIn,
    HearingNoticeGivenOut,
    HearingNoticeOut,
)
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService
from app.services.hearing_deadline import hearing_deadline
from app.services.hearing_notices import HearingNoticeService
from app.services.hearings import (
    AlreadyDecidedError,
    HearingError,
    HearingService,
    HearingView,
)
from app.services.notices import DeliveryError, NoNoticeError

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
SCHEDULE_FIELDS = ("scheduled_for", "adjustment_conference", "location", "less_notice")
DECISION_FIELDS = (
    "outcome",
    "decided_on",
    "redecide_application_id",
    "redecide_month",
    "withdrawn_orally",
)
TEXT_FIELDS = ("language", "facts", "conclusions", "evidence", "regulations", "effect")
REOPENING_FIELDS = ("reason", "asked_on")
NOTICE_FIELDS = ("kind", "language", "method", "given_on", "representative_lineage_id")
NAME_FIELDS = ("given_name", "middle_name", "family_name", "suffix")
DELAY_FIELDS = ("reason", "began_on", "ended_on")


def _find(session: Session, hearing_id: uuid.UUID) -> HearingRequest:
    try:
        return HearingService(session).get(hearing_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="hearing request not found") from None


def _shown(session: Session, view: HearingView) -> HearingViewOut:
    """The hearing, its latest schedule, its decision and the day to decide it by, each recorded
    as disclosed."""
    deadline = hearing_deadline(session, view.request)
    log = default_audit_log()
    log.record_disclosure(session, [view.request], fields=REQUEST_FIELDS)
    if view.schedule is not None:
        log.record_disclosure(session, [view.schedule], fields=SCHEDULE_FIELDS)
    if view.decision is not None:
        log.record_disclosure(session, [view.decision], fields=DECISION_FIELDS)
    if view.texts:
        log.record_disclosure(session, list(view.texts.values()), fields=TEXT_FIELDS)
    if view.reopenings:
        log.record_disclosure(session, view.reopenings, fields=REOPENING_FIELDS)
    if deadline.delays:
        log.record_disclosure(session, list(deadline.delays), fields=DELAY_FIELDS)
    return HearingViewOut.of(view, deadline)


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
        return _shown(session, view)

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
                less_notice=body.less_notice,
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
    redecide; it never rewrites the determination under appeal. A hearing is decided once (409),
    unless it is reopened. On the merits, or for a dismissal, the decision has to come ``written``;
    a no-show needs the household to have been told of the day in time."""

    def run() -> HearingDecisionOut:
        hearing = _find(session, hearing_id)
        try:
            row = HearingService(session).decide(
                hearing,
                outcome=body.outcome,
                decided_on_day=body.decided_on,
                rationale=body.rationale,
                redecide_month=body.redecide_month,
                written=body.written.written() if body.written else None,
                withdrawn_orally=body.withdrawn_orally,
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
        return HearingOfficerViewOut(
            view=_shown(session, view),
            replay=ReplayOut(**vars(result)),
        )

    return await run_in_threadpool(run)


@router.post("/{hearing_id}/decision-text", status_code=status.HTTP_201_CREATED)
async def write_decision(
    hearing_id: uuid.UUID,
    body: WrittenDecisionIn,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_DECIDE))],
    session: Annotated[Session, Depends(get_db)],
) -> WrittenDecisionOut:
    """The decision's words in another language, translated by a person, or a correction of them.
    422 once the notice was given in that language: what the household read stays as it was."""

    def run() -> WrittenDecisionOut:
        hearing = _find(session, hearing_id)
        try:
            row = HearingService(session).write(hearing, body.written())
        except HearingError as exc:
            raise _error(exc) from None
        shown = WrittenDecisionOut.of(row)
        default_audit_log().record_disclosure(session, [row], fields=TEXT_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


def _reopen(
    session: Session, hearing_id: uuid.UUID, reason: ReopeningReason, body: ReopenHearingIn
) -> HearingViewOut:
    hearing = _find(session, hearing_id)
    service = HearingService(session)
    try:
        service.reopen(hearing, reason=reason, asked_on=body.asked_on)
    except HearingError as exc:
        raise _error(exc) from None
    shown = _shown(session, service.view(hearing_id))
    session.commit()
    return shown


@router.post("/{hearing_id}/reinstate", status_code=status.HTTP_201_CREATED)
async def reinstate_hearing(
    hearing_id: uuid.UUID,
    body: ReopenHearingIn,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingViewOut:
    """A SNAP household that withdrew by word of mouth asked for its hearing back (7 CFR
    273.15(j)(2)). The time to decide it starts again on the day it asked."""
    return await run_in_threadpool(_reopen, session, hearing_id, ReopeningReason.REINSTATED, body)


@router.post("/{hearing_id}/vacate-dismissal", status_code=status.HTTP_201_CREATED)
async def vacate_dismissal(
    hearing_id: uuid.UUID,
    body: ReopenHearingIn,
    _: Annotated[Principal, Depends(authorize(Permission.HEARING_DECIDE))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingViewOut:
    """The hearing officer found good cause for not appearing: the dismissal is vacated and the
    hearing needs a new day (210-RICR-10-05-2 section 2.3.1(E)(3), (4))."""
    return await run_in_threadpool(_reopen, session, hearing_id, ReopeningReason.GOOD_CAUSE, body)


def _no_notice(exc: NoNoticeError) -> HTTPException:
    problem = {"type": exc.code, "loc": ["path", "hearing_id"], "msg": str(exc)}
    return HTTPException(status.HTTP_409_CONFLICT, detail=[problem])


@router.get("/{hearing_id}/notice")
async def read_hearing_notice(
    hearing_id: uuid.UUID,
    kind: HearingNoticeKind,
    language: Language,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
    representative: uuid.UUID | None = None,
) -> HearingNoticeOut:
    """The notice of the day set for the hearing (``scheduled``) or of how it ended
    (``decision``). 409 when there is none to give, with the reason: for one, ``not_translated``
    while the hearing officer's words are not on record in ``language``."""

    def run() -> HearingNoticeOut:
        hearing = _find(session, hearing_id)
        try:
            notice = HearingNoticeService(session).notice(hearing, kind, language, representative)
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        log = default_audit_log()
        log.record_disclosure(session, [hearing], fields=REQUEST_FIELDS)
        fields = SCHEDULE_FIELDS if kind is HearingNoticeKind.SCHEDULED else DECISION_FIELDS
        log.record_disclosure(session, [notice.about], fields=fields)
        if notice.text is not None:
            log.record_disclosure(session, [notice.text], fields=TEXT_FIELDS)
        log.record_disclosure(session, [notice.name], fields=NAME_FIELDS)
        if notice.designations:
            log.record_disclosure(session, notice.designations, fields=["attributes"])
        return notice.out

    return await run_in_threadpool(run)


@router.post("/{hearing_id}/notice/given", status_code=status.HTTP_201_CREATED)
async def record_hearing_notice_given(
    hearing_id: uuid.UUID,
    body: HearingNoticeGivenIn,
    _: Annotated[Principal, Depends(authorize(Permission.NOTICE_RECORD))],
    session: Annotated[Session, Depends(get_db)],
) -> HearingNoticeGivenOut:
    """Record that the household, or the representative named, was given the notice. 409 when there
    is none to give; 422 when the date is in the future or before what it says was recorded."""

    def run() -> HearingNoticeGivenOut:
        hearing = _find(session, hearing_id)
        try:
            row = HearingNoticeService(session).record_given(
                hearing, body.kind, body.language, body.method, body.given_on, body.representative
            )
        except NoNoticeError as exc:
            raise _no_notice(exc) from None
        except DeliveryError as exc:
            problem = {"type": "invalid_date", "loc": ["body", "given_on"], "msg": str(exc)}
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=[problem]) from None
        shown = HearingNoticeGivenOut.of(row)
        default_audit_log().record_disclosure(session, [row], fields=NOTICE_FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("/{hearing_id}/notice/given")
async def list_hearing_notices_given(
    hearing_id: uuid.UUID,
    kind: HearingNoticeKind,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> list[HearingNoticeGivenOut]:
    """Every record of the notice of this kind being given, about the day or the decision that
    stands now, the earliest first."""

    def run() -> list[HearingNoticeGivenOut]:
        rows = HearingNoticeService(session).given(_find(session, hearing_id), kind)
        if rows:
            default_audit_log().record_disclosure(session, rows, fields=NOTICE_FIELDS)
        return [HearingNoticeGivenOut.of(row) for row in rows]

    return await run_in_threadpool(run)
