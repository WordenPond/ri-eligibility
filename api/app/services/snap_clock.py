"""How long a SNAP application has waited, and for whom (#159): docs/architecture/snap-clock.md.

An application has to be decided within 30 days of filing, or the household is told that it is
pending (218-RICR-20-00-1 section 1.3.8(A)(1); 7 CFR 273.2(g)(1), (h)). The delay is the
household's only if the agency asked in writing for what is missing, offered to help, and gave it
the days it has to answer, and these are over (RICR 1.3.8(B)(1)(c)). The notice of what is
missing (``kind`` ``pending``) does all three, so a record of it being given is that request.
Anything else is the agency's delay, and the application may not be denied for it
(RICR 1.3.8(C)(2)).

A missed interview is never asked for in writing. It is the household's delay once it was told
that it missed it and that rescheduling is its to do (the notice of missed interview), had the
same days to get in touch as to answer a request, and did not (7 CFR 273.2(e)(3), (h)(1)(i)(D);
RICR 1.3.8(B)(1)(c)(2), (d)). Then it may be denied once day 60 is over too: 273.2(g)(3) and RICR
1.3.7(B) deny on day 30, but RICR 1.3.8(C)(1)(c) lets a household whose delay it is act within 60
days on the same application, and that reading favors it, as for proof not given.

Nothing here decides or denies anything. It reads the determinations and the record of notices.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.application import Application
from app.models.determinations import Determination
from app.models.notices import NoticeDelivery
from app.notices.snap import RHODE_ISLAND
from app.params import ParameterSet
from app.rules import Outcome
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import MISSED_INTERVIEW
from app.services.determinations import conclusions
from app.services.parameters import parameter_set
from app.services.snap_interviews import interviews, missed

DAYS = "snap.application.days"
DECIDED = (Outcome.PASS, Outcome.FAIL)
# Facts the State has to verify itself, so never the household's delay.
THE_STATES = frozenset({"disqualifications"})
# Never asked for in writing: a missed interview has a notice of its own (#45).
INTERVIEW = "interview"
NOT_IN_WRITING = THE_STATES | {INTERVIEW}
WaitingOn = Literal["household", "agency"]


@dataclass(frozen=True)
class Asked:
    """A notice of what is missing that the household was given."""

    determination_id: uuid.UUID
    given_on: date
    due_on: date
    facts: list[dict[str, Any]]  # each {"fact", "person", "fact_id"}, as the determination has it


@dataclass(frozen=True)
class MissedInterview:
    """The household missed its interview and none was held after it (#45). ``notice_given_on``:
    the day it was given the notice of missed interview, if it was; ``contacted_on``: the day it
    got in touch after missing it, if it did. ``due_on``: the last of the days it was given to get
    in touch. ``may_deny_from``: from when the application may be denied for it, if it does not."""

    missed_on: date
    notice_given_on: date | None
    contacted_on: date | None
    due_on: date | None
    may_deny_from: date | None


@dataclass(frozen=True)
class Clock:
    application_id: uuid.UUID
    filed_on: date
    today: date
    days_since_filing: int
    decide_by: date  # the last day to decide it, or to tell the household that it is pending
    deny_after: date  # from the day after this, it can be denied for what the household owes
    decided: bool  # approved or denied
    latest: Determination | None
    asked: list[Asked]
    waiting_on: WaitingOn | None  # None once it is decided
    still_missing: list[dict[str, Any]]  # what the household owes and was asked for in writing
    may_deny_from: date | None  # only when it waits on the household for what it was asked
    missed_interview: MissedInterview | None  # while the interview it missed is still needed
    rows: list[Any]  # what was read, for the audit log

    @property
    def first_denial(self) -> date | None:
        """The first day it may be denied for the household's delay, for whichever reason."""
        missed = self.missed_interview
        days = [d for d in (self.may_deny_from, missed and missed.may_deny_from) if d]
        return min(days) if days else None


def missing(row: Determination) -> list[dict[str, Any]]:
    """What the household has to give for this determination: answers and proof."""
    found = conclusions(row)
    listed = [*found.get("facts_needed", []), *found.get("facts_to_verify", [])]
    return [f for f in listed if f["fact"] not in NOT_IN_WRITING]


def deny_for_interview_from(due: date, day_60: date) -> date:
    """From when an application may be denied for a missed interview, if the household was given
    until ``due`` to get in touch and did not: once day 60 and its days are both over, as for what
    it was asked for in writing (RICR 1.3.8(A)(1)(b), (C)(1)(c); 7 CFR 273.2(g)(3) and RICR
    1.3.7(B) would deny on day 30)."""
    return max(day_60, due) + timedelta(days=1)


def needs_interview(row: Determination) -> bool:
    """Whether this determination waits for the household's interview."""
    return any(f["fact"] == INTERVIEW for f in conclusions(row).get("facts_needed", []))


def key(fact: dict[str, Any]) -> tuple[str, str | None]:
    return fact["fact"], fact["person"]


class SnapClock:
    def __init__(self, session: Session) -> None:
        self.session = session
        self._read: list[Any] = []  # interview records and notices, for the audit log
        self._figures: ParameterSet | None = None  # read once, however many applications ask

    def today(self) -> date:
        now: datetime | None = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        return now.astimezone(RHODE_ISLAND).date()

    def days(self, on: date) -> tuple[int, int, int]:
        """Days to decide, at least to answer, and before a denial, in force on ``on``. Raises
        ``ParameterError`` if they are not on record, or not reviewed outside DEMO MODE."""
        if self._figures is None:
            self._figures = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        held = self._figures.get(DAYS, on)
        return tuple(  # type: ignore[return-value]
            int(held.number(k)) for k in ("decide_within", "respond_within", "deny_after")
        )

    def clock(self, application: Application) -> Clock:
        self._read = []
        today = self.today()
        filed = application.application_date
        decide_within, respond_within, deny_after = self.days(filed)
        demo = get_settings().demo_mode
        rows = [
            r
            for r in self.session.scalars(
                select(Determination)
                .where(
                    Determination.application_id == application.id,
                    Determination.rule_id == snap_eligibility.id,
                )
                .order_by(Determination.params_as_of)
            )
            # What was decided in DEMO MODE was never real (docs/architecture/demo-mode.md).
            if demo or not r.demo
        ]
        decided = any(r.outcome in DECIDED for r in rows)
        latest = rows[-1] if rows else None
        given = list(
            self.session.execute(
                select(NoticeDelivery, Determination)
                .join(Determination, Determination.id == NoticeDelivery.determination_id)
                .where(
                    NoticeDelivery.determination_id.in_([r.id for r in rows]),
                    NoticeDelivery.kind == "pending",
                )
                .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
            )
        )
        asked: dict[uuid.UUID, Asked] = {}
        for delivery, row in given:  # once is enough, in whichever language
            if row.id not in asked:
                due = delivery.given_on + timedelta(days=respond_within)
                asked[row.id] = Asked(row.id, delivery.given_on, due, missing(row))
        deny_from = filed + timedelta(days=deny_after)
        waiting_on: WaitingOn | None = None
        still_missing: list[dict[str, Any]] = []
        may_deny_from = None
        if not decided:
            owed = {key(f): f for f in missing(latest)} if latest else {}
            # Asked in writing, with help offered, and the days to answer are over.
            overdue = [a for a in asked.values() if a.due_on < today]
            still_missing = [
                owed[k]
                for k in dict.fromkeys(key(f) for a in overdue for f in a.facts)
                if k in owed
            ]
            if still_missing:
                last_due = max(a.due_on for a in overdue)
                may_deny_from = max(deny_from, last_due) + timedelta(days=1)
        decide_by = filed + timedelta(days=decide_within)
        interview = None
        if not decided and latest is not None and needs_interview(latest):
            ids = [r.id for r in rows]
            interview = self._missed_interview(application, ids, respond_within, deny_from)
        if not decided:
            # Told, and its days to get in touch are over.
            late = interview and interview.due_on and interview.due_on < today
            theirs = still_missing or (late and interview and interview.may_deny_from)
            waiting_on = "household" if theirs else "agency"
        return Clock(
            application_id=application.id,
            filed_on=filed,
            today=today,
            days_since_filing=(today - filed).days,
            decide_by=decide_by,
            deny_after=deny_from,
            decided=decided,
            latest=latest,
            asked=list(asked.values()),
            waiting_on=waiting_on,
            still_missing=still_missing,
            may_deny_from=may_deny_from,
            missed_interview=interview,
            rows=[*rows, *(d for d, _ in given), *self._read],
        )

    def _missed_interview(
        self, application: Application, decisions: list[uuid.UUID], within: int, day_60: date
    ) -> MissedInterview | None:
        """The interview the household missed, if it did and none was held since: when it was
        given the notice of missed interview, and until when it had to get in touch (``within``
        days, as for a request in writing: RICR 1.3.8(B)(1)(c)(2)). If it did not, the application
        may be denied once day 60 is over too (``deny_for_interview_from``)."""
        said = interviews(self.session, application.id)
        self._read.extend(s.row for s in said)
        gone = missed(said)
        if gone is None:
            return None
        told = self.session.scalars(
            select(NoticeDelivery)
            .where(
                NoticeDelivery.determination_id.in_(decisions),
                NoticeDelivery.kind == MISSED_INTERVIEW,
                NoticeDelivery.given_on >= gone.on,
            )
            .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
        ).first()
        self._read.extend([told] if told else [])
        given_on = told.given_on if told else None
        due = given_on + timedelta(days=within) if given_on else None
        may_deny_from = None
        if due is not None and gone.contacted is None:
            may_deny_from = deny_for_interview_from(due, day_60)
        return MissedInterview(gone.on, given_on, gone.contacted, due, may_deny_from)


__all__ = [
    "DECIDED",
    "INTERVIEW",
    "Asked",
    "Clock",
    "MissedInterview",
    "SnapClock",
    "deny_for_interview_from",
    "key",
    "missing",
    "needs_interview",
]
