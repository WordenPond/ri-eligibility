"""Whether the household caused its application to wait past day 30 (#132):
docs/architecture/snap-clock.md.

Then it is not entitled to the month of application, and benefits start with the next month
(7 CFR 273.2(h)(2)(ii); 218-RICR-20-00-1 section 1.3.8(C)(1)(b), (d)). The delay is the
household's only if the agency asked in writing for what is missing, offered help, and gave it
at least 15 days, and these were over before day 30 (RICR 1.3.8(B)(1)(c)), and what it was asked
for had not come by day 30. Anything unclear counts as the agency's delay.

So is an interview the household missed and did not make up by day 30, once it was told before
day 30 that rescheduling was its to do and did not get in touch by then (7 CFR 273.2(h)(1)(i)(D);
RICR 1.3.8(B)(1)(d); #45). If it got in touch, a second interview was the agency's to schedule.

A recertification is tested the same way, with the last day of the period it renews in place of
day 30 (#45): what the household had not done by then is why its new period's first month is paid
only from the day it did it (7 CFR 273.14(e)(1), (2); RICR 1.7(D)(3)(b), (c)).
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.determinations import Determination
from app.models.notices import NoticeDelivery
from app.notices.snap import RHODE_ISLAND
from app.rules.programs.snap.benefit import LateOnDay30
from app.schemas.notice import MISSED_INTERVIEW
from app.services.determinations import conclusions
from app.services.snap_clock import DECIDED, INTERVIEW, Asked, Clock, SnapClock, key, missing
from app.services.snap_interviews import interviews, last_held, missed
from app.services.snap_open_facts import ABOUT_HOUSEHOLD, REQUESTS
from app.services.snap_records import Record, SnapRecords


def late_on_day_30(
    session: Session, application: Application, people: list[uuid.UUID]
) -> list[LateOnDay30]:
    """What the household was asked for in writing, was due before day 30, and had not given
    by then, if that is why the application waited past day 30 (#132). Then it is not
    entitled to the month of application (7 CFR 273.2(h)(2)(ii); RICR 1.3.8(C)(1)(b), (d)).

    Nothing when it is decided by day 30, or was. Nothing when the last decision by day 30
    could have gone on without what was missing: the delay was then the agency's. And only
    what the records show came after day 30, or has not come: where that is not clear, such
    as for something another source contradicts, the delay is the agency's too."""
    clock = SnapClock(session).clock(application)
    return _late_by(session, application, people, clock, clock.decide_by)


def late_after_period(
    session: Session, application: Application, people: list[uuid.UUID], ends: date
) -> list[LateOnDay30]:
    """For a recertification filed in time, the required actions the household had not taken by
    ``ends``, the last day of the period it renews, when that is why it was not decided by
    then (#45). The household's delay is found as for day 30: asked in writing with its days
    to answer over by then, or told of an interview it missed, and nothing unclear. Then its
    new period's first month is paid from the day it took them (7 CFR 273.14(e)(2); RICR
    1.7(D)(3)(c)); otherwise it is the agency's delay and paid in full (273.14(e)(1))."""
    clock = SnapClock(session).clock(application)
    return _late_by(session, application, people, clock, ends)


def _late_by(
    session: Session,
    application: Application,
    people: list[uuid.UUID],
    clock: Clock,
    day_30: date,
) -> list[LateOnDay30]:
    """What was asked for, due before ``day_30``, and not given by then, when that was the
    household's delay: ``late_on_day_30`` and ``late_after_period``."""
    if clock.today <= day_30:
        return []
    by_then = [r for r in clock.rows if isinstance(r, Determination) and _day(r) <= day_30]
    if not by_then or by_then[-1].outcome in DECIDED:
        return []
    _, within, _ = SnapClock(session).days(application.application_date)
    late = _interview(session, application, by_then, day_30, within)
    if _without_it(by_then[-1]):
        return late
    open_then = {key(f) for f in missing(by_then[-1])}
    asked = [a for a in clock.asked if a.due_on < day_30]
    firsts: dict[tuple[str, str | None], tuple[Asked, dict[str, Any]]] = {}
    for a in asked:  # the first request for each
        for f in a.facts:
            if key(f) in open_then:
                firsts.setdefault(key(f), (a, f))
    if not firsts:
        return late
    records = SnapRecords(session, application, people).on()
    for a, f in firsts.values():
        came, settled = _came(f, records)
        if settled and (came is None or came <= day_30):
            continue  # in time, or nobody can say that it wasn't
        fact_id = uuid.UUID(f["fact_id"]) if f.get("fact_id") else None
        late.append(
            LateOnDay30(
                fact=f["fact"],
                person=f["person"],
                fact_id=fact_id,
                asked_on=a.given_on,
                due_on=a.due_on,
                given_on=came if settled else None,
            )
        )
    return late


def _interview(
    session: Session,
    application: Application,
    by_then: list[Determination],
    day_30: date,
    within: int,
) -> list[LateOnDay30]:
    """The interview the household missed and had not made up by day 30, when that was its delay
    (#45): it was told that it missed it and that rescheduling was its to do, the ``within`` days
    it had to get in touch were over before day 30, as for a request in writing, and it did not
    get in touch by day 30 (273.2(h)(1)(i)(D); RICR 1.3.8(B)(1)(c)(2), (d))."""
    owed = [f for f in conclusions(by_then[-1]).get("facts_needed", []) if f["fact"] == INTERVIEW]
    if not owed:
        return []
    said = interviews(session, application.id)
    gone = missed(said, by=day_30)
    if last_held(said, by=day_30) is not None or gone is None or gone.contacted is not None:
        return []
    told = session.scalars(
        select(NoticeDelivery.given_on)
        .where(
            NoticeDelivery.determination_id.in_([r.id for r in by_then]),
            NoticeDelivery.kind == MISSED_INTERVIEW,
            NoticeDelivery.given_on >= gone.on,
            NoticeDelivery.given_on < day_30 - timedelta(days=within),
        )
        .order_by(NoticeDelivery.given_on)
    ).first()
    if told is None:
        return []
    after = [s.on for s in said if s.outcome == "held" and s.on > day_30]
    return [
        LateOnDay30(
            fact=INTERVIEW,
            person=owed[0]["person"],
            asked_on=told,
            due_on=told + timedelta(days=within),
            given_on=after[0] if after else None,
            missed_on=gone.on,
        )
    ]


def _day(row: Determination) -> date:
    """The day in Rhode Island it was decided."""
    return row.created_at.astimezone(RHODE_ISLAND).date()


def _without_it(row: Determination) -> bool:
    """Whether the household would have got something without what was not verified, so that
    it could have been decided without it by day 30 (RICR 1.4.2(D)(6)(b))."""
    found = conclusions(row)
    return bool(Decimal(str(found.get("monthly_allotment_without_unverified") or 0)))


def _came(fact: dict[str, Any], records: list[Record]) -> tuple[date | None, bool]:
    """When what was asked for came, and whether that is settled. (None, True): it came, but
    nobody can say when, so it counts as in time. (None, False): it has not come."""
    if fact.get("fact_id"):
        found = [r for r in records if str(r.id) == fact["fact_id"]]
        if not found:
            return None, True  # not a record of its own: nobody can say
        record = found[0]
        if record.discrepant or record.checking:
            return None, True  # the agency's to settle
        return (record.said.reported_on, True) if record.accepted else (None, False)
    kinds = REQUESTS.get(fact["fact"], ())
    answers = [
        r
        for r in records
        if r.kind in kinds and (r.kind in ABOUT_HOUSEHOLD or str(r.person_id) == fact["person"])
    ]
    if not answers:
        return None, False
    days = [r.said.reported_on for r in answers]
    return (None, True) if None in days else (min(d for d in days if d), True)


__all__ = ["late_after_period", "late_on_day_30"]
