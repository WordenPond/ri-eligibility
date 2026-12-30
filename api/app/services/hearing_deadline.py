"""The day a fair hearing is to be decided by (docs/architecture/appeals.md#deadlines): the limit of
its program, extended by the delays on record that the law excuses, as the compliance report counts
it (``app/reports/limits.py``). Shown to staff; nothing is refused because of it."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.facts import PersonFact
from app.models.hearings import HearingRequest
from app.params import ParameterError
from app.reports import limits
from app.reports.records import Delay
from app.rules import Program
from app.services.delays import Delays
from app.services.hearings import HearingService
from app.services.parameters import parameter_set


@dataclass(frozen=True)
class HearingDeadline:
    """``decide_by``: None when the limit is not on record or not reviewed, or while the hearing
    is ``on_hold``: a delay the law excuses goes on, so the last day isn't known yet."""

    decide_by: date | None
    on_hold: bool
    delays: tuple[PersonFact, ...]  # what it was read from


def hearing_deadline(session: Session, hearing: HearingRequest) -> HearingDeadline:
    subject = Delays(session)
    rows = tuple(subject.on_record(subject.of_hearing(hearing)))
    delays = [_delay(row) for row in rows]
    since = HearingService(session).counts_from(hearing)
    delays = [d for d in delays if d.began >= since]  # those of a hearing since asked back are over
    params = parameter_set(session, allow_drafts=get_settings().demo_mode)
    try:
        if hearing.program is Program.SNAP:
            due = limits.snap_postponed(params, since, delays)
        else:
            due = limits.excused(limits.medicaid_hearing(params, since, hearing.expedited), delays)
    except ParameterError:
        return HearingDeadline(None, False, rows)
    on_hold = due == date.max
    return HearingDeadline(None if on_hold else due, on_hold, rows)


def _delay(row: PersonFact) -> Delay:
    ended = row.attributes["ended_on"]
    return Delay(
        person=None,
        began=date.fromisoformat(row.attributes["began_on"]),
        ended=date.fromisoformat(ended) if ended else None,
    )


__all__ = ["HearingDeadline", "hearing_deadline"]
