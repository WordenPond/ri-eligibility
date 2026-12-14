"""Record a SNAP application as self-attested evidence, and read it back (#112).

Callers own the transaction: everything :meth:`SnapApplicationService.submit` writes is committed
or rolled back together, so every fact shares one recorded time, the application's ``created_at``.
:meth:`SnapApplicationService.as_recorded` reads the evidence as known at that moment, which is
exactly what was reported, even after later corrections.
"""

import hashlib
import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceBase, EvidenceSource
from app.models.application import Application, ApplicationPerson, ApplicationStatus
from app.models.determinations import Determination
from app.models.financial import Expense, Income, ResourceOwnership, ResourceValuation
from app.models.household import INVERSE, ParentalControl, Relationship, RelationshipType
from app.models.person import NameUse, PersonName, SexAtBirth
from app.models.status import DisabilitySource, DisabilityType
from app.rules import Outcome, Program
from app.schemas.snap_application import (
    ExpenseItem,
    IncomeItem,
    PersonOut,
    RelationshipItem,
    ResourceItem,
    SnapApplicationIn,
    SnapApplicationListIn,
    SnapApplicationOut,
    SnapApplicationPage,
    SnapApplicationSummary,
    SnapDeterminationSummary,
)
from app.services.audit import audit_rows
from app.services.evidence import EvidenceRepository, Provenance
from app.services.financial import FinancialEvidence
from app.services.household import HouseholdGraph
from app.services.person import DemographicsIn, NameIn, PersonService
from app.services.status import StatusEvidence

log = get_logger(__name__)

# ISO 639-2 "undetermined": the application does not ask, so "en" would be a made-up answer.
LANGUAGE_NOT_ASKED = "und"
SOLE_OWNER = Decimal(1)
PARENT_TYPES = frozenset(
    {RelationshipType.PARENT, RelationshipType.STEP_PARENT, RelationshipType.ADOPTIVE_PARENT}
)


class ApplicationNotFoundError(LookupError):
    pass


class SubmissionConflictError(Exception):
    """The same submission key was reused for different content, so nothing was recorded (#127)."""


def _content_hash(body: SnapApplicationIn) -> str:
    """A hash of everything reported, so a repeat of the same key can be told from the key reused
    for other content. The key itself is not part of it. Nor is an optional field left empty, so a
    field added to the contract later doesn't change the hash of what was sent before."""
    payload = body.model_dump(mode="json", exclude={"submission_key"}, exclude_none=True)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class RecordedApplication:
    out: SnapApplicationOut
    rows: list[Base]  # every row the response discloses, for the audit log


@dataclass(frozen=True)
class ApplicationPage:
    out: SnapApplicationPage
    rows: list[Base]  # every row the response discloses, for the audit log


@dataclass(frozen=True)
class DeterminationSummaries:
    out: list[SnapDeterminationSummary]
    rows: list[Base]  # every row the response discloses, for the audit log


class SnapApplicationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.graph = HouseholdGraph(session)
        self.finances = FinancialEvidence(session)
        self.status = StatusEvidence(session)

    # -- writing ------------------------------------------------------------------------

    def submit(self, body: SnapApplicationIn) -> tuple[Application, list[ApplicationPerson], bool]:
        """Record the application, or, when the same ``submission_key`` was already recorded,
        return that one unchanged (#127). The third value is ``True`` when nothing new was written
        (a retry). Raises :class:`SubmissionConflictError` when the key was reused for different
        content."""
        key, digest = body.submission_key, _content_hash(body)
        if key is not None and (existing := self._by_submission_key(key)) is not None:
            return self._already_recorded(existing, digest)
        try:
            return self._record(body, key, digest)
        except IntegrityError:
            # A concurrent attempt with the same key won the unique index. Nothing of this one is
            # kept; return the one that was recorded (or report a true content conflict).
            self.session.rollback()
            existing = self._by_submission_key(key) if key is not None else None
            if existing is None:
                raise
            return self._already_recorded(existing, digest)

    def _by_submission_key(self, key: uuid.UUID) -> Application | None:
        return self.session.scalar(
            select(Application).where(
                Application.submission_key == key, Application.program == Program.SNAP
            )
        )

    def _already_recorded(
        self, existing: Application, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        if existing.content_hash != digest:
            raise SubmissionConflictError(str(existing.id))
        _, listed = self.get(existing.id)
        return existing, listed, True

    def _record(
        self, body: SnapApplicationIn, key: uuid.UUID | None, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        on = body.application_date
        reported = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=on)
        ids: dict[str, uuid.UUID] = {}
        for person in body.people:
            row = self.people.create_person(
                reported,
                on,
                NameIn(person.given_name, person.family_name),
                DemographicsIn(
                    person.birth_date, SexAtBirth.UNKNOWN, preferred_language=LANGUAGE_NOT_ASKED
                ),
            )
            ids[person.ref] = row.id
            self.status.record_immigration_status(row.id, person.citizenship_status, reported, on)
            if person.disabled:
                self.status.record_disability(
                    row.id, DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, reported, on
                )
        self._record_household(body, ids, reported)
        self._record_finances(body, ids, reported)

        application = Application(
            program=Program.SNAP,
            application_date=on,
            applicant_person_id=ids[body.applicant],
            status=ApplicationStatus.SUBMITTED,
            created_by=current_context().actor_id,
            submission_key=key,
            content_hash=digest if key is not None else None,
        )
        self.session.add(application)
        self.session.flush()
        listed = [
            ApplicationPerson(
                application_id=application.id, person_id=ids[p.ref], ref=p.ref, position=n
            )
            for n, p in enumerate(body.people)
        ]
        self.session.add_all(listed)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [application, *listed])
        log.info("application_recorded", application_id=str(application.id))
        return application, listed, False

    def _record_household(
        self, body: SnapApplicationIn, ids: dict[str, uuid.UUID], reported: Provenance
    ) -> None:
        on = body.application_date
        for rel in body.relationships:
            a, b = ids[rel.a], ids[rel.b]
            if rel.kind == "parental_control":
                self.graph.set_parental_control(
                    child_id=b, controller_id=a, provenance=reported, valid_from=on
                )
            else:  # "a is the spouse / the parent of b", as relate() reads it
                self.graph.relate(a, b, RelationshipType(rel.kind), reported, on)
        for group in body.living_together:
            self.graph.form_living_group([ids[r] for r in group], reported, on)
        for group in body.purchase_and_prepare_together:
            self.graph.form_meal_group([ids[r] for r in group], reported, on)

    def _record_finances(
        self, body: SnapApplicationIn, ids: dict[str, uuid.UUID], reported: Provenance
    ) -> None:
        on = body.application_date
        for i in body.income:
            self.finances.record_income(
                ids[i.person],
                i.type,
                Decimal(i.amount),
                i.frequency,
                reported,
                on,
                hours_per_week=None if i.hours_per_week is None else Decimal(i.hours_per_week),
            )
        for e in body.expenses:
            self.finances.record_expense(
                ids[e.paid_by], e.type, Decimal(e.amount), e.frequency, reported, on
            )
        for r in body.resources:
            self.finances.create_resource(
                r.type, Decimal(r.value), {ids[r.owner]: SOLE_OWNER}, reported, on
            )

    # -- reading ------------------------------------------------------------------------

    def get(self, application_id: uuid.UUID) -> tuple[Application, list[ApplicationPerson]]:
        """The filing record and the people on it, in the order they were listed."""
        application = self.session.scalar(
            select(Application).where(
                Application.id == application_id, Application.program == Program.SNAP
            )
        )
        if application is None:
            raise ApplicationNotFoundError(str(application_id))
        listed = self.session.scalars(
            select(ApplicationPerson)
            .where(ApplicationPerson.application_id == application_id)
            .order_by(ApplicationPerson.position)
        )
        return application, list(listed)

    def list_applications(self, how: SnapApplicationListIn) -> ApplicationPage:
        """A page of applications, newest first, for a worker who lost the number. Filters by
        ``application_date`` and by whether it is decided: an application is decided when its
        latest determination is ``pass`` or ``fail``, not merely when any determination exists
        (``unknown`` and ``pending_verification`` mean something is still missing) (#172)."""
        # The latest determination per application (Postgres DISTINCT ON), and the applications
        # whose latest one actually decided it.
        latest = (
            select(Determination.application_id, Determination.outcome.label("outcome"))
            .where(Determination.application_id.is_not(None))
            .ext(distinct_on(Determination.application_id))
            .order_by(Determination.application_id, Determination.created_at.desc())
            .subquery()
        )
        decided = select(latest.c.application_id).where(
            latest.c.outcome.in_([Outcome.PASS, Outcome.FAIL])
        )
        base = select(Application).where(Application.program == Program.SNAP)
        if how.filed_from is not None:
            base = base.where(Application.application_date >= how.filed_from)
        if how.filed_to is not None:
            base = base.where(Application.application_date <= how.filed_to)
        if how.decided is True:
            base = base.where(Application.id.in_(decided))
        elif how.decided is False:
            base = base.where(Application.id.not_in(decided))
        total = self.session.scalar(select(func.count()).select_from(base.subquery())) or 0
        page = self.session.scalars(
            base.order_by(Application.application_date.desc(), Application.id)
            .offset((how.page - 1) * how.page_size)
            .limit(how.page_size)
        ).all()
        applicants = {a.applicant_person_id for a in page}
        decided_ids = set(
            self.session.scalars(decided.where(latest.c.application_id.in_([a.id for a in page])))
        )
        names = {
            n.person_id: n
            for n in self.people.names.as_of(
                datetime.now(UTC).date(),
                where=(PersonName.person_id.in_(applicants),),
                name_use=NameUse.LEGAL,
            )
        }
        summaries = [
            SnapApplicationSummary(
                application_id=a.id,
                application_date=a.application_date,
                submitted_at=a.created_at,
                status=a.status,
                applicant_given_name=names[a.applicant_person_id].given_name,
                applicant_family_name=names[a.applicant_person_id].family_name,
                decided=a.id in decided_ids,
            )
            for a in page
            if a.applicant_person_id in names
        ]
        out = SnapApplicationPage(
            applications=summaries, page=how.page, page_size=how.page_size, total=total
        )
        return ApplicationPage(out, [*page, *names.values()])

    def list_determinations(self, application_id: uuid.UUID) -> DeterminationSummaries:
        """The decisions on one application, newest first, with date and outcome. Raises
        ``ApplicationNotFoundError`` when there is no such application."""
        application, _ = self.get(application_id)
        rows = list(
            self.session.scalars(
                select(Determination)
                .where(Determination.application_id == application.id)
                .order_by(Determination.created_at.desc())
            )
        )
        out = [
            SnapDeterminationSummary(
                determination_id=r.id, created_at=r.created_at, outcome=r.outcome, demo=r.demo
            )
            for r in rows
        ]
        return DeterminationSummaries(out, list(rows))

    def as_recorded(self, application_id: uuid.UUID) -> RecordedApplication:
        application, listed = self.get(application_id)
        refs = {p.person_id: p.ref for p in listed}
        facts = EvidenceReader(application.application_date, application.created_at, refs)
        people = self._people_out(facts)
        applicant = facts.refs[application.applicant_person_id]
        out = SnapApplicationOut(
            application_id=application.id,
            status=application.status,
            submitted_at=application.created_at,
            application_date=application.application_date,
            applicant=applicant,
            people=people,
            relationships=self.relationships(facts),
            living_together=facts.groups(self.graph.living_members, "living_group_id"),
            purchase_and_prepare_together=facts.groups(self.graph.meal_members, "meal_group_id"),
            income=[
                IncomeItem(
                    person=facts.refs[r.person_id],
                    type=r.income_type,
                    amount=str(r.amount),
                    frequency=r.frequency,
                    hours_per_week=None if r.hours_per_week is None else str(r.hours_per_week),
                )
                # Never fti_income: an application holds only what the household reported.
                for r in facts.of_people(self.finances.income, Income.person_id)
            ],
            expenses=[
                ExpenseItem(
                    type=r.expense_type,
                    amount=str(r.amount),
                    frequency=r.frequency,
                    paid_by=facts.refs[r.person_id],
                )
                for r in facts.of_people(self.finances.expenses, Expense.person_id)
            ],
            resources=self._resources_out(facts),
        )
        return RecordedApplication(out, [application, *listed, *facts.rows])

    def _people_out(self, facts: "EvidenceReader") -> list[PersonOut]:
        people = self.people
        names = facts.by_person(people.names, name_use=NameUse.LEGAL)
        demographics = facts.by_person(people.demographics)
        statuses = facts.by_person(self.status.immigration)
        disabled = facts.by_person(self.status.disability)
        return [
            PersonOut(
                ref=ref,
                person_id=person_id,
                given_name=names[person_id].given_name,
                family_name=names[person_id].family_name,
                birth_date=demographics[person_id].date_of_birth,
                citizenship_status=statuses[person_id].status,
                disabled=person_id in disabled,
            )
            for person_id, ref in facts.refs.items()
        ]

    def relationships(self, facts: "EvidenceReader") -> list[RelationshipItem]:
        return [item for item, _ in self.related(facts)]

    def related(self, facts: "EvidenceReader") -> list[tuple[RelationshipItem, EvidenceBase]]:
        """Who is whose spouse or parent (natural, adoptive or step), and who has parental
        control of a child, each with the evidence for it. Other relationships make no difference
        to SNAP."""
        ids = list(facts.refs)
        out: list[tuple[RelationshipItem, EvidenceBase]] = []
        for row in facts.read(
            self.graph.relationships,
            and_(Relationship.from_person_id.in_(ids), Relationship.to_person_id.in_(ids)),
        ):
            if said := as_said(row, facts.refs):
                out.append((said, row))
        for c in facts.of_people(self.graph.parental_controls, ParentalControl.child_person_id):
            if c.controlling_person_id in facts.refs:
                a, b = facts.refs[c.controlling_person_id], facts.refs[c.child_person_id]
                out.append((RelationshipItem(kind="parental_control", a=a, b=b), c))

        def place(related: tuple[RelationshipItem, EvidenceBase]) -> tuple[int, int, str]:
            item = related[0]
            return facts.order[item.a], facts.order[item.b], item.kind

        return sorted(out, key=place)

    def _resources_out(self, facts: "EvidenceReader") -> list[ResourceItem]:
        owned = facts.of_people(self.finances.ownership, ResourceOwnership.person_id)
        valuations = {
            v.resource_id: v
            for v in facts.read(
                self.finances.valuations,
                ResourceValuation.resource_id.in_([o.resource_id for o in owned]),
            )
        }
        return [
            ResourceItem(
                owner=facts.refs[o.person_id],
                type=valuations[o.resource_id].resource_type,
                value=str(valuations[o.resource_id].fair_market_value),
            )
            for o in owned
        ]


