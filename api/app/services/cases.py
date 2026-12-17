"""Continuity across renewals (#45, ADR 0008): docs/adr/0008-case-continuity.md.

Each program's own service opens or reuses a case; there is no single chokepoint every program
passes through, since not every program grants eligibility the same way (SNAP has no
``EligibilitySegment`` at all). This module only holds what every program's opening needs in
common: find the case a prior application already opened, or open a new one, and keep
``renewal_due_date`` in step with the latest determination.
"""

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.models.application import Application
from app.models.case import Case, CaseStatus
from app.rules import Program
from app.services.audit import audit_rows


class CaseService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def of_application(self, application_id: uuid.UUID) -> Case | None:
        """The case this application continues, if any."""
        application = self.session.get(Application, application_id)
        if application is None or application.continues_case_id is None:
            return None
        return self.session.get(Case, application.continues_case_id)

    def continue_or_open(
        self,
        *,
        program: Program,
        application: Application,
        continues_application_id: uuid.UUID | None,
        case_head_person_id: uuid.UUID,
        renewal_due_date: date | None,
    ) -> Case:
        """Record that ``application`` passed, for a case of ``program``.

        ``continues_application_id``: the prior application this one recertifies or renews, if
        the caller found one; its case is reused and ``renewal_due_date`` is updated on it. None
        opens a new case, with ``application`` as ``opened_from_application_id``. Either way
        ``application.continues_case_id`` is set, so a later filing can find this case too."""
        case = None
        if continues_application_id is not None:
            prior = self.session.get(Application, continues_application_id)
            if prior is not None and prior.continues_case_id is not None:
                case = self.session.get(Case, prior.continues_case_id)
        if case is None:
            case = Case(
                program=program,
                case_head_person_id=case_head_person_id,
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
        if application.continues_case_id != case.id:
            application.continues_case_id = case.id
            self.session.flush()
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
