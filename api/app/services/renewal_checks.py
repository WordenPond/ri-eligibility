"""The electronic checks that were made to renew someone's Medicaid (#365):
docs/architecture/renewal.md#when-a-renewal-is-initiated.

A renewal is initiated when the agency "first begins the ex parte process, which is typically when
a state begins to check reliable data sources" (CMS, Eligibility Processing Data Report
Specifications, version 5, metric 4; 42 CFR 435.916(a)(2)): by its first electronic check or its
first decision, whichever comes first (decision of 2026-12-24). Decisions are on record with their
month. What a check found is not: it is kept beside what the person reported, for any program. So
each check that asks about the month that renews a period is recorded here too, as the fact
``renewal_check`` about each person whose period it renews. It says that a source was asked, never
what it found, and decides nothing.
"""

import uuid
from collections.abc import Iterable
from datetime import date
from typing import Literal

from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts.types import RENEWAL_CHECK
from app.models.application import Application
from app.models.facts import PersonFact
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.medicaid_renewals import RenewalReader


class RenewalChecks:
    def __init__(self, session: Session) -> None:
        self.facts = PersonFactService(session)
        self.renewals = RenewalReader(session)

    def record(
        self,
        application: Application,
        people: Iterable[uuid.UUID],
        month: date | None,
        data: Literal["income", "assets", "status"],
        today: date,
    ) -> list[PersonFact]:
        """Record that a source was asked about ``application`` for ``month`` (by default the
        month of application, as when deciding), for each of ``people`` whose period that month
        renews. Someone nobody could ask about, for want of a Social Security number, is renewed
        on what was found about the others, so theirs began too. Any other month records
        nothing."""
        month = month or application.application_date.replace(day=1)
        said = {
            "application_id": str(application.id),
            "month": month.isoformat(),
            "data": data,
            "asked_on": today.isoformat(),
        }
        worker = Provenance(source=EvidenceSource.CASEWORKER, reported_on=today)
        return [
            self.facts.record(person, RENEWAL_CHECK, said, worker, today)
            for person in people
            if self.renewals.renewed(application.id, person, application.program, month)
        ]
