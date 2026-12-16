"""Record a Medicare Savings Program application as self-attested evidence, and decide it from the
evidence on record (#231): docs/architecture/msp-application.md.

Callers own the transaction. What is read for a decision is what was true on the application
date, or on the first day of a later month decided, as known now. Each person applying is decided
on their own, with the income of both spouses when both apply, and gets a determination of
``msp.application``. People are called by their person id, never by a name or a ``ref``.
"""

import hashlib
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.logging import get_logger
from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationPerson, ApplicationStatus
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import Income, ResourceOwnership, ResourceValuation
from app.models.household import Relationship, RelationshipType
from app.models.person import SexAtBirth
from app.models.status import (
    DisabilityFact,
    DisabilitySource,
    DisabilityType,
    MedicareEntitlement,
    MedicarePart,
)
from app.params import UnreviewedParameterError
from app.rules import REGISTRY, EvaluationDates, Program, RuleError
from app.rules.programs.abd.resources import SsiResource, SsiResourceKind
from app.rules.programs.msp.application import MspApplicationFacts, MspPerson, msp_application
from app.rules.programs.snap.reported import ReportedIncome
from app.schemas.msp_application import MspApplicationIn
from app.services.audit import audit_rows
from app.services.determinations import DeterminationService
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.financial import FinancialEvidence
from app.services.household import HouseholdGraph
from app.services.person import DemographicsIn, NameIn, PersonService
from app.services.snap_applications import (
    LANGUAGE_NOT_ASKED,
    SOLE_OWNER,
    ApplicationNotFoundError,
    EvidenceReader,
    SubmissionConflictError,
)
from app.services.snap_determinations import CannotDecideError, _recorded
from app.services.status import StatusEvidence

log = get_logger(__name__)

ANSWERS = "msp_answers"
HALF = Decimal("0.5")


def _content_hash(body: MspApplicationIn) -> str:
    said = body.model_dump_json(exclude={"submission_key"})
    return hashlib.sha256(said.encode()).hexdigest()


