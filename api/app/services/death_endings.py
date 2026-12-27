"""Ending, and restoring, Medicaid coverage at a confirmed death (#52): docs/architecture/death.md.

Recording a confirmed death decides at once, on every MSP, EAD, LTSS or MAGI application that
still gives the person coverage after the month they died in, the first month after it. The
decision fails (``medicaid.alive``: ``MEDICAID-DECEASED``), and its notice, once recorded as
given, ends the coverage from that month without a notice period (42 CFR 431.213(a);
``MedicaidChanges.change``). Retracting the death decides those months again: they pass, and
what the death ended is granted again, the way any decision that passes grants.

Nothing here decides anything itself: each application is decided by its own service, on what is
on record, as a worker deciding it would.
"""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.rules import Outcome, Program
from app.rules.programs.medicaid.death import DECEASED
from app.services.ead_applications import EadApplicationService
from app.services.ltss_applications import LtssApplicationService
from app.services.magi_applications import MagiApplicationService
from app.services.msp_applications import MspApplicationService
from app.services.person import PersonService
from app.services.snap_applications import ApplicationNotFoundError
from app.services.snap_determinations import CannotDecideError
from app.services.ssi_applications import ApplicationService

SERVICES: tuple[type[ApplicationService], ...] = (  # type: ignore[type-arg]
    MspApplicationService,
    EadApplicationService,
    LtssApplicationService,
    MagiApplicationService,
)
MEDICAID = (Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID)


@dataclass(frozen=True)
class Decided:
    """What deciding one application for the month did: the decisions recorded, or why none
    could be (``waiting``, a ``CannotDecideError`` code such as ``parameters_not_reviewed``)."""

    application_id: uuid.UUID
    month: date
    determination_ids: tuple[uuid.UUID, ...] = ()
    waiting: str | None = None


def month_after(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


class DeathEndings:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)

    def end(self, person_id: uuid.UUID, died_on: date) -> list[Decided]:
        """Decide the month after ``died_on`` on every application that gives the person
        coverage then, or later."""
        month = month_after(died_on)
        records = self.people.records_of(self.people.resolve(person_id).id)
        covering = select(Determination.application_id).join(
            EligibilitySegment, EligibilitySegment.determination_id == Determination.id
        )
        applications = self.session.scalars(
            covering.where(
                EligibilitySegment.person_id.in_(records),
                EligibilitySegment.program.in_(MEDICAID),
                func.upper_inf(EligibilitySegment.recorded_period),
                EligibilitySegment.period.overlaps(Range(month, None, bounds="[)")),
                Determination.application_id.is_not(None),
            ).distinct()
        )
        return [self._decide(a, month) for a in sorted({a for a in applications if a})]

    def restore(self, person_id: uuid.UUID) -> list[Decided]:
        """Decide again each month a decision failed for the person's death: the death was
        retracted, so each passes, or fails for what else it finds."""
        records = self.people.records_of(self.people.resolve(person_id).id)
        failed = self.session.scalars(
            select(Determination).where(
                Determination.person_id.in_(records),
                Determination.outcome == Outcome.FAIL,
                Determination.reason_codes.any(DECEASED),  # type: ignore[arg-type]
                Determination.application_id.is_not(None),
            )
        )
        months = {
            (row.application_id, date.fromisoformat(row.dates["benefit_month"]))
            for row in failed
            if row.application_id is not None
        }
        return [self._decide(a, m) for a, m in sorted(months)]

    def _decide(self, application_id: uuid.UUID, month: date) -> Decided:
        application = self.session.get(Application, application_id)
        assert application is not None  # noqa: S101 (a determination's application exists)
        for kind in SERVICES:
            if kind.PROGRAM is not application.program:
                continue
            try:
                rows, _ = kind(self.session).determine(application_id, month)
            except ApplicationNotFoundError:
                continue  # another kind of application of the same program
            except CannotDecideError as cannot:
                return Decided(application_id, month, waiting=cannot.code)
            return Decided(application_id, month, tuple(r.id for r in rows))
        return Decided(application_id, month, waiting="no_service")
