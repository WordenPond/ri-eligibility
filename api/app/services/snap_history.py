"""Every version of what was recorded about the people on a SNAP application (#156): what was
said first, what contradicted it, what settled it and what shows that something was not so.

For hearings: the household may see the case file and the evidence used (7 CFR 273.15(p)(1)).
Records are shown as :mod:`app.services.snap_records` shows them, so places and facilities that
are sensitive are not named here either.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, cast

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.temporal import EvidenceBase
from app.models.application import Application
from app.models.facts import PersonFact
from app.models.financial import Employment, Expense, Income, ResourceOwnership, ResourceValuation
from app.models.household import (
    LivingGroupMember,
    MealGroupMember,
    ParentalControl,
    Relationship,
    Residence,
    ResidenceType,
)
from app.models.person import IdentifierType, PersonDemographic, PersonIdentifier
from app.models.status import DisabilityFact, ImmigrationStatusFact, InstitutionalStay
from app.schemas.snap_answers import ProvedOut, RecordHistoryOut, RecordKind, VersionOut
from app.services.audit import default_audit_log
from app.services.snap_applications import SnapApplicationService, as_said
from app.services.snap_joined import people_on
from app.services.snap_open_facts import ABOUT_HOUSEHOLD
from app.services.snap_records import (
    KINDS,
    Record,
    birth_date,
    contradiction,
    employment,
    expense,
    finding,
    home,
    immigration,
    income,
    number,
    ownership,
    proofs,
    registered,
    relationship,
    resource,
    stay,
)

K = RecordKind


@dataclass(frozen=True)
class History:
    """A record, oldest version first."""

    versions: list[Record]

    @property
    def rows(self) -> list[Base]:
        return [row for version in self.versions for row in version.rows]

    def out(self, writers: dict[uuid.UUID, str]) -> RecordHistoryOut:
        latest = self.versions[-1]
        shown: list[VersionOut] = []
        for version in self.versions:
            shown.append(_version(version, shown[-1] if shown else None, writers))
        return RecordHistoryOut(
            record_id=latest.id,
            series_id=latest.row.lineage_id,
            kind=latest.kind,
            person_id=latest.person_id,
            on_record=not shown[-1].ruled_out and shown[-1].superseded_at is None,
            versions=shown,
        )


class SnapHistory:
    """Raises ``ApplicationNotFoundError``."""

    def __init__(self, session: Session, application_id: uuid.UUID) -> None:
        self.session = session
        self.application: Application
        self.application, listed = SnapApplicationService(session).get(application_id)
        self.applicant = self.application.applicant_person_id
        self.people = people_on(session, self.application, listed)  # with who joined later
        # Records that ended before it are left out. None: none are.
        self.since: date | None = self.application.application_date
        self.refs = {p: str(p) for p in self.people}

    def read(self, record_id: uuid.UUID | None = None) -> list[History]:
        """The records that were ever on file for the day of application or later, in the order
        they were first recorded, or only ``record_id``."""
        versions: dict[uuid.UUID, list[Record]] = {}
        for record in self._records():
            before = versions.setdefault(record.id, [])
            if before and _closes(record.row):
                # It repeats what it closes. What shows that this was not so proves no answer.
                record = replace(record, answers=before[-1].answers, with_it=before[-1].with_it)
            before.append(record)
        found = [
            History(each)
            for fact_id, each in versions.items()
            if record_id in (None, fact_id) and any(self._matters(v.row) for v in each)
        ]
        return sorted(found, key=lambda h: (_recorded(h.versions[0].row), str(h.versions[0].id)))

    @staticmethod
    def out(found: list[History]) -> list[RecordHistoryOut]:
        ids = [version.row.id for history in found for version in history.versions]
        writers = default_audit_log().writers(ids)
        return [history.out(writers) for history in found]

    # -- internals ----------------------------------------------------------------------

    def _matters(self, row: EvidenceBase) -> bool:
        end = row.valid_period.upper
        return self.since is None or end is None or end > self.since

    def _all[T: EvidenceBase](self, model: type[T], *where: ColumnElement[bool]) -> list[T]:
        """Every version, oldest first. One that closes a record has no time, so it is last."""
        order = func.lower(model.recorded_period).asc().nulls_last()
        return list(self.session.scalars(select(model).where(*where).order_by(order, model.id)))

    def _of_people(self, model: Any, *where: ColumnElement[bool]) -> list[Any]:
        return self._all(model, model.person_id.in_(self.people), *where)

    def _records(self) -> Iterable[Record]:
        yield from map(birth_date, self._of_people(PersonDemographic))
        for row in self._of_people(Residence, Residence.residence_type == ResidenceType.HOME):
            yield home(self.session, row)
        yield from self._together(K.LIVES_TOGETHER, LivingGroupMember, "living_group_id")
        yield from self._together(K.EATS_TOGETHER, MealGroupMember, "meal_group_id")
        of_ssa = PersonIdentifier.id_type == IdentifierType.SSN
        yield from map(number, self._of_people(PersonIdentifier, of_ssa))
        yield from map(immigration, self._of_people(ImmigrationStatusFact))
        yield from map(stay, self._of_people(InstitutionalStay))
        yield from map(finding, self._of_people(DisabilityFact))
        for row in self._of_people(PersonFact, PersonFact.fact_type_code.in_(KINDS)):
            # Facts about the household count if they are recorded about the applicant.
            if KINDS[row.fact_type_code] not in ABOUT_HOUSEHOLD or row.person_id == self.applicant:
                yield registered(row)
        yield from self._relationships()
        yield from map(employment, self._of_people(Employment))
        # Never ``FtiIncome``: nothing from the IRS is shown here.
        for i in self._of_people(Income):
            yield income(i, self.refs)
        for row in self._of_people(Expense):
            yield expense(row, self.refs)
        yield from self._resources()

    def _then(self, row: EvidenceBase, others: Iterable[Any]) -> list[Any]:
        """Those of ``others`` that were on record when ``row`` was recorded, for the day of
        application or, if it starts later, its first day."""
        since = self.since
        day = since if since and since in row.valid_period else cast(date, row.valid_period.lower)
        at = _recorded(row)
        return [o for o in others if at in o.recorded_period and day in o.valid_period]

    def _together(self, kind: RecordKind, model: Any, group: str) -> Iterable[Record]:
        """Whether they live or eat with the applicant (or the applicant with anyone), as it was
        when this was recorded. Someone else's record can have changed it since."""
        rows = self._of_people(model)
        for row in rows:
            theirs = getattr(row, group)
            with_them = {
                r.person_id for r in self._then(row, rows) if getattr(r, group) == theirs
            } - {row.person_id}
            if kind is K.LIVES_TOGETHER:
                together = row.person_id == self.applicant or self.applicant in with_them
            else:
                together = bool(with_them & {self.applicant}) or (
                    row.person_id == self.applicant and bool(with_them)
                )
            yield Record(kind, row, row.person_id, {"together": together})

    def _relationships(self) -> Iterable[Record]:
        between = and_(
            Relationship.from_person_id.in_(self.people), Relationship.to_person_id.in_(self.people)
        )
        for row in self._all(Relationship, between):
            if said := as_said(row, self.refs):
                yield relationship(said.kind, uuid.UUID(said.a), uuid.UUID(said.b), row)
        control = and_(
            ParentalControl.controlling_person_id.in_(self.people),
            ParentalControl.child_person_id.in_(self.people),
        )
        for c in self._all(ParentalControl, control):
            yield relationship("parental_control", c.controlling_person_id, c.child_person_id, c)

    def _resources(self) -> Iterable[Record]:
        shares: list[ResourceOwnership] = self._of_people(ResourceOwnership)
        owned = {s.resource_id for s in shares}
        values = self._all(ResourceValuation, ResourceValuation.resource_id.in_(owned))
        for worth in values:
            same = (s for s in shares if s.resource_id == worth.resource_id)
            yield resource(worth, self._then(worth, same))
        for share in shares:
            of = [v for v in values if v.resource_id == share.resource_id]
            # The record of its value when the share began, as in the other answers.
            start = cast(date, share.valid_period.lower)
            worth = next((v for v in of if start in v.valid_period), of[0])
            says = {"resource_id": str(worth.fact_id)} | ownership(share)
            yield Record(K.RESOURCE_OWNERSHIP, share, share.person_id, says)


