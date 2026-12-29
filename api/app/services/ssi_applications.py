"""What the applications decided by the SSI method share (#231): recording one as self-attested
evidence, reading it back for a month, and recording a determination for each person applying.
docs/architecture/msp-application.md, ead-application.md. ``ApplicationService`` is what every
application decided from the evidence shares, the MAGI application too (magi-application.md).

Callers own the transaction. What is read for a decision is what was true on the application
date, or on the first day of a later month decided, as known now. Each person applying is decided
on their own, with the income and resources of both spouses when both apply. People are called by
their person id, never by a name or a ``ref``.
"""

import hashlib
import uuid
from abc import ABC, abstractmethod
from collections.abc import Container, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar, cast

from pydantic import BaseModel, SecretStr
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import FieldCipher
from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationPerson
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import Income, IncomeType, ResourceOwnership, ResourceValuation
from app.models.household import Relationship, RelationshipType
from app.models.person import IdentifierType, NameUse, PersonDemographic, PersonName, SexAtBirth
from app.models.status import DisabilityFact, DisabilitySource, DisabilityType, MedicareEntitlement
from app.notices.snap import RHODE_ISLAND
from app.params import UnreviewedParameterError
from app.rules import REGISTRY, EvaluationDates, Outcome, Program, RuleDef, RuleError
from app.rules.programs.abd.reported import income_problem
from app.rules.programs.abd.resources import SsiResource, SsiResourceKind
from app.rules.programs.abd.verification import (
    AccountFound,
    AssetData,
    IncomeData,
    IncomeFoundFor,
)
from app.rules.programs.magi.immigration import StatusFacts
from app.rules.programs.snap.reported import ReportedIncome
from app.schemas.msp_application import (
    ApplicationIn,
    ApplyingPersonIn,
    SsiApplicationIn,
    SsiApplicationListIn,
    SsiApplicationOut,
    SsiApplicationPage,
    SsiApplicationSummary,
    SsiDeterminationSummary,
    SsiPersonOut,
)
from app.services.deaths import Deaths
from app.services.determinations import DeterminationService
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.filing import file_application
from app.services.financial import FinancialEvidence
from app.services.household import HouseholdGraph
from app.services.medicaid_renewals import RenewalReader
from app.services.parameters import parameter_set
from app.services.person import DemographicsIn, NameIn, PersonService
from app.services.signed_forms import SignedForms
from app.services.snap_applications import (
    LANGUAGE_NOT_ASKED,
    SOLE_OWNER,
    ApplicationNotFoundError,
    EvidenceReader,
    SubmissionConflictError,
)
from app.services.snap_determinations import CannotDecideError, _recorded
from app.services.ssi_eligibility import Granted, SsiEligibility
from app.services.status import StatusEvidence

log = get_logger(__name__)

HALF = Decimal("0.5")
ASSET_DATA = "asset_data"  # what an asset verification system found (#43)
BENEFIT_DATA = "benefit_data"  # what SSA said it pays (#43)
INCOME_DATA = "income_data"  # what wage data found (#43)
PREGNANCY = "pregnancy"  # expecting a baby, whichever application said it
STATUS_CHECK = "status_check"  # that SSA and SAVE were asked about a status (#43)


def content_hash(body: ApplicationIn, numbers: Iterable[SecretStr | None] = ()) -> str:
    """A hash of what was submitted. The Social Security ``numbers`` are masked in the body, so
    their blind indexes are added: a retry with another number is other content. Without any
    number, the hash is of the body alone."""
    # A field added since is left out while empty, so an application sent before hashes the same.
    unsaid = {"submission_key"} | ({"signed"} if body.signed is None else set())
    said = body.model_dump_json(exclude=unsaid)
    if any(numbers := list(numbers)):
        cipher = FieldCipher()
        said += "".join(
            "-" if n is None else cipher.blind_index(n.get_secret_value(), "submission")
            for n in numbers
        )
    return hashlib.sha256(said.encode()).hexdigest()


