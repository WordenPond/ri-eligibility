"""Answers a worker records on a Medicare Savings Program application after it was filed:
docs/architecture/msp-application.md#answers-after-filing.

What a decision asks for and nobody has answered: a person's Medicare, and the income and
resources of an Extra Help lead that came without them (#215). Recording decides nothing; the
worker decides again. An answer that contradicts a Medicare record on file is refused rather than
put over it: ending coverage someone has is a change, not a missing answer. What was on record
before stays in the history (bitemporal evidence). Callers own the transaction.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application, ApplicationPerson
from app.models.facts import PersonFact
from app.models.status import MedicareEntitlement, MedicarePart
from app.schemas.msp_application import (
    FiguresIn,
    MedicareAnswersIn,
    MspAnswersOut,
    MspPersonAnswersOut,
)
from app.services.evidence import Provenance
from app.services.facts import current_attributes
from app.services.msp_applications import MspApplicationService
from app.services.snap_applications import SOLE_OWNER
from app.services.ssi_applications import HALF, Shown

log = get_logger(__name__)

SOURCES = {
    "self_attested": (EvidenceSource.SELF_ATTESTED, VerificationStatus.UNVERIFIED),
    "document": (EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED),
    "cms_data": (EvidenceSource.CMS_MMA, VerificationStatus.VERIFIED),
}


class AnswerRefusedError(Exception):
    """An answer that can't be recorded: ``code`` and ``loc`` say why and where, never a
    value. ``not_found`` is true for someone who isn't on the application."""

    def __init__(
        self, code: str, loc: tuple[str, ...], message: str, *, not_found: bool = False
    ) -> None:
        super().__init__(message)
        self.code, self.loc, self.not_found = code, loc, not_found


@dataclass
class _Person:
    listed: ApplicationPerson
    parts: dict[MedicarePart, MedicareEntitlement]
    answers: PersonFact | None

    @property
    def said(self) -> dict[str, Any]:
        return current_attributes(self.answers) if self.answers is not None else {}


