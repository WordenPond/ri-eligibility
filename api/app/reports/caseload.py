"""Caseload and performance by program (#332): how much came in, how long it took, what was
decided, and whether renewals were decided in time. docs/architecture/reports.md.

These are the project's own plain measures, for supervisors. They are no federal form's: a form's
definitions differ, and are in its own module.
"""

from datetime import date, datetime

from sqlalchemy.orm import Session

from app.reports.figures import header, middle, share
from app.reports.reasons import procedural
from app.reports.records import KINDS, Records, within
from app.schemas.reports import CaseloadOut, ProgramOut, RenewalsOut, ReportedProgram


def caseload(session: Session, since: date, until: date, as_of: datetime) -> CaseloadOut:
    records = Records(session, as_of)
    return CaseloadOut(
        **header("caseload", records, since, until),
        programs=[_program(records, kind, since, until) for kind in KINDS],
    )


def _program(records: Records, kind: ReportedProgram, since: date, until: date) -> ProgramOut:
    decided = [
        d for d in within(records.at_application, since, until) if d.application.kind == kind
    ]
    denied = [d for d in decided if not d.passed]
    to_notice = [
        (records.notices[d.id] - d.decided_on).days for d in decided if d.id in records.notices
    ]
    return ProgramOut(
        program=kind,
        unit="household" if kind == "snap" else "individual",
        applications_filed=sum(
            a.kind == kind and since <= a.filed_on <= until for a in records.applications.values()
        ),
        applications_waiting=sum(a.kind == kind for a in records.waiting(until)),
        decided=len(decided),
        approved=len(decided) - len(denied),
        denied=len(denied),
        denied_procedural=sum(procedural(d.reason_codes) for d in denied),
        approval_rate=share(len(decided) - len(denied), len(decided)),
        days_to_decide_median=middle([d.days for d in decided]),
        days_to_decide_longest=max((d.days for d in decided), default=None),
        notices_given=len(to_notice),
        days_to_notice_median=middle(to_notice),
        renewals=_renewals(records, kind, since, until),
    )


def _renewals(records: Records, kind: ReportedProgram, since: date, until: date) -> RenewalsOut:
    dues = [d for d in records.dues if d.kind == kind and since <= d.last_day <= until]
    made = [(due, due.decision) for due in dues if due.decision is not None]
    in_time = [decision for due, decision in made if decision.decided_on <= due.last_day]
    renewed = sum(d.passed for d in in_time)
    return RenewalsOut(
        due=len(dues),
        renewed_in_time=renewed,
        ended_in_time=len(in_time) - renewed,
        decided_late=len(made) - len(in_time),
        not_decided=len(dues) - len(made),
        in_time_rate=share(len(in_time), len(dues)),
    )