def age_on(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


@dataclass(frozen=True)
class Shown[T]:
    """A response, and every row it discloses, for the audit log."""

    out: T
    rows: list[Base]


@dataclass
class Read:
    """The evidence of an application as of a day. ``applying``: the applicant first;
    ``at_home``: the applicant's spouse, living with them, who isn't applying; ``refs``: what the
    rule calls each of them (their person id); ``answers``: each one's registered answers."""

    reader: EvidenceReader
    on: date
    applicant: uuid.UUID
    applying: list[uuid.UUID]
    at_home: uuid.UUID | None
    refs: dict[uuid.UUID, str]
    answers: dict[uuid.UUID, dict[str, Any]]
    born: dict[uuid.UUID, PersonDemographic]
    income: list[ReportedIncome]
    resources: list[SsiResource]
    # What an asset verification system found, if it was asked about anyone (#43).
    assets: AssetData | None = None
    # What wage data and SSA found, if they were asked about anyone (#43).
    income_found: IncomeData | None = None
    # A spouse who applies too, where each of them is decided on their own application (LTSS).
    also_applying: uuid.UUID | None = None


class ApplicationService[B: ApplicationIn, F: BaseModel](ABC):
    """What every kind of application decided from the evidence shares: recording it once for a
    ``submission_key``, reading it back, listing it and its decisions, and deciding a month for
    each person applying. A subclass says which program it is, where it keeps the answers that
    are its own (``ANSWERS``, a registered fact with ``applying``), which rule decides it, how it
    records what it says and how it reads its rule's input."""

    PROGRAM: ClassVar[Program]
    ANSWERS: ClassVar[str]
    KIND: ClassVar[str | None] = None  # where several kinds of application share ``PROGRAM``
    RULE: ClassVar[RuleDef[Any]]
    TITLE: ClassVar[str]  # for messages

    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.graph = HouseholdGraph(session)
        self.finances = FinancialEvidence(session)
        self.status = StatusEvidence(session)
        self.answers = PersonFactService(session)
        self.determinations = DeterminationService(session)

    @abstractmethod
    def group(self, row: Determination) -> str | None:
        """The eligibility group a determination that passed grants."""

    def dates(self, applied: date, month: date, known_at: datetime) -> EvaluationDates:
        """The dates a determination is about: the application date, the month decided, and the
        day of the decision in Rhode Island (``known_at``: when it is decided)."""
        decided = known_at.astimezone(RHODE_ISLAND).date()
        return EvaluationDates(application_date=applied, benefit_month=month, decision_date=decided)

    @abstractmethod
    def logged_recorded(self, application_id: uuid.UUID) -> None:
        """Log that the application was recorded (an event name of its own)."""

    @abstractmethod
    def logged_determined(self, application_id: uuid.UUID, determination_id: uuid.UUID) -> None:
        """Log that a person on it was decided (an event name of its own)."""

    # -- writing ------------------------------------------------------------------------

    def record_ssn(self, who: uuid.UUID, ssn: SecretStr | None, said: Provenance, on: date) -> None:
        """The Social Security number the person gave, if any. A number already on someone's
        record stays theirs: one owner (as for leads)."""
        if ssn is None:
            return
        number = ssn.get_secret_value()
        if not self.people.identifier_taken(IdentifierType.SSN, number, on=on):
            self.people.add_identifier(who, IdentifierType.SSN, number, said, on)

    def _latest(
        self, facts: EvidenceReader, refs: dict[uuid.UUID, str], code: str
    ) -> dict[uuid.UUID, PersonFact]:
        """Each of ``refs``'s most recently recorded fact of ``code``: asked again, the newer
        answer counts."""
        rows = facts.of_people(
            self.answers.facts, PersonFact.person_id, PersonFact.fact_type_code == code
        )
        return {
            r.person_id: r
            for r in sorted(rows, key=lambda r: cast(datetime, r.recorded_period.lower))
            if r.person_id in refs
        }

    def record_status(
        self, who: uuid.UUID, person: ApplyingPersonIn, said: Provenance, on: date
    ) -> None:
        """What a person said about their citizenship or immigration status, if anything."""
        if person.citizenship_status is None:
            return
        self.status.record_immigration_status(
            who,
            person.citizenship_status,
            said,
            on,
            status_granted_on=person.status_since,
            prior_status=person.prior_status,
            military_connection=person.military_connection,
        )

    def immigration(
        self, facts: EvidenceReader, applying: list[uuid.UUID], waived: Container[uuid.UUID] = ()
    ) -> dict[str, StatusFacts]:
        """The status on record of each person applying, for ``magi.immigration_status`` (#43).
        ``waived``: who never has to document being a citizen. Someone with none on record, such
        as one of SSA's Extra Help leads, is left out, and it stays open."""
        checks = self._latest(facts, {p: str(p) for p in applying}, STATUS_CHECK)
        return {
            str(p): StatusFacts(
                status=row.status,
                verification=row.verification_status,
                fact_id=row.fact_id,
                status_granted_on=row.status_granted_on,
                prior_status=row.prior_status,
                military_connection=row.military_connection,
                # The period to prove it runs from the last check; one that confirmed it left it
                # verified, so no period applies.
                checked_on=date.fromisoformat(current_attributes(checks[p])["asked_on"])
                if p in checks
                else None,
                documents_waived=p in waived,
                source=row.source,
            )
            for p, row in facts.by_person(self.status.immigration).items()
            if p in applying
        }

    def documents_waived(
        self, facts: EvidenceReader, on_ssi: Container[uuid.UUID]
    ) -> set[uuid.UUID]:
        """Who never has to document being a citizen (42 CFR 435.406(a)(1)(iii)): someone on
        SSI, on any part of Medicare, or found disabled by SSA, whose benefits rest on it."""
        medicare = facts.of_people(self.status.medicare, MedicareEntitlement.person_id)
        found = facts.of_people(self.status.disability, DisabilityFact.person_id)
        return (
            {row.person_id for row in medicare}
            | {row.person_id for row in found if row.determined_by is DisabilitySource.SSA}
            | {p for p in facts.refs if p in on_ssi}
        )

    def submit(self, body: B) -> tuple[Application, list[ApplicationPerson], bool]:
        """Record the application, or return the one already recorded with the same
        ``submission_key`` (the third value is then ``True``). Raises
        ``SubmissionConflictError`` when the key was used for different answers."""
        numbers = [getattr(p, "ssn", None) for p in getattr(body, "people", ())]
        key, digest = body.submission_key, content_hash(body, numbers)
        if key is not None and (existing := self._by_key(key)) is not None:
            return self._already(existing, digest)
        try:
            made = self._record(body, key, digest)
            SignedForms(self.session).with_filing(body.signed, [made[0]], made[0])
            return made
        except IntegrityError:
            self.session.rollback()
            existing = self._by_key(key) if key is not None else None
            if existing is None:
                raise
            return self._already(existing, digest)

    def _by_key(self, key: uuid.UUID) -> Application | None:
        return self.session.scalar(
            select(Application).where(
                Application.submission_key == key, Application.program == self.PROGRAM
            )
        )

    def _already(
        self, existing: Application, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        if existing.content_hash != digest:
            raise SubmissionConflictError(str(existing.id))
        _, listed = self.get(existing.id)
        return existing, listed, True

    @abstractmethod
    def _record(
        self, body: B, key: uuid.UUID | None, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        """Record the application and its facts as evidence: the application, the people on it
        in order, and ``False``."""

    @abstractmethod
    def decision_input(
        self, application: Application, people: list[uuid.UUID], known_at: datetime, month: date
    ) -> tuple[list[uuid.UUID], F]:
        """Who is applying, the applicant first, and the input of ``RULE`` for the month, from
        what was true of ``people`` as known at ``known_at``. ``applicant`` is replaced for each
        person applying."""

    # -- reading and deciding -----------------------------------------------------------

    def get(self, application_id: uuid.UUID) -> tuple[Application, list[ApplicationPerson]]:
        application = self.session.scalar(
            select(Application).where(
                Application.id == application_id, Application.program == self.PROGRAM
            )
        )
        # Kinds of application may share a program: each knows its own by its answers.
        if application is None or not self._own(application):
            raise ApplicationNotFoundError(str(application_id))
        listed = self.session.scalars(
            select(ApplicationPerson)
            .where(ApplicationPerson.application_id == application_id)
            .order_by(ApplicationPerson.position)
        )
        return application, list(listed)

    def _owned(self) -> Any:
        """Whether an application is of this kind: as it says, or else, if it doesn't, because
        its applicant has this kind's answers."""
        answered = exists().where(
            PersonFact.person_id == Application.applicant_person_id,
            PersonFact.fact_type_code == self.ANSWERS,
        )
        if self.KIND is None:
            return answered
        return or_(Application.kind == self.KIND, and_(Application.kind.is_(None), answered))

    def _decided(self) -> Any:
        """The applications whose every person decided has a latest decision that passed or
        failed. ``unknown`` and ``pending_verification`` mean something is still missing."""
        latest = (
            select(
                Determination.application_id,
                Determination.person_id,
                Determination.outcome.label("outcome"),
            )
            .where(Determination.application_id.is_not(None))
            .ext(distinct_on(Determination.application_id, Determination.person_id))
            .order_by(
                Determination.application_id,
                Determination.person_id,
                Determination.created_at.desc(),
            )
            .subquery()
        )
        open_ = select(latest.c.application_id).where(
            latest.c.outcome.not_in([Outcome.PASS, Outcome.FAIL])
        )
        return select(latest.c.application_id).where(latest.c.application_id.not_in(open_))

    def undecided(self) -> list[Application]:
        """Every application of this kind that someone applying still waits on, oldest first."""
        return list(
            self.session.scalars(
                select(Application)
                .where(
                    Application.program == self.PROGRAM,
                    self._owned(),
                    Application.id.not_in(self._decided()),
                )
                .order_by(Application.application_date, Application.id)
            )
        )

    def list_applications(self, how: SsiApplicationListIn) -> Shown[SsiApplicationPage]:
        """A page of this kind of application, newest first. Each row shows only the
        applicant's legal name, the dates and whether it is decided."""
        decided = self._decided()
        base = select(Application).where(Application.program == self.PROGRAM, self._owned())
        if how.filed_from is not None:
            base = base.where(Application.application_date >= how.filed_from)
        if how.filed_to is not None:
            base = base.where(Application.application_date <= how.filed_to)
        if how.decided is True:
            base = base.where(Application.id.in_(decided))
        elif how.decided is False:
            base = base.where(Application.id.not_in(decided))
        total = self.session.scalar(select(func.count()).select_from(base.subquery())) or 0
        page = list(
            self.session.scalars(
                base.order_by(Application.application_date.desc(), Application.id)
                .offset((how.page - 1) * how.page_size)
                .limit(how.page_size)
            )
        )
        decided_ids = set(
            self.session.scalars(
                select(Application.id).where(
                    Application.id.in_([a.id for a in page]), Application.id.in_(decided)
                )
            )
        )
        names = self._names({a.applicant_person_id for a in page})
        rows = [
            SsiApplicationSummary(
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
        out = SsiApplicationPage(
            applications=rows, page=how.page, page_size=how.page_size, total=total
        )
        return Shown(out, [*page, *names.values()])

    def _names(self, people: set[uuid.UUID]) -> dict[uuid.UUID, PersonName]:
        """Each person's legal name today."""
        return {
            n.person_id: n
            for n in self.people.names.as_of(
                datetime.now(UTC).date(),
                where=(PersonName.person_id.in_(people),),
                name_use=NameUse.LEGAL,
            )
        }

    def as_recorded(self, application_id: uuid.UUID) -> Shown[SsiApplicationOut]:
        """The application's dates and its people, in the order listed, with whether each one
        applies, as recorded. Raises ``ApplicationNotFoundError``."""
        application, listed = self.get(application_id)
        facts = EvidenceReader(
            application.application_date,
            application.created_at,
            {p.person_id: p.ref for p in listed},
        )
        answers = {
            row.person_id: current_attributes(row)
            for row in facts.of_people(
                self.answers.facts, PersonFact.person_id, PersonFact.fact_type_code == self.ANSWERS
            )
        }
        names = self._names({p.person_id for p in listed})
        out = SsiApplicationOut(
            application_id=application.id,
            application_date=application.application_date,
            submitted_at=application.created_at,
            status=application.status,
            applicant=application.applicant_person_id,
            people=[
                SsiPersonOut(
                    person_id=p.person_id,
                    ref=p.ref,
                    given_name=names[p.person_id].given_name,
                    family_name=names[p.person_id].family_name,
                    applying=bool(answers.get(p.person_id, {}).get("applying")),
                )
                for p in listed
                if p.person_id in names
            ],
        )
        return Shown(out, [application, *listed, *facts.rows, *names.values()])

    def list_determinations(
        self, application_id: uuid.UUID
    ) -> Shown[list[SsiDeterminationSummary]]:
        """The decisions on the application, newest first: whom and which month each is about,
        and its outcome. Raises ``ApplicationNotFoundError``."""
        application, _ = self.get(application_id)
        rows = list(
            self.session.scalars(
                select(Determination)
                .where(Determination.application_id == application.id)
                .order_by(Determination.created_at.desc(), Determination.id)
            )
        )

        def month(row: Determination) -> date | None:
            found = row.dates.get("benefit_month") or row.dates.get("service_month")
            return date.fromisoformat(found) if found else None

        out = [
            SsiDeterminationSummary(
                determination_id=r.id,
                person_id=r.person_id,
                month=month(r),
                created_at=r.created_at,
                outcome=r.outcome,
                demo=r.demo,
            )
            for r in rows
        ]
        return Shown(out, list(rows))

    def _own(self, application: Application) -> bool:
        if application.kind is not None:
            return application.kind == self.KIND
        return (
            self.session.scalar(
                select(PersonFact.id)
                .where(
                    PersonFact.person_id == application.applicant_person_id,
                    PersonFact.fact_type_code == self.ANSWERS,
                )
                .limit(1)
            )
            is not None
        )

    def determine(
        self, application_id: uuid.UUID, month: date | None = None, received_on: date | None = None
    ) -> tuple[list[Determination], list[Granted]]:
        """Decide the month (by default the month of application) for each person applying,
        the applicant first, record each determination, and grant what those that passed give
        (``ssi_eligibility``). Raises ``ApplicationNotFoundError``, or ``CannotDecideError`` when
        the rules or their figures can't be used yet, a person's record was merged into another,
        someone else is deciding the same application, or a renewal is decided again after the
        90 days to send its form were over (``received_on``: the day it was received, if a worker
        knows it; #45)."""
        # Two at once would both try to grant the same people's eligibility.
        key = func.hashtextextended(str(application_id), 0)
        if not self.session.scalar(select(func.pg_try_advisory_xact_lock(key))):
            raise CannotDecideError(
                "already_being_decided", "The application is being decided right now. Try again."
            )
        application, listed = self.get(application_id)
        people = [p.person_id for p in listed]
        applied = application.application_date
        month = month or applied.replace(day=1)
        try:
            REGISTRY.select(self.RULE.id, applied)
        except RuleError as exc:
            raise CannotDecideError(
                "rules_not_in_force",
                f"There are no {self.TITLE} rules here for applications of {applied}",
            ) from exc
        if any(self.people.resolve(p).id != p for p in people):
            raise CannotDecideError(
                "person_merged", "The record of a person on it was merged into another"
            )
        known_at = self.session.scalars(select(func.now())).one()
        applying, facts = self.decision_input(application, people, known_at, month)
        reader = RenewalReader(self.session)
        today = known_at.astimezone(RHODE_ISLAND).date()
        for person in applying:
            self._may_reconsider(reader, application.id, person, month, today, received_on)
        # A month that renews someone's period asks for a renewal form when undecided (#45).
        renewal = reader.facts(application.id, list(applying), self.RULE.program, month)
        # Nobody is eligible after a confirmed death (#52: medicaid.alive).
        death = Deaths(self.session, self.people).facts(applying, known_at)
        rows = []
        for applicant in applying:
            try:
                row = self.determinations.determine(
                    self.RULE,
                    facts.model_copy(
                        update={"applicant": str(applicant), "renewal": renewal, "death": death}
                    ),
                    person_id=applicant,
                    dates=self.dates(applied, month, known_at),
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
            self.logged_determined(application.id, row.id)
        eligibility = SsiEligibility(self.determinations)
        granted = [g for row in rows for g in eligibility.grant(row, self.group(row))]
        return rows, granted

    def _may_reconsider(
        self,
        reader: RenewalReader,
        application_id: uuid.UUID,
        person: uuid.UUID,
        month: date,
        today: date,
        received_on: date | None,
    ) -> None:
        """Refuse to decide again a renewal that failed for want of its form once the days to
        send it after the coverage ended are over (42 CFR 435.916(a)(3)(iii); 210-RICR-30-00-3
        section 3.2; 210-RICR-40-00-2 section 2.9): a new application is needed then. What
        counts is when the form came, not when it is decided: the day a worker says it was
        received, or without one, anything about the person recorded in those days (the reading
        that favors the person; decision of 2026-12-21)."""
        ended = reader.ended_unanswered(application_id, person, month)
        if ended is None:
            return
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        try:
            days = int(params.get("medicaid.reconsideration_days", ended).number())
        except UnreviewedParameterError as exc:
            raise CannotDecideError(
                "parameters_not_reviewed",
                "A person has to review the policy figures before anything can be decided",
            ) from exc
        send_by = ended + timedelta(days=days)
        if today <= send_by:
            return
        if received_on is not None and received_on <= send_by:
            return
        people = list(self.people.records_of(person))
        if received_on is None and reader.recorded_between(people, ended, send_by):
            return
        raise CannotDecideError(
            "reconsideration_over",
            f"The coverage ended on {ended:%B %-d, %Y}, and the renewal form could be sent until "
            f"{send_by:%B %-d, %Y}. A new application is needed. If it came by then, give the "
            "day it was received.",
        )


class SsiApplicationService[B: SsiApplicationIn[Any], F: BaseModel](ApplicationService[B, F]):
    """An application decided by the SSI method: the applicant and their spouse. A subclass says
    what it records about a person beyond what all share, and how it reads its rule's input."""

    # Whether the spouse on it lives with the applicant (a living group), or is their spouse
    # wherever they live: the community spouse of someone in a nursing facility.
    SPOUSE_LIVES_WITH: ClassVar[bool] = True

    @abstractmethod
    def record_person(
        self, body: B, person: Any, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        """Record what this kind of application says about the person beyond what all of them
        share, and return its own answers about them (``applying`` is added)."""

    @abstractmethod
    def rule_input(self, read: Read, month: date) -> F:
        """The input of ``RULE`` for the month."""

    def _record(
        self, body: B, key: uuid.UUID | None, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        on = body.application_date
        said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=on)
        ids: dict[str, uuid.UUID] = {}
        for person in body.people:
            assert isinstance(person, ApplyingPersonIn)  # noqa: S101 (typed by the schema)
            row = self.people.create_person(
                said,
                on,
                NameIn(person.given_name, person.family_name),
                DemographicsIn(
                    person.birth_date, SexAtBirth.UNKNOWN, preferred_language=LANGUAGE_NOT_ASKED
                ),
            )
            who = ids[person.ref] = row.id
            self.record_ssn(who, person.ssn, said, on)
            self.record_status(who, person, said, on)
            if person.disabled:
                self.status.record_disability(
                    who, DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, said, on
                )
            answers = {"applying": person.applying, **self.record_person(body, person, who, said)}
            self.answers.record(
                who, self.ANSWERS, {k: v for k, v in answers.items() if v is not None}, said, on
            )
        if body.spouse is not None:
            couple = [ids[body.applicant], ids[body.spouse]]
            self.graph.relate(couple[0], couple[1], RelationshipType.SPOUSE, said, on)
            if self.SPOUSE_LIVES_WITH:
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
        application, listed = file_application(
            self.session,
            self.PROGRAM,
            on,
            body.applicant,
            [p.ref for p in body.people],
            ids,
            submission_key=key,
            digest=digest,
            kind=self.KIND,
        )
        self.logged_recorded(application.id)
        return application, listed, False

    def decision_input(
        self, application: Application, people: list[uuid.UUID], known_at: datetime, month: date
    ) -> tuple[list[uuid.UUID], F]:
        read = self.read(application, people, known_at, max(application.application_date, month))
        # Another program may take what this one can't count yet (one-application.md).
        if problem := income_problem(read.income, set(read.refs.values())):
            raise CannotDecideError("income_not_taken", f"Income on record is {problem}")
        on_ssi = {uuid.UUID(i.person) for i in read.income if i.type is IncomeType.SSI}
        waived = self.documents_waived(read.reader, on_ssi)
        immigration = self.immigration(read.reader, read.applying, waived)
        expecting = {
            row.person_id
            for row in read.reader.of_people(
                self.answers.facts,
                PersonFact.person_id,
                PersonFact.fact_type_code == PREGNANCY,
            )
        }
        # Children under 19 and pregnant people are covered whatever their status. Under 19 on
        # the first day counts for the month, the reading that favors the person.
        known = {
            str(p): {
                "age": age_on(read.born[p].date_of_birth, month) if p in read.born else None,
                "pregnant": p in expecting,
            }
            for p in read.applying
        }
        immigration = {
            ref: (immigration.get(ref) or StatusFacts()).model_copy(update=about)
            for ref, about in known.items()
        }
        facts = self.rule_input(read, month)
        return read.applying, facts.model_copy(update={"immigration": immigration})

    def read(
        self, application: Application, people: list[uuid.UUID], known_at: datetime, on: date
    ) -> Read:
        """What was true of ``people`` on ``on``, as known at ``known_at``."""
        facts = EvidenceReader(on, known_at, {p: str(p) for p in people})
        applicant = application.applicant_person_id
        answers = {
            row.person_id: current_attributes(row)
            for row in facts.of_people(
                self.answers.facts,
                PersonFact.person_id,
                PersonFact.fact_type_code == self.ANSWERS,
            )
        }
        applying = [p for p in people if answers.get(p, {}).get("applying")]
        applying.sort(key=lambda p: p != applicant)  # the applicant first
        spouse = self._spouse(facts, applicant)
        at_home = spouse if spouse is not None and spouse not in applying else None
        refs = {p: str(p) for p in [*applying, *([at_home] if at_home else [])]}
        return Read(
            reader=facts,
            on=on,
            applicant=applicant,
            applying=applying,
            at_home=at_home,
            refs=refs,
            answers=answers,
            born=facts.by_person(self.people.demographics),
            income=[
                ReportedIncome(
                    person=str(row.person_id),
                    type=row.income_type,
                    amount=row.amount,
                    frequency=row.frequency,
                    hours_per_week=row.hours_per_week,
                    business_expenses=row.business_expenses,
                    for_person=str(row.for_person_id) if row.for_person_id else None,
                    **_recorded(row),
                )
                for row in facts.of_people(self.finances.income, Income.person_id)
                if row.person_id in refs
            ],
            resources=self._resources(facts, refs),
            assets=self._assets(facts, refs),
            income_found=self._income_found(facts, refs),
        )

    def _spouse(self, facts: EvidenceReader, applicant: uuid.UUID) -> uuid.UUID | None:
        """The applicant's spouse on the application: if they live together, unless
        ``SPOUSE_LIVES_WITH`` is false."""
        ids = list(facts.refs)
        groups = facts.by_person(self.graph.living_members)
        mine = groups.get(applicant)
        for row in facts.read(
            self.graph.relationships,
            and_(Relationship.from_person_id.in_(ids), Relationship.to_person_id.in_(ids)),
            rel_type=RelationshipType.SPOUSE,
        ):
            # Only the applicant and their spouse can be on these applications.
            other = row.to_person_id if row.from_person_id == applicant else row.from_person_id
            theirs = groups.get(other)
            if not self.SPOUSE_LIVES_WITH:
                return other
            if mine and theirs and mine.living_group_id == theirs.living_group_id:
                return theirs.person_id  # type: ignore[no-any-return]
        return None

    def _income_found(self, facts: EvidenceReader, refs: dict[uuid.UUID, str]) -> IncomeData | None:
        """What wage data and SSA found for each of ``refs`` they were asked about: SSA's
        answer marks someone asked; wages are 0 unless wage data found some."""
        benefits = self._latest(facts, refs, BENEFIT_DATA)
        if not benefits:
            return None
        wages = self._latest(facts, refs, INCOME_DATA)
        people = []
        for person, row in benefits.items():
            paid = current_attributes(row)
            earned = wages.get(person)
            people.append(
                IncomeFoundFor(
                    person=refs[person],
                    social_security=Decimal(paid["social_security"]),
                    ssi=Decimal(paid["ssi"]),
                    **(
                        {
                            "wages": Decimal(current_attributes(earned)["monthly_amount"]),
                            "wage_source": earned.source,
                        }
                        if earned is not None
                        else {}
                    ),
                )
            )
        return IncomeData(people=people)

    def _assets(self, facts: EvidenceReader, refs: dict[uuid.UUID, str]) -> AssetData | None:
        """What the AVS found for each of ``refs`` it was asked about, the latest asking of
        each; an account found for two people is one account they own together."""
        latest = self._latest(facts, refs, ASSET_DATA)
        if not latest:
            return None
        owners: dict[str, list[str]] = {}
        balances: dict[str, Decimal] = {}
        for person, row in latest.items():
            for account, balance in current_attributes(row)["balances"].items():
                owners.setdefault(account, []).append(refs[person])
                balances[account] = Decimal(balance)
        return AssetData(
            asked=[refs[p] for p in latest],
            accounts=[AccountFound(owners=owners[a], balance=balances[a]) for a in sorted(owners)],
        )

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
        # Counting all of it would count what belongs to someone this application knows nothing
        # about. A spouse on the application who has moved out is not such a person.
        shares = facts.read(self.finances.ownership, ResourceOwnership.resource_id.in_(list(worth)))
        if any(share.person_id not in facts.refs for share in shares):
            raise CannotDecideError(
                "resource_not_taken",
                "Something on record is owned together with someone not on this application",
            )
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
