"""Reports counted outside the processes that serve pages, and kept (#399): reports.md.

A report takes minutes with a State's caseload, and gigabytes, so the API never counts one. It
records a ``ReportRequest``; the ``reports`` worker (``python -m app.reports.worker``) counts it as
of the moment asked and keeps a ``ReportCount``. A page shows the latest count, and when it was
counted. Both are insert-only, about nobody.

Several workers may run: each takes a request under a transaction-level advisory lock, so no two
count the same one, and a worker that stops lets go of it. The count's key is the request, so it
is kept once whatever happens.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime

from sqlalchemy import ColumnElement, exists, func, select, text
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditAction, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.report_run import ReportCount, ReportRequest
from app.notices.snap import RHODE_ISLAND
from app.reports.caseload import caseload
from app.reports.compliance import compliance
from app.reports.eligibility_processing import eligibility_processing, eligibility_processing_update
from app.reports.fns_366b import fns_366b
from app.reports.performance_indicators import performance_indicators
from app.schemas.reports import CaseloadOut, ComplianceOut, FormOut, ReportOut
from app.services.audit import default_audit_log
from app.services.report_runs import NotAnEarlierRunError, ReportRuns

log = get_logger(__name__)

# Who counts, for whoever asked (``on_behalf_of``): for the purpose of reporting, never with
# federal tax information, and statewide, as only supervisors may ask.
WORKER = AuditContext("report-worker", ActorType.SYSTEM, Purpose.REPORTING)
# Requests looked at for one to take, oldest first. Others are being counted by other workers.
LOOKED_AT = 20
FAILED = "count_failed"


@dataclass(frozen=True)
class Report:
    make: Callable[[Session, date, date, datetime], ReportOut]
    out: type[ReportOut]


REPORTS: dict[str, Report] = {
    "caseload": Report(caseload, CaseloadOut),
    "compliance": Report(compliance, ComplianceOut),
    "fns_366b": Report(fns_366b, FormOut),
    "performance_indicators": Report(performance_indicators, FormOut),
    "eligibility_processing": Report(eligibility_processing, FormOut),
    "eligibility_processing_update": Report(eligibility_processing_update, FormOut),
}


@dataclass(frozen=True)
class Latest:
    """The latest count of a report and period, and a request since then not counted yet."""

    count: ReportCount | None
    asked: ReportRequest | None
    waiting: ReportRequest | None


class ReportRequests:
    def __init__(self, session: Session) -> None:
        self.session = session

    def ask(
        self,
        report: str,
        since: date,
        until: date,
        actor: str,
        as_of: datetime | None = None,
        *,
        keep: bool = False,
        updates: uuid.UUID | None = None,
    ) -> ReportRequest:
        """Ask for a report to be counted as of ``as_of`` (now unless given). One already waiting
        for the same is that one: nothing is counted twice for asking twice. One to keep is always
        new: it is someone's run."""
        if not keep:
            same = (
                select(ReportRequest)
                .where(*_period(report, since, until), *_waiting(), ReportRequest.keep.is_(False))
                .order_by(ReportRequest.created_at.desc())
            )
            if as_of is not None:
                same = same.where(ReportRequest.as_of == as_of)
            found = self.session.scalars(same.limit(1)).first()
            if found is not None:
                return found
        row = ReportRequest(
            report=report,
            since=since,
            until=until,
            as_of=as_of or datetime.now(RHODE_ISLAND),
            keep=keep,
            updates_id=updates,
            created_by=actor,
        )
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)
        default_audit_log().record(AuditAction.CREATE, "report_request", [row.id], fields=[report])
        return row

    def latest(
        self, report: str, since: date, until: date, as_of: datetime | None = None
    ) -> Latest:
        """The latest count of the report and period (with ``as_of``, of that moment), and the
        latest request not counted yet, if it came after it."""
        asked = select(ReportRequest).where(*_period(report, since, until))
        if as_of is not None:
            asked = asked.where(ReportRequest.as_of == as_of)
        counted = self.session.execute(
            asked.add_columns(ReportCount)
            .join(ReportCount, ReportCount.request_id == ReportRequest.id)
            .where(ReportCount.content.is_not(None))
            .order_by(ReportRequest.as_of.desc(), ReportRequest.created_at.desc())
            .limit(1)
        ).first()
        waiting = self.session.scalars(
            asked.where(*_waiting()).order_by(ReportRequest.created_at.desc()).limit(1)
        ).first()
        request: ReportRequest | None = None
        count: ReportCount | None = None
        if counted is not None:
            request, count = counted
        if waiting is not None and request is not None and waiting.as_of <= request.as_of:
            waiting = None  # it would show nothing newer
        return Latest(count, request, waiting)

    def get(self, request_id: uuid.UUID) -> tuple[ReportRequest, ReportCount | None] | None:
        row = self.session.get(ReportRequest, request_id)
        if row is None:
            return None
        return row, self.session.get(ReportCount, request_id)


