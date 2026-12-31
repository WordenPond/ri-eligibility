"""Reports kept as they were run to be submitted (ADR 0012, #334): docs/architecture/reports.md."""

import uuid
from datetime import date, datetime

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.report_run import ReportRun
from app.schemas.reports import FormOut

UPDATE = "_update"


class NotAnEarlierRunError(ValueError):
    """The run named isn't one of the same report and period, or only one of them is a demo."""


class ReportRuns:
    def __init__(self, session: Session) -> None:
        self.session = session

    def keep(
        self, out: FormOut, params_as_of: datetime, actor: str, updates: ReportRun | None = None
    ) -> ReportRun:
        """Record a report as it is. ``updates``: the earlier run it is submitted in place of."""
        if updates is not None and not _same(out, updates):
            raise NotAnEarlierRunError
        row = ReportRun(
            report=out.report,
            version=out.version,
            since=out.since,
            until=out.until,
            as_of=out.as_of,
            params_as_of=params_as_of,
            release_ref=get_settings().release_ref,
            demo=out.demo,
            content=out.model_dump(mode="json"),
            updates_id=updates.id if updates else None,
            created_by=actor,
        )
        self.session.add(row)
        self.session.flush()
        self.session.refresh(row)
        return row

    def get(self, run_id: uuid.UUID) -> ReportRun | None:
        return self.session.get(ReportRun, run_id)

    def newest(self, limit: int, before: ReportRun | None = None) -> list[ReportRun]:
        order = tuple_(ReportRun.created_at, ReportRun.id)
        rows = select(ReportRun).order_by(ReportRun.created_at.desc(), ReportRun.id.desc())
        if before is not None:
            rows = rows.where(order < (before.created_at, before.id))
        return list(self.session.scalars(rows.limit(limit)))


def _same(out: FormOut, earlier: ReportRun) -> bool:
    return takes_place_of(earlier, out.report, out.since, out.until, out.demo)


def takes_place_of(earlier: ReportRun, report: str, since: date, until: date, demo: bool) -> bool:
    """Whether a run of ``report`` may be submitted in place of ``earlier``: the same report and
    period, both demos or neither. CMS's three-month update takes the place of the month's own
    report, never the reverse."""
    return earlier.report in (report, report.removesuffix(UPDATE)) and (
        earlier.since,
        earlier.until,
        earlier.demo,
    ) == (since, until, demo)
