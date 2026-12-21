"""Continuity across renewals (#45, ADR 0008): docs/adr/0008-case-continuity.md.

Each program's own service opens or reuses a case; there is no single chokepoint every program
passes through, since not every program grants eligibility the same way (SNAP has no
``EligibilitySegment`` at all). This module only holds what every program's opening needs in
common: find the case a prior application already opened for a person, or open a new one, and
keep ``renewal_due_date`` in step with the latest determination.

``application_case`` links a filing to the case it continues, one row per person: an application
with several applying people (MSP, EAD, LTSS) can continue a different case for each.
"""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.models.application import Application
from app.models.case import ApplicationCase, Case, CaseStatus
from app.rules import Program
from app.services.audit import audit_rows
from app.services.person import PersonService


class CaseService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)

    def of_application(self, application_id: uuid.UUID, person_id: uuid.UUID) -> Case | None:
        """The case this application continues for this person, if any. Found under any record
        that has since merged into ``person_id``, since a case opened before a merge is stored
        under the record as it was then (#182's ``records_of`` pattern)."""
        link = self.session.scalars(
            select(ApplicationCase).where(
                ApplicationCase.application_id == application_id,
                ApplicationCase.person_id.in_(self.people.records_of(person_id)),
            )
        ).first()
        return self.session.get(Case, link.case_id) if link else None

    def open_for(self, person_id: uuid.UUID, program: Program) -> Case | None:
        """The person's open case of this program, if any, under any record that has since
        merged into ``person_id``. For a program that can find its own continuing case by person
        and program alone, without scanning prior applications (MSP, EAD and LTSS already have
        ``EligibilitySegment`` history to key off; SNAP does not, and finds the prior application
        itself — see ``continue_or_open``)."""
        return self.session.scalars(
            select(Case).where(
                Case.case_head_person_id.in_(self.people.records_of(person_id)),
                Case.program == program,
                Case.status == CaseStatus.OPEN,
            )
        ).first()

    def continue_or_open(
        self,
        *,
        program: Program,
        application: Application,
        person_id: uuid.UUID,
        continues_application_id: uuid.UUID | None = None,
        existing_case: Case | None = None,
        renewal_due_date: date | None,
    ) -> Case:
        """Record that ``application`` passed for ``person_id``, for a case of ``program``.

        ``continues_application_id``: the prior application this one recertifies or renews, if
        the caller found one by scanning applications; its case for this person is reused.
        ``existing_case``: the same, when the caller already has the case itself (by person and
        program, say). Neither opens a new case, with ``application`` as
        ``opened_from_application_id``. Either way, an ``application_case`` row links
        ``application`` to the case for ``person_id``, so a later filing can find it too."""
        case = existing_case
        if case is None and continues_application_id is not None:
            case = self.of_application(continues_application_id, person_id)
        if case is None:
            case = Case(
                program=program,
                case_head_person_id=person_id,
                opened_from_application_id=application.id,
                renewal_due_date=renewal_due_date,
                status=CaseStatus.OPEN,
                created_by=current_context().actor_id,
            )
            self.session.add(case)
            self.session.flush()
            audit_rows(self.session, AuditAction.CREATE, [case])
        elif case.renewal_due_date != renewal_due_date:
            case.renewal_due_date = renewal_due_date
            self.session.flush()
            audit_rows(self.session, AuditAction.UPDATE, [case])
        if self.of_application(application.id, person_id) is None:
            link = ApplicationCase(
                application_id=application.id,
                person_id=person_id,
                case_id=case.id,
                created_by=current_context().actor_id,
            )
            self.session.add(link)
            self.session.flush()
            audit_rows(self.session, AuditAction.CREATE, [link])
        return case

    def due_for_renewal(self, program: Program, on: date) -> list[Case]:
        """Open cases of ``program`` whose renewal is due on or before ``on`` (#48's task queue)."""
        return list(
            self.session.scalars(
                select(Case).where(
                    Case.program == program,
                    Case.status == CaseStatus.OPEN,
                    Case.renewal_due_date.is_not(None),
                    Case.renewal_due_date <= on,
                )
            ).all()
        )

    def applications(self, application_id: uuid.UUID, person_id: uuid.UUID) -> set[uuid.UUID]:
        """``application_id`` and every application on the same case for this person: the
        filings whose coverage a decision on it continues at renewal."""
        case = self.of_application(application_id, person_id)
        if case is None:
            return {application_id}
        linked = self.session.scalars(
            select(ApplicationCase.application_id).where(
                ApplicationCase.case_id == case.id,
                ApplicationCase.person_id.in_(self.people.records_of(person_id)),
            )
        )
        return {application_id, *linked}

    def latest_application(self, case_id: uuid.UUID, person_id: uuid.UUID) -> uuid.UUID | None:
        """The most recently linked application for this person on this case (#45): the one to
        redecide for a renewal, ex parte, from whatever evidence is on record now — nothing about
        deciding it is case-specific, so there is no separate renewal rule or entry point."""
        link = self.session.scalars(
            select(ApplicationCase)
            .where(
                ApplicationCase.case_id == case_id,
                ApplicationCase.person_id.in_(self.people.records_of(person_id)),
            )
            .order_by(ApplicationCase.created_at.desc())
        ).first()
        return link.application_id if link else None
