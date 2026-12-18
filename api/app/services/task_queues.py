"""What is waiting on a worker (#48): applications to decide, notices to give and changes to
decide. docs/architecture/task-queues.md.

Nothing is stored for the queues: each is worked out from the applications, determinations,
notices given and evidence on record, so it can't disagree with them.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, cast

from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.models.application import Application, ApplicationPerson, SnapJoined
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import ResourceOwnership, ResourceValuation
from app.models.household import Relationship
from app.models.notices import NoticeDelivery
from app.models.person import NameUse, PersonName
from app.notices.medicaid import PROGRAMS
from app.params import ParameterError
from app.rules import Outcome, Program
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.person_case import ApplicationKind
from app.schemas.task_queues import ChangeTaskOut, DecideTaskOut, NoticeTaskOut, TasksOut
from app.services.ead_applications import EadApplicationService
from app.services.ltss_applications import LtssApplicationService
from app.services.msp_applications import MspApplicationService
from app.services.person import PersonService
from app.services.snap_changes import SnapChanges
from app.services.snap_clock import SnapClock
from app.services.ssi_applications import Shown, SsiApplicationService

DECIDED = (Outcome.PASS, Outcome.FAIL)
# The rule that decides each kind of application with a worker's pages, and so has its notice.
# MAGI has a notice but no worker's pages yet (#48), so no queue lists it.
RULES: dict[str, ApplicationKind] = {
    snap_eligibility.id: "snap",
    **{rule: kind for rule, kind in PROGRAMS.items() if kind != "magi"},  # type: ignore[misc]
}
# Records that say nothing about a person's circumstances: a query of the clearinghouse.
NOT_A_CHANGE = frozenset({"nac_query"})


def _ssi(session: Session) -> dict[ApplicationKind, SsiApplicationService[Any, Any]]:
    return {
        "msp": MspApplicationService(session),
        "ead": EadApplicationService(session),
        "ltss": LtssApplicationService(session),
    }


def _month(row: Determination) -> date | None:
    found = row.dates.get("benefit_month") or row.dates.get("service_month")
    return date.fromisoformat(found) if found else None


def _evidence_models() -> list[Any]:
    """Every kind of evidence kept about a person, outside the schema of federal tax
    information."""
    found = []
    for mapper in Base.registry.mappers:
        model = mapper.class_
        if (
            issubclass(model, EvidenceBase)
            and hasattr(model, "person_id")
            and model.__table__.schema is None
            and model.__module__.startswith("app.")  # never a scratch table of a test
        ):
            found.append(model)
    return sorted(found, key=lambda m: m.__tablename__)


@dataclass
class _Read:
    rows: list[Base]
    people: set[uuid.UUID]


class TaskQueues:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.ssi = _ssi(session)

    def read(self) -> Shown[TasksOut]:
        read = _Read(rows=[], people=set())
        to_decide = self._to_decide(read)
        notices = self._notices(read)
        changes = self._changes(read)
        names = self._names(read.people)
        read.rows.extend(names.values())

        def named[T: BaseModel](tasks: list[T]) -> list[T]:
            def one(task: T) -> T:
                n = names.get(task.person_id)  # type: ignore[attr-defined]
                given = {"given_name": n.given_name, "family_name": n.family_name} if n else {}
                return task.model_copy(update=given)

            return [one(t) for t in tasks]

        out = TasksOut(to_decide=named(to_decide), notices=named(notices), changes=named(changes))
        return Shown(out, read.rows)

    # -- applications to decide ----------------------------------------------------------------

    def _to_decide(self, read: _Read) -> list[DecideTaskOut]:
        """Applications not approved or denied yet, the oldest first. For SNAP, whom it waits on
        and the days that count (snap-clock.md)."""
        found: list[DecideTaskOut] = []
        clock = SnapClock(self.session)
        snap = self.session.scalars(
            select(Application).where(Application.program == Program.SNAP)
        ).all()
        for application in snap:
            try:
                timed = clock.clock(application)
            except ParameterError:
                timed = None  # the days to decide are not on record: say nothing of them
            if timed is not None and timed.decided:
                continue
            if timed is None and self._snap_decided(application):
                continue
            read.rows.append(application)
            if timed is not None:
                read.rows.extend(timed.rows)
            found.append(
                DecideTaskOut(
                    application_id=application.id,
                    kind="snap",
                    application_date=application.application_date,
                    person_id=application.applicant_person_id,
                    waiting_on=timed.waiting_on if timed else None,
                    decide_by=timed.decide_by if timed else None,
                    may_deny_from=timed.may_deny_from if timed else None,
                    still_missing=len(timed.still_missing) if timed else None,
                )
            )
        for kind, service in self.ssi.items():
            for application in service.undecided():
                read.rows.append(application)
                found.append(
                    DecideTaskOut(
                        application_id=application.id,
                        kind=kind,
                        application_date=application.application_date,
                        person_id=application.applicant_person_id,
                        waiting_on=None,
                        decide_by=None,
                        may_deny_from=None,
                        still_missing=None,
                    )
                )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.application_date, str(t.application_id)))

    def _snap_decided(self, application: Application) -> bool:
        return (
            self.session.scalar(
                select(Determination.id)
                .where(
                    Determination.application_id == application.id,
                    Determination.rule_id == snap_eligibility.id,
                    Determination.outcome.in_(DECIDED),
                )
                .limit(1)
            )
            is not None
        )

    # -- notices to give -----------------------------------------------------------------------

    def _notices(self, read: _Read) -> list[NoticeTaskOut]:
        """The latest decision for each application, person and month that has a notice, when
        no notice of it is recorded as given. A reduction or an end takes effect only then."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.rule_id.in_(list(RULES)),
                Determination.application_id.is_not(None),
                Determination.fti.is_(False),
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        ).all()
        latest: dict[tuple[Any, ...], Determination] = {}
        for row in rows:
            latest.setdefault((row.application_id, row.person_id, row.rule_id, _month(row)), row)
        given = set(
            self.session.scalars(
                select(NoticeDelivery.determination_id).where(
                    NoticeDelivery.determination_id.in_([r.id for r in latest.values()])
                )
            )
        )
        changes = SnapChanges(self.session)
        found: list[NoticeTaskOut] = []
        for row in latest.values():
            if row.id in given:
                continue
            kind = RULES[row.rule_id]
            # Only an application not decided yet has a notice of what is missing (snap-clock.md).
            if row.outcome not in DECIDED and (kind != "snap" or changes.decided_before(row)):
                continue
            read.rows.append(row)
            found.append(
                NoticeTaskOut(
                    determination_id=row.id,
                    application_id=cast(uuid.UUID, row.application_id),
                    kind=kind,
                    person_id=row.person_id,
                    month=_month(row),
                    outcome=row.outcome,
                    decided_at=row.created_at,
                    demo=row.demo,
                )
            )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.decided_at, str(t.determination_id)))

    # -- changes to decide ---------------------------------------------------------------------

    def _changes(self, read: _Read) -> list[ChangeTaskOut]:
        """Applications approved by their latest decision, about whose people something was
        recorded, corrected or ended since that decision read the evidence."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.rule_id.in_(list(RULES)),
                Determination.application_id.is_not(None),
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        ).all()
        latest: dict[uuid.UUID, Determination] = {}
        for row in rows:
            latest.setdefault(cast(uuid.UUID, row.application_id), row)
        found: list[ChangeTaskOut] = []
        for application_id, row in latest.items():
            if row.outcome is not Outcome.PASS:
                continue
            people = self._people(application_id)
            changed = list(self._changed_since(people, row.evidence_as_of))
            if not changed:
                continue
            application = self.session.get(Application, application_id)
            assert application is not None  # noqa: S101 (a determination names one on record)
            read.rows.extend([application, row, *changed])
            found.append(
                ChangeTaskOut(
                    application_id=application_id,
                    kind=RULES[row.rule_id],
                    person_id=application.applicant_person_id,
                    determination_id=row.id,
                    decided_at=row.created_at,
                    changed_at=max(_when(c, row.evidence_as_of) for c in changed),
                    changes=len({c.fact_id for c in changed}),  # records, not versions
                )
            )
        read.people.update(t.person_id for t in found)
        return sorted(found, key=lambda t: (t.changed_at, str(t.application_id)))

    def _people(self, application_id: uuid.UUID) -> list[uuid.UUID]:
        listed = select(ApplicationPerson.person_id).where(
            ApplicationPerson.application_id == application_id
        )
        joined = select(SnapJoined.person_id).where(SnapJoined.application_id == application_id)
        return list(self.session.scalars(listed.union(joined)))

    def _changed_since(
        self, people: Sequence[uuid.UUID], since: datetime
    ) -> Iterable[EvidenceBase]:
        """Rows about these people recorded, or closed, after ``since``."""

        def after(model: Any) -> ColumnElement[bool]:
            period = model.recorded_period
            return or_(func.lower(period) > since, func.upper(period) > since)

        for model in _evidence_models():
            where = [model.person_id.in_(people), after(model)]
            if model is PersonFact:
                where.append(PersonFact.fact_type_code.not_in(list(NOT_A_CHANGE)))
            yield from self.session.scalars(select(model).where(*where))
        either = or_(Relationship.from_person_id.in_(people), Relationship.to_person_id.in_(people))
        yield from self.session.scalars(select(Relationship).where(either, after(Relationship)))
        owned = select(ResourceOwnership.resource_id).where(ResourceOwnership.person_id.in_(people))
        yield from self.session.scalars(
            select(ResourceValuation).where(
                ResourceValuation.resource_id.in_(owned), after(ResourceValuation)
            )
        )

    def _names(self, people: set[uuid.UUID]) -> dict[uuid.UUID, PersonName]:
        if not people:
            return {}
        return {
            n.person_id: n
            for n in PersonService(self.session).names.as_of(
                SnapClock(self.session).today(),
                where=(PersonName.person_id.in_(people),),
                name_use=NameUse.LEGAL,
            )
        }


def _when(row: Any, since: datetime) -> datetime:
    """When a row changed what was on record after ``since``: recorded, or else closed."""
    period = row.recorded_period
    if period.lower is not None and period.lower > since:
        return cast(datetime, period.lower)
    return cast(datetime, period.upper)
