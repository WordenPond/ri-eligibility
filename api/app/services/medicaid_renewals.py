"""What a decision on an MSP, EAD, LTSS or MAGI application knows about a renewal (#45):
docs/architecture/renewal.md.

A month renews a period when a period of the same person and program ends as it begins, granted
on the application decided or on another of the same case, and ended with its term, not by a
decision that cut it short. A month before the application (retroactive coverage) is a period of its
own, which nothing renews (``renews``). For a month that renews one, the rule
(``medicaid.renewal_response``) is told when the renewal form for it was given: the notices of kind
``renewal`` recorded as given for decisions of that month on the application.

A renewal that failed for want of the form ends the coverage, and the form can still be sent
within 90 days after (42 CFR 435.916(a)(3)(iii)): deciding the month again then is a
reconsideration (``ended_unanswered``, ``recorded_between``).

Until the renewal is decided, the coverage goes on (42 CFR 435.930(b), ``goes_on``): worked out
whenever it is read, never stored (decision of 2026-12-21).
"""

import uuid
from datetime import date, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.facts.types import DEADLINE_DELAY, INFORMATION_REQUEST, RENEWAL_CHECK
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.notices import NoticeDelivery
from app.rules import Outcome, Program
from app.rules.programs.medicaid.renewal import NOT_ANSWERED, RenewalFacts
from app.services.cases import CaseService
from app.services.determinations import DeterminationService

RENEWAL = "renewal"  # the kind of notice that is the renewal form
RHODE_ISLAND_TZ = "America/New_York"
OWN = (RENEWAL_CHECK, DEADLINE_DELAY, INFORMATION_REQUEST)  # facts about the agency's own work


def renews(granted: Determination, month: date) -> bool:
    """Whether ``month`` can renew a period that ``granted`` gave and that ends as it begins: not
    when that is the month of its application or an earlier one. Then the period was retroactive,
    and ``month`` is decided for the first time."""
    applied = granted.dates["application_date"]
    return applied is None or month > date.fromisoformat(applied).replace(day=1)