def _age(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


class MspApplicationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.graph = HouseholdGraph(session)
        self.finances = FinancialEvidence(session)
        self.status = StatusEvidence(session)
        self.answers = PersonFactService(session)
        self.determinations = DeterminationService(session)

    # -- writing ------------------------------------------------------------------------

    def submit(self, body: MspApplicationIn) -> tuple[Application, list[ApplicationPerson], bool]:
        """Record the application, or return the one already recorded with the same
        ``submission_key`` (the third value is then ``True``). Raises
        ``SubmissionConflictError`` when the key was used for different answers."""
        key, digest = body.submission_key, _content_hash(body)
        if key is not None and (existing := self._by_key(key)) is not None:
            return self._already(existing, digest)
        try:
            return self._record(body, key, digest)
        except IntegrityError:
            self.session.rollback()
            existing = self._by_key(key) if key is not None else None
            if existing is None:
                raise
            return self._already(existing, digest)

    def _by_key(self, key: uuid.UUID) -> Application | None:
        return self.session.scalar(
            select(Application).where(
                Application.submission_key == key, Application.program == Program.MSP
            )
        )

    def _already(
        self, existing: Application, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        if existing.content_hash != digest:
            raise SubmissionConflictError(str(existing.id))
        _, listed = self.get(existing.id)
        return existing, listed, True

    def _record(
        self, body: MspApplicationIn, key: uuid.UUID | None, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        on = body.application_date
        said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=on)
        ids: dict[str, uuid.UUID] = {}
        for person in body.people:
            row = self.people.create_person(
                said,
                on,
                NameIn(person.given_name, person.family_name),
                DemographicsIn(
                    person.birth_date, SexAtBirth.UNKNOWN, preferred_language=LANGUAGE_NOT_ASKED
                ),
            )
            who = ids[person.ref] = row.id
            self.status.record_immigration_status(who, person.citizenship_status, said, on)
            if person.disabled:
                self.status.record_disability(
                    who, DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, said, on
                )
            medicare = person.medicare
            if medicare.part_a in ("premium_free", "bought"):
                free = medicare.part_a == "premium_free"
                self.status.record_medicare(who, MedicarePart.A, said, on, premium_free=free)
            if medicare.part_b:
                self.status.record_medicare(who, MedicarePart.B, said, on)
            answers: dict[str, object] = {
                "applying": person.applying,
                "without_part_a": True if medicare.part_a == "none" else None,
                "may_buy_part_a_after_work": medicare.may_buy_part_a_after_work,
                "part_b_immunosuppressive_only": medicare.part_b_immunosuppressive_only,
            }
            if person.ref == body.applicant:
                answers["extra_help_filed_on"] = (
                    body.extra_help_filed_on.isoformat() if body.extra_help_filed_on else None
                )
                answers["objected_to_msp_application"] = body.objected_to_msp_application
            self.answers.record(
                who, ANSWERS, {k: v for k, v in answers.items() if v is not None}, said, on
            )
        if body.spouse is not None:
            couple = [ids[body.applicant], ids[body.spouse]]
            self.graph.relate(couple[0], couple[1], RelationshipType.SPOUSE, said, on)
            self.graph.form_living_group(couple, said, on)
        for i in body.income:
            self.finances.record_income(
                ids[i.person],
                i.type,
                Decimal(i.amount),
                i.frequency,
                said,
                on,
                hours_per_week=None if i.hours_per_week is None else Decimal(i.hours_per_week),
                business_expenses=None
                if i.business_expenses is None
                else Decimal(i.business_expenses),
            )
        for r in body.resources:
            share = SOLE_OWNER if len(r.owners) == 1 else HALF
            self.finances.create_resource(
                r.type, Decimal(r.value), {ids[o]: share for o in r.owners}, said, on
            )
        application = Application(
            program=Program.MSP,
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
        log.info("msp_application_recorded", application_id=str(application.id))
        return application, listed, False

    # -- reading and deciding -----------------------------------------------------------

    def get(self, application_id: uuid.UUID) -> tuple[Application, list[ApplicationPerson]]:
        application = self.session.scalar(
            select(Application).where(
                Application.id == application_id, Application.program == Program.MSP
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

    def determine(
        self, application_id: uuid.UUID, month: date | None = None
    ) -> list[Determination]:
        """Decide the month (by default the month of application) for each person applying,
        the applicant first, and record each determination. Nobody is made eligible yet
        (#231). Raises ``ApplicationNotFoundError``, or ``CannotDecideError`` when the rules or
        their figures can't be used yet or a person's record was merged into another."""
        application, listed = self.get(application_id)
        people = [p.person_id for p in listed]
        applied = application.application_date
        month = month or applied.replace(day=1)
        try:
            REGISTRY.select(msp_application.id, applied)
        except RuleError as exc:
            raise CannotDecideError(
                "rules_not_in_force",
                f"There are no Medicare Savings Program rules here for applications of {applied}",
            ) from exc
        if any(self.people.resolve(p).id != p for p in people):
            raise CannotDecideError(
                "person_merged", "The record of a person on it was merged into another"
            )
        known_at = self.session.scalars(select(func.now())).one()
        facts = self.facts(application, people, known_at, max(applied, month))
        rows = []
        for applicant in facts.applying:
            try:
                row = self.determinations.determine(
                    msp_application,
                    facts.model_copy(update={"applicant": applicant}),
                    person_id=uuid.UUID(applicant),
                    dates=EvaluationDates(application_date=applied, benefit_month=month),
                    evidence_as_of=known_at,
                    application_id=application.id,
                    other_person_ids=people,
                )
            except UnreviewedParameterError as exc:
                raise CannotDecideError(
                    "parameters_not_reviewed",
                    "A person has to review the policy figures before anything can be decided",
                ) from exc
            rows.append(row)
            log.info(
                "msp_determined",
                application_id=str(application.id),
                determination_id=str(row.id),
            )
        return rows

    def facts(
        self, application: Application, people: list[uuid.UUID], known_at: datetime, on: date
    ) -> MspApplicationFacts:
        """What was true of ``people`` on ``on``, as known at ``known_at``."""
        facts = EvidenceReader(on, known_at, {p: str(p) for p in people})
        applicant = application.applicant_person_id
        answers = {
            row.person_id: current_attributes(row)
            for row in facts.of_people(
                self.answers.facts, PersonFact.person_id, PersonFact.fact_type_code == ANSWERS
            )
        }
        applying = [p for p in people if answers.get(p, {}).get("applying")]
        applying.sort(key=lambda p: p != applicant)  # the applicant first
        spouse = self._spouse(facts, applicant)
        at_home = spouse if spouse is not None and spouse not in applying else None
        involved = [*applying, *([at_home] if at_home else [])]
        refs = {p: str(p) for p in involved}
        born = facts.by_person(self.people.demographics)
        parts: dict[uuid.UUID, set[MedicarePart]] = {}
        for row in facts.of_people(self.status.medicare, MedicareEntitlement.person_id):
            parts.setdefault(row.person_id, set()).add(row.part)
        disabled: dict[uuid.UUID, set[DisabilityType]] = {}
        for found in facts.of_people(self.status.disability, DisabilityFact.person_id):
            disabled.setdefault(found.person_id, set()).add(found.disability_type)

        def person(p: uuid.UUID) -> MspPerson:
            said = answers.get(p, {})
            part_a = (
                True
                if MedicarePart.A in parts.get(p, set())
                else (False if said.get("without_part_a") else None)
            )
            filed = said.get("extra_help_filed_on")
            return MspPerson(
                person=refs[p],
                age=_age(born[p].date_of_birth, on) if p in born else None,
                blind=DisabilityType.BLIND in disabled.get(p, set()),
                disabled=DisabilityType.DISABLED in disabled.get(p, set()),
                part_a=part_a,
                part_b_immunosuppressive=bool(said.get("part_b_immunosuppressive_only")),
                may_buy_part_a_after_work=said.get("may_buy_part_a_after_work"),
                lis_application_date=date.fromisoformat(filed) if filed else None,
                objected_to_msp_application=bool(said.get("objected_to_msp_application")),
            )

        return MspApplicationFacts(
            applicant=str(applicant),
            applying=[str(p) for p in applying],
            spouse_at_home=str(at_home) if at_home else None,
            people=[person(p) for p in involved],
            income=[
                ReportedIncome(
                    person=str(row.person_id),
                    type=row.income_type,
                    amount=row.amount,
                    frequency=row.frequency,
                    hours_per_week=row.hours_per_week,
                    business_expenses=row.business_expenses,
                    **_recorded(row),
                )
                for row in facts.of_people(self.finances.income, Income.person_id)
                if row.person_id in refs
            ],
            resources=self._resources(facts, refs),
        )

    def _spouse(self, facts: EvidenceReader, applicant: uuid.UUID) -> uuid.UUID | None:
        """The applicant's spouse on the application, if they live together."""
        ids = list(facts.refs)
        groups = facts.by_person(self.graph.living_members)
        mine = groups.get(applicant)
        for row in facts.read(
            self.graph.relationships,
            and_(Relationship.from_person_id.in_(ids), Relationship.to_person_id.in_(ids)),
            rel_type=RelationshipType.SPOUSE,
        ):
            # Only the applicant and their spouse can be on an MSP application.
            other = row.to_person_id if row.from_person_id == applicant else row.from_person_id
            theirs = groups.get(other)
            if mine and theirs and mine.living_group_id == theirs.living_group_id:
                return theirs.person_id  # type: ignore[no-any-return]
        return None

    def _resources(self, facts: EvidenceReader, refs: dict[uuid.UUID, str]) -> list[SsiResource]:
        owned: dict[uuid.UUID, list[ResourceOwnership]] = {}
        for share in facts.of_people(self.finances.ownership, ResourceOwnership.person_id):
            if share.person_id in refs:
                owned.setdefault(share.resource_id, []).append(share)
        worth = {
            v.resource_id: v
            for v in facts.read(
                self.finances.valuations, ResourceValuation.resource_id.in_(list(owned))
            )
        }
        return [
            SsiResource(
                owners=[refs[o.person_id] for o in owners],
                kind=SsiResourceKind(worth[r].resource_type.value),
                value=max(worth[r].fair_market_value - worth[r].encumbrance, Decimal(0)),
                source=worth[r].source,
                verification=worth[r].verification_status,
            )
            for r, owners in owned.items()
            if r in worth
        ]
