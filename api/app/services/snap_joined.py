"""Someone who joined a SNAP household after it applied: born, or moved in (#182).

The application stays what was filed. ``snap_joined`` says who joined, from when, and when it was
reported. What is true of them is evidence from that day on, recorded like everyone else's. Someone
who leaves stays on the list: living and eating together end in the evidence instead, so the
household, which is always derived, no longer has them.

Who an application is about on a day is everyone listed on it and everyone who had joined by then.
A decision for an earlier month leaves a new person out completely, so nothing about them is asked
for a time before they were there. Callers own the transaction.
"""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationPerson, SnapJoined
from app.models.person import NameUse, Person, SexAtBirth
from app.models.status import DisabilitySource, DisabilityType
from app.schemas.snap_answers import JoinedIn, JoinedOut
from app.services.audit import audit_rows
from app.services.evidence import Provenance
from app.services.person import DemographicsIn, NameIn
from app.services.snap_applications import (
    DECLINED,
    LANGUAGE_NOT_ASKED,
    EvidenceReader,
    SnapApplicationService,
)

log = get_logger(__name__)


class JoinError(ValueError):
    """What was sent can't be recorded. ``code`` and ``field`` say why and where."""

    def __init__(self, code: str, field: str, message: str) -> None:
        super().__init__(message)
        self.code, self.field = code, field


def joined(session: Session, application_id: uuid.UUID) -> list[SnapJoined]:
    """Who joined the household after it applied, in the order they joined."""
    return list(
        session.scalars(
            select(SnapJoined)
            .where(SnapJoined.application_id == application_id)
            .order_by(SnapJoined.since, SnapJoined.created_at, SnapJoined.id)
        )
    )


def people_on(
    session: Session,
    application: Application,
    listed: list[ApplicationPerson],
    day: date | None = None,
) -> list[uuid.UUID]:
    """Everyone on the application, and then everyone who had joined by ``day``. Without a day,
    everyone who ever joined."""
    later = [j.person_id for j in joined(session, application.id) if day is None or j.since <= day]
    return [*(p.person_id for p in listed), *later]


class SnapJoinService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.evidence = SnapApplicationService(session)

    def join(self, application_id: uuid.UUID, body: JoinedIn) -> SnapJoined:
        """Record that someone joined, and what the household said about them, from ``since``.

        They live with the applicant from then on, and eat with them if ``eats_together``.
        Raises ``ApplicationNotFoundError``, or ``JoinError`` when ``since`` is not after the
        application date."""
        application, listed = self.evidence.get(application_id)
        applicant, since = application.applicant_person_id, body.since
        if since <= application.application_date:
            raise JoinError(
                "change_not_after_application",
                "since",
                "They were there when the household applied. Correct the application instead",
            )
        said = Provenance(EvidenceSource.SELF_ATTESTED, reported_on=body.reported_on)
        graph = self.evidence.graph
        known_at = self.session.scalars(select(func.clock_timestamp())).one()
        if body.person_id is None:
            person_id = self._new_person(body, said)
        else:
            person_id = self._on_record(
                body.person_id, people_on(self.session, application, listed)
            )
            # They moved: whom they lived and ate with before, they don't from then on.
            before = EvidenceReader(since, known_at, {person_id: str(person_id)})
            gone = [
                before.by_person(graph.living_members).get(person_id),
                before.by_person(graph.meal_members).get(person_id),
            ]
            for membership in filter(None, gone):
                graph.leave_group(membership, since, said)
        # The groups the applicant is in on that day, as known now.
        theirs = EvidenceReader(since, known_at, {applicant: str(applicant)})
        home = theirs.by_person(graph.living_members).get(applicant)
        if home is None:
            graph.form_living_group([applicant, person_id], said, since)
        else:
            graph.join_living_group(home.living_group_id, person_id, said, since)
        table = theirs.by_person(graph.meal_members).get(applicant) if body.eats_together else None
        if table is not None:
            graph.join_meal_group(table.meal_group_id, person_id, said, since)
        else:
            together = [applicant, person_id] if body.eats_together else [person_id]
            graph.form_meal_group(together, said, since)

        row = SnapJoined(
            application_id=application.id,
            person_id=person_id,
            since=since,
            reported_on=body.reported_on,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        log.info("snap_person_joined", application_id=str(application.id), person_id=str(person_id))
        return row

    def _new_person(self, body: JoinedIn, said: Provenance) -> uuid.UUID:
        """Someone not on record yet, with what the application asks of everyone."""
        assert body.given_name and body.family_name and body.birth_date  # noqa: S101 (validated)
        assert body.citizenship_status is not None  # noqa: S101 (validated)
        since, evidence = body.since, self.evidence
        person = evidence.people.create_person(
            said,
            since,
            NameIn(body.given_name, body.family_name),
            DemographicsIn(
                body.birth_date, SexAtBirth.UNKNOWN, preferred_language=LANGUAGE_NOT_ASKED
            ),
        )
        if body.citizenship_status == "declined":  # never as a status that may be false
            evidence.answers.record(person.id, DECLINED, {"declined": True}, said, since)
        else:
            evidence.status.record_immigration_status(
                person.id, body.citizenship_status, said, since
            )
        if body.disabled:
            evidence.status.record_disability(
                person.id, DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, said, since
            )
        return person.id

    def _on_record(self, person_id: uuid.UUID, already: list[uuid.UUID]) -> uuid.UUID:
        """Someone on record already, who is not on this application yet."""
        if self.session.get(Person, person_id) is None:
            raise JoinError("person_not_found", "person_id", "Nobody with this id is on record")
        if self.evidence.people.resolve(person_id).id != person_id:
            message = "This record was merged into another. Name that one"
            raise JoinError("person_merged", "person_id", message)
        if person_id in already:
            message = (
                "They are on this application already. If they left and came back, say that "
                "they live and eat together again from that day"
            )
            raise JoinError("already_on_application", "person_id", message)
        return person_id

    def list(self, application_id: uuid.UUID) -> tuple[list[JoinedOut], list[Base]]:
        """Who joined, with their names and birth dates as recorded on the day they joined, and
        every row that discloses."""
        application, _ = self.evidence.get(application_id)
        found = joined(self.session, application.id)
        out: list[JoinedOut] = []
        rows: list[Base] = [*found]
        known_at = self.session.scalars(select(func.clock_timestamp())).one()
        people = self.evidence.people
        for j in found:
            facts = EvidenceReader(j.since, known_at, {j.person_id: str(j.person_id)})
            name = facts.by_person(people.names, name_use=NameUse.LEGAL).get(j.person_id)
            born = facts.by_person(people.demographics).get(j.person_id)
            rows += facts.rows
            out.append(
                JoinedOut(
                    person_id=j.person_id,
                    given_name=name.given_name if name else None,
                    family_name=name.family_name if name else None,
                    birth_date=born.date_of_birth if born else None,
                    since=j.since,
                    reported_on=j.reported_on,
                )
            )
        return out, rows