class RenewalReader:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.determinations = DeterminationService(session)
        self.cases = CaseService(session)

    def renewed(
        self, application_id: uuid.UUID, person_id: uuid.UUID, program: Program, month: date
    ) -> EligibilitySegment | None:
        """The period on record now that ``month`` renews for the person, if any."""
        linked = self.cases.applications(application_id, person_id)
        day_before = Range(month - timedelta(days=1), month, bounds="[)")
        for segment in self.determinations.current(person_id, program, day_before):
            if segment.period.upper != month or segment.ended_by_determination_id is not None:
                continue
            granted = self.determinations.get(segment.determination_id)
            if granted.application_id in linked and renews(granted, month):
                return segment
        return None

    def facts(
        self, application_id: uuid.UUID, people: list[uuid.UUID], program: Program, month: date
    ) -> dict[str, RenewalFacts] | None:
        """The renewal of each person whose ``month`` renews a period, by person id; None when
        nobody's does, so that a decision of any other month has no renewal at all."""
        found = {
            str(person): RenewalFacts(
                period_end=month, forms=self.forms_given(application_id, person, month)
            )
            for person in people
            if self.renewed(application_id, person, program, month) is not None
        }
        return found or None

    def goes_on(self, segment: EligibilitySegment, today: date) -> bool:
        """Whether Medicaid coverage on record that ended by its own term, on or before
        ``today``, goes on because its renewal is not decided: the agency must "continue to
        furnish Medicaid regularly to all eligible individuals until they are found to be
        ineligible" (42 CFR 435.930(b)). Decided means a later period granted from the day it
        ended, or a decision of that month on the same case that fails and whose notice the
        household was given (42 CFR 431.211). A renewal nobody has started goes on too, the
        reading that favors the person (decision of 2026-12-21)."""
        end = segment.period.upper
        if segment.program in (Program.SNAP, Program.COMMON) or end is None or end > today:
            return False
        if segment.ended_by_determination_id is not None:
            return False  # a decision cut it short, with its own notice
        people = self.cases.people.records_of(segment.person_id)
        on = Range(end, end + timedelta(days=1), bounds="[)")
        if any(self.determinations.current(p, segment.program, on) for p in people):
            return False  # granted again from that day
        granted = self.determinations.get(segment.determination_id)
        if not renews(granted, end):
            return False  # a month before the application: its own period, with no renewal
        application = granted.application_id
        if application is None:
            return True
        linked = self.cases.applications(application, segment.person_id)
        failed = self.session.scalar(
            select(
                exists().where(
                    Determination.application_id.in_(linked),
                    Determination.person_id.in_(people),
                    Determination.program == segment.program,
                    Determination.outcome == Outcome.FAIL,
                    Determination.dates["benefit_month"].astext == end.isoformat(),
                    exists().where(
                        NoticeDelivery.determination_id == Determination.id,
                        NoticeDelivery.representative_lineage_id.is_(None),
                    ),
                )
            )
        )
        return not failed

    def ended_unanswered(
        self, application_id: uuid.UUID, person_id: uuid.UUID, month: date
    ) -> date | None:
        """The first day without coverage, when the renewal of ``month`` failed for the person on
        this application because the form or what it asked for was not sent, that is still its
        latest decision of the month, and the household was given its notice: the day the notice
        took effect. None otherwise: a termination whose notice was not given has ended nothing
        (42 CFR 431.211)."""
        latest = self.session.scalars(
            select(Determination)
            .where(
                Determination.application_id == application_id,
                Determination.person_id == person_id,
                Determination.dates["benefit_month"].astext == month.isoformat(),
            )
            .order_by(Determination.created_at.desc(), Determination.id.desc())
            .limit(1)
        ).first()
        if latest is None or latest.outcome is not Outcome.FAIL:
            return None
        if NOT_ANSWERED not in latest.reason_codes:
            return None
        ended = self.session.scalars(
            select(NoticeDelivery.effective_on)
            .where(
                NoticeDelivery.determination_id == latest.id,
                NoticeDelivery.representative_lineage_id.is_(None),
                NoticeDelivery.effective_on.is_not(None),
            )
            .order_by(NoticeDelivery.given_on)
            .limit(1)
        ).first()
        return ended

    def recorded_between(self, people: list[uuid.UUID], first: date, last: date) -> bool:
        """Whether anything about any of ``people`` was recorded, or said to have been reported,
        from ``first`` to ``last``, days in Rhode Island: a sign that what a renewal form asks
        for came by then. Federal tax information is left out, and so are that the agency asked a
        source in order to renew them, why it was late and what it asked for: none is ever something
        sent."""
        for mapper in Base.registry.mappers:
            model = mapper.class_
            if not issubclass(model, EvidenceBase) or "person_id" not in mapper.columns:
                continue
            if model.__table__.schema == "fti":
                continue
            columns = mapper.columns
            recorded = func.lower(columns["recorded_period"])
            day = func.date(func.timezone(RHODE_ISLAND_TZ, recorded))
            found = select(
                exists().where(
                    columns["person_id"].in_(people),
                    day.between(first, last) | columns["reported_on"].between(first, last),
                    *([columns["fact_type_code"].not_in(OWN)] if model is PersonFact else []),
                )
            )
            if self.session.scalar(found):
                return True
        return False

    def forms_given(
        self, application_id: uuid.UUID, person_id: uuid.UUID, month: date
    ) -> list[date]:
        """The days a renewal form for ``month`` was given to the person, the earliest first."""
        given = self.session.scalars(
            select(NoticeDelivery.given_on)
            .join(Determination, Determination.id == NoticeDelivery.determination_id)
            .where(
                Determination.application_id == application_id,
                Determination.person_id == person_id,
                Determination.dates["benefit_month"].astext == month.isoformat(),
                NoticeDelivery.kind == RENEWAL,
            )
            .order_by(NoticeDelivery.given_on)
        )
        return list(given)


__all__ = ["RENEWAL", "RenewalReader"]
