"""Which cases still have a renewal ahead of them (#45, #48): docs/architecture/case.md.

``Case.renewal_due_date`` is a cache that says when the period last granted ends. Nothing takes it
back when coverage ends sooner, at a death or a termination, or when the renewal was decided and the
person was told. So whatever shows a renewal asks here first, from what is on record now.
"""

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.models.case import Case
from app.rules import Program
from app.rules.programs.snap.eligibility import snap_eligibility
from app.services.cases import CaseService
from app.services.medicaid_renewals import RenewalReader
from app.services.snap_changes import SnapChanges


class RenewalsDue:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.cases = CaseService(session)
        self.renewals = RenewalReader(session)
        self.snap = SnapChanges(session)

    def last_day(self, case: Case, today: date) -> date | None:
        """The last day of the period that ``case`` has to renew, or None when there is none to
        renew. For Medicaid it can be over: the renewal is due until it is decided (42 CFR
        435.930(b)). A SNAP household applies again itself, and after its period ends that is a
        new application (218-RICR-20-00-1 section 1.7(A)(2)), so nothing is left to renew."""
        due = case.renewal_due_date
        if due is None:
            return None
        if case.program is Program.SNAP:
            return self._snap(case, due, today)
        # The date of a Medicaid case is the first day after its period.
        last = due - timedelta(days=1)
        for person in self.cases.people.records_of(case.case_head_person_id):
            for s in self.renewals.determinations.current(
                person, case.program, Range(last, None, bounds="[)")
            ):
                # As it will be once the period is over: not cut short, not decided already.
                if s.period.upper and self.renewals.goes_on(s, max(today, s.period.upper)):
                    return last
        return None

    def _snap(self, case: Case, due: date, today: date) -> date | None:
        application = self.cases.latest_application(case.id, case.case_head_person_id)
        if application is None or due < today:
            return None
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        # A case is never opened by a decision in DEMO MODE.
        return self.snap.certified(application, snap_eligibility.id, False, due, now)