def shown(count: ReportCount, waiting: ReportRequest | None) -> ReportOut:
    """A count as a report, with when it was counted, and whether a newer one is being prepared."""
    content = count.content
    if content is None:  # pragma: no cover (latest only finds counts with content)
        raise ValueError("a refused count has no report")
    out = REPORTS[content["report"]].out.model_validate(content)
    return out.model_copy(update={"counted_at": count.created_at, "preparing": waiting is not None})


def prepare_next(session: Session) -> bool:
    """Count the oldest request nobody counted and no other worker is counting. False when there
    is none. The session's transaction is committed."""
    with acting_as(WORKER):
        candidates = session.scalars(
            select(ReportRequest)
            .where(*_waiting())
            .order_by(ReportRequest.created_at)
            .limit(LOOKED_AT)
        ).all()
        for request in candidates:
            # Held until this transaction ends: another worker skips it, one that stops lets go.
            if session.scalar(select(func.pg_try_advisory_xact_lock(_key(request.id)))):
                if session.get(ReportCount, request.id) is None:  # counted while we looked
                    _count(session, request)
                    return True
                session.rollback()
        session.rollback()
        return False


def _count(session: Session, request: ReportRequest) -> None:
    started = _now(session)
    request_id, report = request.id, request.report
    with acting_as(replace(WORKER, on_behalf_of=request.created_by)):
        try:
            out = REPORTS[report].make(session, request.since, request.until, request.as_of)
            run = _kept(session, request, out) if request.keep else None
        except NotAnEarlierRunError:
            session.rollback()
            _refused(session, request_id, started, "updates_another_report")
            return
        except Exception as failed:
            log.error("report_count_failed", resource_id=str(request_id), exc_info=failed)
            session.rollback()
            _refused(session, request_id, started, FAILED)
            return
        session.add(
            ReportCount(
                request_id=request_id,
                content=out.model_dump(mode="json"),
                run_id=run,
                release_ref=get_settings().release_ref,
                started_at=started,
            )
        )
        default_audit_log().record(
            AuditAction.CREATE, "report_count", [request_id], fields=[report]
        )
        session.commit()


def _kept(session: Session, request: ReportRequest, out: ReportOut) -> uuid.UUID:
    if not isinstance(out, FormOut):  # pragma: no cover (only forms are asked for to keep)
        raise TypeError("only a federal form is kept as a run")
    runs = ReportRuns(session)
    earlier = runs.get(request.updates_id) if request.updates_id else None
    read_at = _now(session)
    row = runs.keep(out, read_at, request.created_by, earlier)
    default_audit_log().record(AuditAction.CREATE, "report_run", [row.id], fields=[row.report])
    return row.id


def _refused(session: Session, request_id: uuid.UUID, started: datetime, why: str) -> None:
    """Keep why a request couldn't be counted. The rollback let go of its lock, so it is taken
    again, and another worker may have counted it meanwhile."""
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _key(request_id)})
    if session.get(ReportCount, request_id) is None:
        session.add(
            ReportCount(
                request_id=request_id,
                refused=why,
                release_ref=get_settings().release_ref,
                started_at=started,
            )
        )
    session.commit()


def _now(session: Session) -> datetime:
    """The database's clock, as determinations read it."""
    now = session.scalar(select(func.clock_timestamp()))
    if not isinstance(now, datetime):  # pragma: no cover (PostgreSQL always answers)
        raise TypeError("no time from the database")
    return now


def _key(request: uuid.UUID) -> int:
    """A request's advisory lock: 64 bits of its id, as PostgreSQL's signed bigint."""
    return int.from_bytes(request.bytes[:8], "big", signed=True)


def _period(report: str, since: date, until: date) -> tuple[ColumnElement[bool], ...]:
    return (
        ReportRequest.report == report,
        ReportRequest.since == since,
        ReportRequest.until == until,
    )


def _waiting() -> tuple[ColumnElement[bool], ...]:
    return (~exists().where(ReportCount.request_id == ReportRequest.id),)
