"""How long a SNAP application has waited, and for whom (#159): docs/architecture/snap-clock.md.

An application has to be decided within 30 days of filing, or the household is told that it is
pending (218-RICR-20-00-1 section 1.3.8(A)(1); 7 CFR 273.2(g)(1), (h)). The delay is the
household's only if the agency asked in writing for what is missing, offered to help, and gave it
the days it has to answer, and these are over (RICR 1.3.8(B)(1)(c)). The notice of what is
missing (``kind`` ``pending``) does all three, so a record of it being given is that request.
Anything else is the agency's delay, and the application may not be denied for it
(RICR 1.3.8(C)(2)).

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
from app.rules import Outcome
from app.rules.programs.snap.eligibility import snap_eligibility
from app.services.determinations import conclusions
from app.services.parameters import parameter_set

DAYS = "snap.application.days"
DECIDED = (Outcome.PASS, Outcome.FAIL)
# Facts the State has to verify itself, so never the household's delay.
THE_STATES = frozenset({"disqualifications"})
WaitingOn = Literal["household", "agency"]


@dataclass(frozen=True)
class Asked:
    """A notice of what is missing that the household was given."""

    determination_id: uuid.UUID
    given_on: date
    due_on: date
    facts: list[dict[str, Any]]  # each {"fact", "person", "fact_id"}, as the determination has it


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
    may_deny_from: date | None  # only when it waits on the household
    rows: list[Any]  # what was read, for the audit log


def missing(row: Determination) -> list[dict[str, Any]]:
    """What the household has to give for this determination: answers and proof."""
    found = conclusions(row)
    listed = [*found.get("facts_needed", []), *found.get("facts_to_verify", [])]
    return [f for f in listed if f["fact"] not in THE_STATES]


def key(fact: dict[str, Any]) -> tuple[str, str | None]:
    return fact["fact"], fact["person"]


class SnapClock:
    def __init__(self, session: Session) -> None:
        self.session = session

    def today(self) -> date:
        now: datetime | None = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        return now.astimezone(RHODE_ISLAND).date()

    def days(self, on: date) -> tuple[int, int, int]:
        """Days to decide, at least to answer, and before a denial, in force on ``on``. Raises
        ``ParameterError`` if they are not on record, or not reviewed outside DEMO MODE."""
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        held = params.get(DAYS, on)
        return tuple(  # type: ignore[return-value]
            int(held.number(k)) for k in ("decide_within", "respond_within", "deny_after")
        )

    def clock(self, application: Application) -> Clock:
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
            waiting_on = "household" if still_missing else "agency"
            if still_missing:
                last_due = max(a.due_on for a in overdue)
                may_deny_from = max(deny_from, last_due) + timedelta(days=1)
        return Clock(
            application_id=application.id,
            filed_on=filed,
            today=today,
            days_since_filing=(today - filed).days,
            decide_by=filed + timedelta(days=decide_within),
            deny_after=deny_from,
            decided=decided,
            latest=latest,
            asked=list(asked.values()),
            waiting_on=waiting_on,
            still_missing=still_missing,
            may_deny_from=may_deny_from,
            rows=[*rows, *(d for d, _ in given)],
        )


__all__ = ["DECIDED", "Asked", "Clock", "SnapClock", "key", "missing"]
