"""The records of a SNAP application's interviews (#45): held, missed, or the household getting in
touch after missing one (7 CFR 273.2(e)(3); 218-RICR-20-00-1 section 1.3.4(A)(1)).
docs/architecture/snap-determination.md#the-interview

Read by the decision, the clock and the notice of missed interview alike, so that they agree.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.facts import PersonFact
from app.services.facts import current_attributes

CODE = "snap_interview"


@dataclass(frozen=True)
class Said:
    """One record: what happened (``held``, ``missed``, ``contacted``), and on which day."""

    on: date
    outcome: str
    row: PersonFact


@dataclass(frozen=True)
class Missed:
    """The household missed its interview on ``on``, and none was held after it. ``contacted``:
    the first day it got in touch after that, if it did."""

    on: date
    contacted: date | None


def interviews(
    session: Session, application_id: uuid.UUID, known_at: datetime | None = None
) -> list[Said]:
    """Every record of the application's interviews, as known at ``known_at`` (now by default),
    in the order of their days and then of their recording."""
    known = (
        PersonFact.recorded_period.contains(known_at)
        if known_at
        else (func.upper_inf(PersonFact.recorded_period))
    )
    applicant = (
        select(Application.applicant_person_id)
        .where(Application.id == application_id)
        .scalar_subquery()
    )
    rows = session.scalars(
        select(PersonFact).where(
            # An interview is always recorded about the applicant; saying so lets the index on
            # the person find it, instead of reading every household's interviews.
            PersonFact.person_id == applicant,
            PersonFact.fact_type_code == CODE,
            PersonFact.attributes["application_id"].astext == str(application_id),
            known,
        )
    ).all()
    said = [
        Said(date.fromisoformat(a["on"]), a["outcome"], row)
        for row in rows
        for a in (current_attributes(row),)
    ]
    return sorted(said, key=lambda s: (s.on, s.row.recorded_period.lower))


def last_held(said: list[Said], by: date | None = None) -> Said | None:
    """The latest interview held, by ``by`` if given."""
    held = [s for s in said if s.outcome == "held" and (by is None or s.on <= by)]
    return held[-1] if held else None


def missed(said: list[Said], by: date | None = None) -> Missed | None:
    """The latest interview missed with none held after it, by ``by`` if given, and when the
    household got in touch after missing it."""
    known = [s for s in said if by is None or s.on <= by]
    held = last_held(known)
    after = [s for s in known if held is None or s.on > held.on]
    gone = [s for s in after if s.outcome == "missed"]
    if not gone:
        return None
    last = gone[-1]
    contacts = [s.on for s in after if s.outcome == "contacted" and s.on >= last.on]
    return Missed(last.on, contacts[0] if contacts else None)


__all__ = ["CODE", "Missed", "Said", "interviews", "last_held", "missed"]
