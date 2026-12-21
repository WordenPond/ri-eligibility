"""What a decision on an MSP, EAD, LTSS or MAGI application knows about a renewal (#45):
docs/architecture/renewal.md.

A month renews a period when a period of the same person and program ends as it begins, granted
on the application decided or on another of the same case, and ended with its term, not by a
decision that cut it short. For such a month the rule (``medicaid.renewal_response``) is told when
the renewal form for it was given: the notices of kind ``renewal`` recorded as given for decisions
of that month on the application.
"""

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.models.determinations import Determination, EligibilitySegment
from app.models.notices import NoticeDelivery
from app.rules import Program
from app.rules.programs.medicaid.renewal import RenewalFacts
from app.services.cases import CaseService
from app.services.determinations import DeterminationService

RENEWAL = "renewal"  # the kind of notice that is the renewal form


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
            if self.determinations.get(segment.determination_id).application_id in linked:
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
