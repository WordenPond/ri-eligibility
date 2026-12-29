"""Record one application for several programs (#42): docs/architecture/one-application.md.

The household's people and facts are recorded once, as self-attested evidence, and the
application of each program asked for is filed about those same people. Each program then decides
its own application from the shared evidence, so what is proved or corrected for one counts for
all.

Callers own the transaction: everything is recorded, or nothing is.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationFiling, ApplicationPerson
from app.models.household import RelationshipType
from app.models.online_application import ApplicationSignature
from app.models.person import SexAtBirth
from app.models.status import DisabilitySource, DisabilityType, ImmigrationStatus
from app.rules import Program
from app.schemas.one_application import (
    FiledApplicationOut,
    FilingOut,
    Kind,
    OneApplicationIn,
    OnePersonIn,
    Part,
    SignatureOut,
    share_of,
)
from app.schemas.snap_application import PersonRefOut
from app.services.application_drafts import close_filed
from app.services.audit import audit_rows
from app.services.ead_applications import KINDS, EadApplicationService
from app.services.evidence import Provenance
from app.services.filing import file_application
from app.services.ltss_applications import LtssApplicationService
from app.services.magi_applications import MagiApplicationService
from app.services.msp_applications import MspApplicationService
from app.services.person import DemographicsIn, NameIn
from app.services.representatives import Representatives
from app.services.snap_applications import (
    DECLINED,
    LANGUAGE_NOT_ASKED,
    ApplicationNotFoundError,
    SnapApplicationService,
    SubmissionConflictError,
)
from app.services.ssi_applications import content_hash

log = get_logger(__name__)

PROGRAMS: dict[Kind, Program] = {
    "snap": Program.SNAP,
    "magi": Program.MAGI_MEDICAID,
    "ead": Program.NON_MAGI_MEDICAID,
    "ltss": Program.NON_MAGI_MEDICAID,
    "msp": Program.MSP,
}
ORDER = list(PROGRAMS)
KIND_OF: dict[Program, Kind] = {
    Program.SNAP: "snap",
    Program.MAGI_MEDICAID: "magi",
    Program.NON_MAGI_MEDICAID: "ead",  # filed here before LTSS could be: the only kind there was
    Program.MSP: "msp",
}


def kind_of(application: Application) -> Kind:
    return cast(Kind, application.kind) if application.kind else KIND_OF[application.program]


@dataclass(frozen=True)
class Filed:
    """A filing, and every row its response discloses, for the audit log."""

    out: FilingOut
    rows: list[Base]
    replayed: bool = False


class OneApplicationService:
    def __init__(
        self,
        session: Session,
        close_draft: Callable[[Session, uuid.UUID | None], None] = close_filed,
    ) -> None:
        """``close_draft``: what erases the draft saved with the filing's key, in its
        transaction (a worker's by default; an applicant's own when they file online)."""
        self.session = session
        self.close_draft = close_draft
        self.snap = SnapApplicationService(session)
        self.magi = MagiApplicationService(session)
        self.ead = EadApplicationService(session)
        self.ltss = LtssApplicationService(session)
        self.msp = MspApplicationService(session)
        # Any of them records what they all share.
        self.people, self.graph = self.magi.people, self.magi.graph
        self.status, self.finances = self.magi.status, self.magi.finances
        self.answers = self.magi.answers

    # -- writing ------------------------------------------------------------------------

    def submit(self, body: OneApplicationIn) -> Filed:
        """Record the filing, or return the one already recorded with the same
        ``submission_key``. Raises ``SubmissionConflictError`` when the key was used for other
        answers, and ``AddressNotUsableError`` or ``ResourceUseError`` as SNAP does."""
        key = body.submission_key
        digest = content_hash(body, [p.ssn for p in body.people])
        if key is not None and (existing := self._by_key(key)) is not None:
            return self._already(existing, digest)
        try:
            return self.read(self._record(body, digest).id)
        except IntegrityError:
            # Another attempt with the same key was recorded first; nothing of this one is kept.
            self.session.rollback()
            existing = self._by_key(key) if key is not None else None
            if existing is None:
                raise
            return self._already(existing, digest)

    def _by_key(self, key: uuid.UUID) -> ApplicationFiling | None:
        return self.session.scalar(
            select(ApplicationFiling).where(ApplicationFiling.submission_key == key)
        )

    def _already(self, existing: ApplicationFiling, digest: str) -> Filed:
        if existing.content_hash != digest:
            raise SubmissionConflictError(str(existing.id))
        found = self.read(existing.id)
        return Filed(found.out, found.rows, replayed=True)

    def _record(self, body: OneApplicationIn, digest: str) -> ApplicationFiling:
        on = body.application_date
        said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=on)
        ids = {person.ref: self._person(body, person, said) for person in body.people}
        self._household(body, ids, said)
        filing = ApplicationFiling(
            application_date=on,
            applicant_person_id=ids[body.applicant],
            created_by=current_context().actor_id,
            submission_key=body.submission_key,
            content_hash=digest if body.submission_key is not None else None,
        )
        self.session.add(filing)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [filing])
        self.close_draft(self.session, body.submission_key)  # a draft saved to finish later
        representatives = Representatives(self.session)
        for rep in body.representatives:  # checked with the rest of the application
            attributes = rep.model_dump(mode="json", exclude={"person", "disqualified_for_fraud"})
            source = EvidenceSource.SELF_ATTESTED
            representatives.record(ids[rep.person], attributes, source, False, on)
        for part in body.parts:
            self._own_answers(body, part, ids, said)
            application, _ = file_application(
                self.session,
                PROGRAMS[part.kind],
                on,
                part.applicant,
                part.people,
                ids,
                filing_id=filing.id,
                kind=part.kind if part.kind in (self.ead.KIND, self.ltss.KIND) else None,
            )
            log.info("application_recorded", application_id=str(application.id))
        return filing

    def _person(self, body: OneApplicationIn, person: OnePersonIn, said: Provenance) -> uuid.UUID:
        """The person, and what was said about them that any program may read."""
        on = body.application_date
        who = self.people.create_person(
            said,
            on,
            NameIn(person.given_name, person.family_name),
            DemographicsIn(
                person.birth_date,
                SexAtBirth(person.sex_at_birth or SexAtBirth.UNKNOWN),
                preferred_language=LANGUAGE_NOT_ASKED,
            ),
        ).id
        self.magi.record_ssn(who, person.ssn, said, on)
        if person.citizenship_status == "declined":  # never as a status that may be false
            self.answers.record(who, DECLINED, {"declined": True}, said, on)
        else:
            self.status.record_immigration_status(
                who,
                ImmigrationStatus(person.citizenship_status),
                said,
                on,
                status_granted_on=person.status_since,
                prior_status=person.prior_status,
                military_connection=person.military_connection,
            )
        if person.disabled:
            self.status.record_disability(
                who, DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, said, on
            )
        for finding in person.findings:
            self.status.record_disability(who, KINDS[finding.type], finding.found_by, said, on)
        if person.pregnancy is not None:
            expecting = {
                "expected_due_date": person.pregnancy.due_date.isoformat(),
                "number_expected": person.pregnancy.expected,
            }
            self.answers.record(who, "pregnancy", expecting, said, on)
        if person.school is not None and body.snap is None:  # else with SNAP's own answers
            school = person.school.model_dump(mode="json", exclude_none=True)
            self.answers.record(who, "student_status", school, said, on)
        self.msp.record_parts(person.medicare, who, said, on)
        voluntary = (
            ("phone", person.phone),
            ("race_ethnicity", person.race_ethnicity),
            ("functional_disability", person.disability_questions),
        )
        for code, answer in voluntary:
            given = answer.model_dump(mode="json", exclude_none=True) if answer else {}
            if given:  # a question left unanswered is no answer
                self.answers.record(who, code, given, said, on)
        return who

    def _household(
        self, body: OneApplicationIn, ids: dict[str, uuid.UUID], said: Provenance
    ) -> None:
        """Who they are to each other, who lives together, and what they have."""
        on = body.application_date
        for rel in body.relationships:
            a, b = ids[rel.a], ids[rel.b]
            if rel.kind == "parental_control":
                self.graph.set_parental_control(
                    child_id=b, controller_id=a, provenance=said, valid_from=on
                )
            else:
                self.graph.relate(a, b, RelationshipType(rel.kind), said, on)
        for group in body.living_together:
            self.graph.form_living_group([ids[r] for r in group], said, on)
        for i in body.income:
            expenses, hours = i.business_expenses, i.hours_per_week
            self.finances.record_income(
                ids[i.person],
                i.type,
                Decimal(i.amount),
                i.frequency,
                said,
                on,
                hours_per_week=None if hours is None else Decimal(hours),
                business_expenses=None if expenses is None else Decimal(expenses),
                for_person_id=None if i.for_person is None else ids[i.for_person],
            )
        for n, r in enumerate(body.resources or []):
            owners = {ids[o]: share_of(r.owners) for o in r.owners}
            self.snap.record_resource(n, r, owners, said, on, Decimal(r.owed or 0))

    def _own_answers(
        self, body: OneApplicationIn, part: Part, ids: dict[str, uuid.UUID], said: Provenance
    ) -> None:
        """What only this program asks."""
        on = body.application_date
        if part.kind == "snap":
            self.snap.record_meals(part.body, ids, said)
            self.snap.record_expenses(part.body, ids, said)
            self.snap.record_answers(part.body, ids, said)
            return
        if part.kind == "magi":
            for person in part.body.people:
                self.magi.record_answers(person, ids[person.ref], said, on)
            self.magi.record_taxes(part.body, ids, said)
            return
        if part.kind == "ltss":
            self.ltss.record_filed(part.body, ids, said)
            return
        for person in (p for p in body.people if p.ref in part.people):
            answers: dict[str, object] = {"applying": part.kind in person.applying_for}
            service = self.ead if part.kind == "ead" else self.msp
            if part.kind == "msp":
                answers |= self.msp.own_answers(
                    person.medicare, person.extra_help_filed_on, person.objected_to_msp_application
                )
            self.answers.record(
                ids[person.ref],
                service.ANSWERS,
                {k: v for k, v in answers.items() if v is not None},
                said,
                on,
            )

    # -- reading ------------------------------------------------------------------------

    def read(self, filing_id: uuid.UUID) -> Filed:
        """The filing and the applications it opened, in the order of ``PROGRAMS``, then as
        their applicants were listed. Raises ``ApplicationNotFoundError``."""
        filing = self.session.get(ApplicationFiling, filing_id)
        if filing is None:
            raise ApplicationNotFoundError(str(filing_id))
        applications = {
            a.id: a
            for a in self.session.scalars(
                select(Application).where(Application.filing_id == filing.id)
            )
        }
        listed = list(
            self.session.scalars(
                select(ApplicationPerson)
                .where(ApplicationPerson.application_id.in_(applications))
                .order_by(ApplicationPerson.position)
            )
        )
        on: dict[uuid.UUID, list[ApplicationPerson]] = {}
        for person in listed:
            on.setdefault(person.application_id, []).append(person)
        opened = sorted(
            applications.values(),
            key=lambda a: (ORDER.index(kind_of(a)), on[a.id][0].ref, a.id),
        )
        refs = {p.person_id: p.ref for a in opened for p in on[a.id]}  # the same on every read
        signed = self.session.get(ApplicationSignature, filing.id)
        out = FilingOut(
            filing_id=filing.id,
            application_date=filing.application_date,
            submitted_at=filing.created_at,
            people=[PersonRefOut(ref=ref, person_id=who) for who, ref in refs.items()],
            applications=[
                FiledApplicationOut(
                    kind=kind_of(a),
                    application_id=a.id,
                    applicant=a.applicant_person_id,
                    people=[p.person_id for p in on[a.id]],
                )
                for a in opened
            ],
            signature=None
            if signed is None
            else SignatureOut(
                signed_as=signed.signed_as,
                name=signed.signed_name,
                attestation=signed.attestation,
                language=signed.language,
                signed_at=signed.signed_at,
            ),
        )
        rows: list[Base] = [filing, *opened, *listed]
        return Filed(out, rows + ([signed] if signed is not None else []))