class MspAnswerService:
    def __init__(self, session: Any) -> None:
        self.session = session
        self.msp = MspApplicationService(session)

    # -- reading ----------------------------------------------------------------------------

    def _people(self, application: Application, listed: list[ApplicationPerson]) -> list[_Person]:
        """Each person's Medicare and answers true on the application date, as known now."""
        on, msp = application.application_date, self.msp
        found = []
        for person in listed:
            who = person.person_id
            parts = {row.part: row for row in msp.status.medicare.as_of(on, person_id=who)}
            answers = msp.answers.facts.as_of(on, person_id=who, fact_type_code=msp.ANSWERS)
            found.append(_Person(person, parts, answers[-1] if answers else None))
        return found

    def on_record(self, application_id: uuid.UUID) -> Shown[MspAnswersOut]:
        """What a decision reads about each person's Medicare, and whether the figures are
        reported. Raises ``ApplicationNotFoundError``."""
        application, listed = self.msp.get(application_id)
        people = self._people(application, listed)
        rows: list[Base] = [application, *listed]
        out = []
        for p in people:
            said, a = p.said, p.parts.get(MedicarePart.A)
            rows += [*p.parts.values(), *([p.answers] if p.answers is not None else [])]
            part_a = (
                ("premium_free" if a.premium_free else "bought")
                if a is not None
                else ("none" if said.get("without_part_a") else None)
            )
            out.append(
                MspPersonAnswersOut(
                    person_id=p.listed.person_id,
                    ref=p.listed.ref,
                    applying=bool(said.get("applying")),
                    part_a=part_a,
                    part_b=True if MedicarePart.B in p.parts else None,
                    part_b_immunosuppressive_only=said.get("part_b_immunosuppressive_only"),
                    may_buy_part_a_after_work=said.get("may_buy_part_a_after_work"),
                )
            )
        applicant = next(p for p in people if p.listed.person_id == application.applicant_person_id)
        figures = not applicant.said.get("figures_not_reported")
        result = MspAnswersOut(application_id=application.id, figures_reported=figures, people=out)
        return Shown(result, rows)

    # -- writing ----------------------------------------------------------------------------

    @staticmethod
    def _provenance(proof: str) -> Provenance:
        source, status = SOURCES[proof]
        today = datetime.now(UTC).date()
        return Provenance(
            source=source,
            verification_status=status,
            reported_on=today,
            change_reason="answered after filing",
        )

    def medicare(
        self, application_id: uuid.UUID, person_id: uuid.UUID, body: MedicareAnswersIn
    ) -> None:
        """Record one person's Medicare answers, from the application date. Raises
        ``ApplicationNotFoundError`` or ``AnswerRefusedError``."""
        application, listed = self.msp.get(application_id)
        person = next(
            (p for p in self._people(application, listed) if p.listed.person_id == person_id),
            None,
        )
        if person is None:
            raise AnswerRefusedError(
                "not_on_application",
                ("path", "person_id"),
                "Not on the application",
                not_found=True,
            )
        on, said = application.application_date, self._provenance(body.proof)
        status, parts = self.msp.status, person.parts
        answers = dict(person.said)
        a, b = parts.get(MedicarePart.A), parts.get(MedicarePart.B)
        if body.part_a in ("premium_free", "bought"):
            free = body.part_a == "premium_free"
            if a is None:
                a = status.record_medicare(person_id, MedicarePart.A, said, on, premium_free=free)
            else:
                self._prove(a, said, ("body", "part_a"), premium_free=free)
            answers.pop("without_part_a", None)
            answers.pop("may_buy_part_a_after_work", None)
        elif body.part_a == "none":
            if a is not None:
                raise AnswerRefusedError(
                    "on_record", ("body", "part_a"), "Part A is on record: ending it is a change"
                )
            answers["without_part_a"] = True
        if body.part_b is True and b is None:
            b = status.record_medicare(person_id, MedicarePart.B, said, on)
        elif body.part_b is True and b is not None:
            self._prove(b, said, ("body", "part_b"))
        elif body.part_b is False and b is not None:
            raise AnswerRefusedError(
                "on_record", ("body", "part_b"), "Part B is on record: ending it is a change"
            )
        if body.part_b_immunosuppressive_only is not None:
            if body.part_b_immunosuppressive_only and b is None:
                message = "Only someone with Part B has it for drugs alone"
                at = ("body", "part_b_immunosuppressive_only")
                raise AnswerRefusedError("answers_conflict", at, message)
            answers["part_b_immunosuppressive_only"] = body.part_b_immunosuppressive_only
        if body.may_buy_part_a_after_work is not None:
            if not answers.get("without_part_a"):
                message = "Only someone without Part A can buy it"
                raise AnswerRefusedError(
                    "answers_conflict", ("body", "may_buy_part_a_after_work"), message
                )
            answers["may_buy_part_a_after_work"] = body.may_buy_part_a_after_work
        self._answers(person, answers, said, on)
        log.info("msp_answers_recorded", application_id=str(application.id))

    def figures(self, application_id: uuid.UUID, body: FiguresIn) -> None:
        """Record the income and resources of an application filed without them, from the
        application date. Raises ``ApplicationNotFoundError`` or ``AnswerRefusedError``."""
        application, listed = self.msp.get(application_id)
        people = self._people(application, listed)
        applicant = next(p for p in people if p.listed.person_id == application.applicant_person_id)
        if not applicant.said.get("figures_not_reported"):
            message = "The application has its income and resources: changing them is a change"
            raise AnswerRefusedError("figures_on_record", ("body",), message)
        ids = {p.listed.ref: p.listed.person_id for p in people}
        used: list[tuple[tuple[str, ...], str]] = [
            (("body", "income", str(i), "person"), item.person)
            for i, item in enumerate(body.income)
        ]
        for i, owned in enumerate(body.resources):
            used += [
                (("body", "resources", str(i), "owners", str(j)), ref)
                for j, ref in enumerate(owned.owners)
            ]
        for where, ref in used:
            if ref not in ids:
                raise AnswerRefusedError("unknown_ref", where, "Not one of the people on it")
        on, said, finances = (
            application.application_date,
            self._provenance(body.proof),
            self.msp.finances,
        )
        for item in body.income:
            finances.record_income(
                ids[item.person],
                item.type,
                Decimal(item.amount),
                item.frequency,
                said,
                on,
                hours_per_week=None
                if item.hours_per_week is None
                else Decimal(item.hours_per_week),
                business_expenses=None
                if item.business_expenses is None
                else Decimal(item.business_expenses),
            )
        for owned in body.resources:
            share = SOLE_OWNER if len(owned.owners) == 1 else HALF
            finances.create_resource(
                owned.type, Decimal(owned.value), {ids[o]: share for o in owned.owners}, said, on
            )
        answers = dict(applicant.said)
        answers.pop("figures_not_reported")
        self._answers(applicant, answers, said, on)
        log.info("msp_figures_recorded", application_id=str(application.id))

    def _prove(
        self, row: MedicareEntitlement, said: Provenance, at: tuple[str, ...], **changes: Any
    ) -> None:
        """Correct a Medicare record with what was just answered, keeping what was proved: a
        record already verified is never made unverified. The same answer with no better proof
        changes nothing; a different one, unverified, against a verified record is refused."""
        verified = VerificationStatus.VERIFIED
        same = all(getattr(row, name) == value for name, value in changes.items())
        better = row.verification_status != verified and said.verification_status == verified
        if same and not better:
            return
        if not same and row.verification_status == verified != said.verification_status:
            message = "A verified Medicare record says otherwise: it changes only with proof"
            raise AnswerRefusedError("on_record", at, message)
        self.msp.status.medicare.correct(row.fact_id, said, **changes)

    def _answers(
        self, person: _Person, answers: dict[str, Any], said: Provenance, on: date
    ) -> None:
        """Correct the person's answers if they changed; earlier versions stay in history."""
        if answers == person.said:
            return
        clean = {k: v for k, v in answers.items() if v is not None}
        if person.answers is None:  # pragma: no cover - every person on it has answers
            self.msp.answers.record(person.listed.person_id, self.msp.ANSWERS, clean, said, on)
        else:
            self.msp.answers.correct(person.answers.fact_id, clean, said)