def _closes(row: EvidenceBase) -> bool:
    """Whether this version only says what shows that the record was not so."""
    return row.recorded_period.isempty


def _recorded(row: EvidenceBase) -> datetime:
    """When it was recorded. Versions that close a record have no such time."""
    return cast(datetime, row.recorded_period.lower)


def _version(
    record: Record, before: VersionOut | None, writers: dict[uuid.UUID, str]
) -> VersionOut:
    row = record.row
    closes = before is not None and _closes(row)
    by, found_on = contradiction(row)
    proved = {} if closes else proofs(row)
    at = before.superseded_at if before and closes else _recorded(row)
    assert at is not None  # noqa: S101 (a record is closed when its last version ends)
    return VersionOut(
        version=row.id,
        answers=record.answers,
        source=row.source,
        reported_on=row.reported_on,
        verification=row.verification_status,
        without_proof=sorted(record.without_proof),
        proved=[
            ProvedOut(answer=name, source=proof.source, seen_on=proof.seen_on)
            for name, proof in sorted(proved.items())
        ],
        contradicted_by=by,
        contradicted_on=found_on,
        valid_from=cast(date, row.valid_period.lower),
        valid_to=row.valid_period.upper,
        recorded_at=at,
        recorded_by=writers.get(row.id),
        superseded_at=None if closes else cast("datetime | None", row.recorded_period.upper),
        ruled_out=closes,
    )