def as_said(row: Relationship, refs: dict[uuid.UUID, str]) -> RelationshipItem | None:
    """A stored relationship the way the application says it, or None if it makes no difference to
    SNAP. It is stored once per pair, ordered by UUID, so the direction may need turning round."""
    a, b = refs[row.from_person_id], refs[row.to_person_id]
    if row.rel_type is RelationshipType.SPOUSE:
        first, second = sorted((a, b), key=list(refs.values()).index)
        return RelationshipItem(kind="spouse", a=first, b=second)
    if row.rel_type in PARENT_TYPES:
        return RelationshipItem(kind="parent", a=a, b=b)
    if INVERSE[row.rel_type] in PARENT_TYPES:
        return RelationshipItem(kind="parent", a=b, b=a)
    return None


class EvidenceReader:
    """Reads the evidence about an application's people that was true on ``on``, as known at
    ``known_at``, and keeps every row read so that a disclosure can be audited.

    ``refs`` is what to call each person, in the order they are listed."""

    def __init__(self, on: date, known_at: datetime, refs: dict[uuid.UUID, str]) -> None:
        self.on = on
        self.known_at = known_at
        self.refs = refs
        self.order = {ref: n for n, ref in enumerate(refs.values())}
        self.rows: list[Base] = []

    def read[T: EvidenceBase](
        self, repository: EvidenceRepository[T], *conditions: Any, **filters: Any
    ) -> list[T]:
        found = repository.as_of(self.on, self.known_at, where=conditions, **filters)
        self.rows += found
        return found

    def of_people[T: EvidenceBase](
        self, repository: EvidenceRepository[T], column: Any, *conditions: Any, **filters: Any
    ) -> list[T]:
        """In the order people were listed; facts about one person in a stable order."""
        found = self.read(repository, column.in_(list(self.refs)), *conditions, **filters)
        place = self.order
        return sorted(found, key=lambda r: (place[self.refs[getattr(r, column.key)]], r.id))

    def by_person[T: EvidenceBase](
        self, repository: EvidenceRepository[T], **filters: Any
    ) -> dict[uuid.UUID, Any]:
        column = repository.model.person_id  # type: ignore[attr-defined]
        return {r.person_id: r for r in self.of_people(repository, column, **filters)}  # type: ignore[attr-defined]

    def groups[T: EvidenceBase](
        self, repository: EvidenceRepository[T], group_column: str
    ) -> list[list[str]]:
        groups: dict[uuid.UUID, list[str]] = {}
        members: Iterable[Any] = self.of_people(repository, repository.model.person_id)  # type: ignore[attr-defined]
        for member in members:
            groups.setdefault(getattr(member, group_column), []).append(self.refs[member.person_id])
        return list(groups.values())
