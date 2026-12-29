"""Answers a worker records on a long-term care application after it was filed (#42):
docs/architecture/ltss-application.md#answers-after-filing.

Someone who applies online can't know what the State's assessment will find, and may not know their
medical expenses or whether an asset given away years ago matters. What they leave open waits here
for a worker. A level of care seen in the State's assessment (``document``) is verified, which a
decision needs before it grants anything. Recording decides nothing; the worker decides again. What
was on record before stays in the history. Callers own the transaction.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import VerificationStatus
from app.models.application import Application, ApplicationPerson
from app.models.facts import PersonFact
from app.models.financial import ExpenseType, Frequency
from app.models.status import MedicareEntitlement, MedicarePart
from app.rules import ACCEPTED
from app.rules.programs.ltss.transfers import CareSetting
from app.schemas.ltss_application import (
    ExemptionIn,
    LtssAnswersIn,
    LtssAnswersOut,
    TransferOut,
    share_problems,
)
from app.schemas.snap_application import PersonRefOut
from app.services.evidence import Provenance
from app.services.facts import current_attributes
from app.services.ltss_applications import (
    LEVEL,
    TRANSFER,
    LtssApplicationService,
    _start,
    level_found,
    share_costs,
)
from app.services.msp_answers import SOURCES, AnswerRefusedError
from app.services.ssi_applications import Shown

log = get_logger(__name__)


def _shown(t: PersonFact) -> TransferOut:
    said = current_attributes(t)
    return TransferOut(
        id=t.fact_id,
        by=t.person_id,
        transferred_on=_start(t),
        equity_value=str(said["equity_value"]),
        exemption=said.get("exemption"),
        exemption_verified=said.get("exemption") is not None and t.verification_status in ACCEPTED,
    )


class LtssAnswerService:
    def __init__(self, session: Session) -> None:
        self.ltss = LtssApplicationService(session)

    # -- reading ----------------------------------------------------------------------------

    def _fact(self, who: uuid.UUID, code: str, on: date) -> PersonFact | None:
        found = self.ltss.answers.facts.as_of(on, person_id=who, fact_type_code=code)
        return found[-1] if found else None

    def _said(self, who: uuid.UUID, on: date) -> dict[str, Any]:
        fact = self._fact(who, self.ltss.ANSWERS, on)
        return current_attributes(fact) if fact is not None else {}

    def _parts(self, who: uuid.UUID, on: date) -> dict[MedicarePart, MedicareEntitlement]:
        return {row.part: row for row in self.ltss.status.medicare.as_of(on, person_id=who)}

    def on_record(self, application_id: uuid.UUID) -> Shown[LtssAnswersOut]:
        """What a decision reads and what is still open. Raises ``ApplicationNotFoundError``."""
        application, listed = self.ltss.get(application_id)
        on, who = application.application_date, application.applicant_person_id
        answers, level = self._fact(who, self.ltss.ANSWERS, on), self._fact(who, LEVEL, on)
        said = current_attributes(answers) if answers is not None else {}
        parts, spouse = self._parts(who, on), self._spouse(application, listed)
        a = parts.get(MedicarePart.A)
        none = bool(said.get("without_medicare"))
        given = self._given(listed, on)
        costs = [
            e
            for e in self.ltss.finances.expenses.as_of(on, person_id=who)
            if e.expense_type is ExpenseType.MEDICAL
        ]
        medical = said.get("medical_expenses")
        if not said.get("own_costs") and not said.get("medical_open"):
            medical = str(sum((e.amount for e in costs), Decimal(0)))
        out = LtssAnswersOut(
            application_id=application.id,
            applicant=who,
            spouse=spouse,
            people=[PersonRefOut(ref=p.ref, person_id=p.person_id) for p in listed],
            setting=CareSetting(said["setting"]),
            level_of_care=current_attributes(level)["level"] if level is not None else None,
            level_verified=level is not None
            and level.verification_status is VerificationStatus.VERIFIED,
            part_a=("premium_free" if a.premium_free else "bought")
            if a is not None
            else ("none" if none else None),
            part_b=True if MedicarePart.B in parts else (False if none else None),
            medical_expenses=medical,
            transfers=None if said.get("transfers_open") else [_shown(t) for t in given],
            share_answered=bool(said.get("share_answered")),
        )
        rows: list[Base] = [application, *listed, *parts.values(), *given, *costs]
        return Shown(out, rows + [f for f in (answers, level) if f is not None])

    def _given(self, listed: list[ApplicationPerson], on: date) -> list[PersonFact]:
        """What the people on it gave away, the earliest first."""
        facts = self.ltss.answers.facts
        rows = [
            t
            for p in listed
            for t in facts.as_of(on, person_id=p.person_id, fact_type_code=TRANSFER)
        ]
        return sorted(rows, key=lambda t: (_start(t), t.fact_id))

    def _spouse(self, application: Application, listed: list[ApplicationPerson]) -> Any:
        """How the spouse on it counts, if there is one."""
        others = [p.person_id for p in listed if p.person_id != application.applicant_person_id]
        if not others:
            return None
        said = self._said(others[0], application.application_date)
        return "applying" if said.get("applying") else "at_home"

    # -- writing ----------------------------------------------------------------------------

    def record(self, application_id: uuid.UUID, body: LtssAnswersIn) -> None:
        """Record the answers given, from the application date. Raises
        ``ApplicationNotFoundError`` or ``AnswerRefusedError``, and then nothing may be kept."""
        application, listed = self.ltss.get(application_id)
        on, who = application.application_date, application.applicant_person_id
        source, status = SOURCES[body.proof]
        said = Provenance(
            source=source,
            verification_status=status,
            reported_on=datetime.now(UTC).date(),
            change_reason="answered after filing",
        )
        fact = self._fact(who, self.ltss.ANSWERS, on)
        assert fact is not None  # noqa: S101 (every application is filed with them)
        before = {k: v for k, v in current_attributes(fact).items() if v is not None}
        answers = dict(before)
        if body.setting is not None:
            self._setting(body, answers)
        if body.level_of_care is not None:
            self._level(who, body, said, on)
        if body.part_a is not None or body.part_b is not None:
            self._medicare(who, body, answers, said, on)
        if body.medical_expenses is not None:
            self._medical(who, body.medical_expenses, answers, said, on)
        if body.transfers is not None:
            self._transfers(application, listed, body, said)
            answers.pop("transfers_open", None)
        if body.exemptions:
            self._exemptions(self._given(listed, on), body.exemptions, said)
        if body.share is not None:
            self._share(application, listed, body, answers, said)
        clean = {k: v for k, v in answers.items() if v is not None}
        if clean != before:
            self.ltss.answers.correct(fact.fact_id, clean, said)
        log.info("ltss_answers_recorded", application_id=str(application.id))

    @staticmethod
    def _setting(body: LtssAnswersIn, answers: dict[str, Any]) -> None:
        """Another setting asks other questions about the patient share, so it is answered
        again with it."""
        assert body.setting is not None  # noqa: S101 (called only with one)
        if body.setting == answers["setting"]:
            return
        if answers.get("share_answered") and body.share is None:
            message = "Answer the patient share's questions again for the new setting"
            raise AnswerRefusedError("answer_needed", ("body", "share"), message)
        answers["setting"] = body.setting.value

    def _level(self, who: uuid.UUID, body: LtssAnswersIn, said: Provenance, on: date) -> None:
        """What the assessment found. A finding already verified changes only with a document."""
        assert body.level_of_care is not None  # noqa: S101 (called only with one)
        found, level = level_found(body.level_of_care), self._fact(who, LEVEL, on)
        if level is None:
            self.ltss.answers.record(who, LEVEL, found, said, on)
            return
        verified = VerificationStatus.VERIFIED
        if level.verification_status is verified and said.verification_status is not verified:
            message = "A verified level of care is on record: it changes only with a document"
            raise AnswerRefusedError("on_record", ("body", "level_of_care"), message)
        self.ltss.answers.correct(level.fact_id, found, said)

    def _medicare(
        self,
        who: uuid.UUID,
        body: LtssAnswersIn,
        answers: dict[str, Any],
        said: Provenance,
        on: date,
    ) -> None:
        """Parts not on record yet. Ending one that is on record is a change, not an answer."""
        parts = self._parts(who, on)
        for part, name, no in (
            (MedicarePart.A, "part_a", body.part_a == "none"),
            (MedicarePart.B, "part_b", body.part_b is False),
        ):
            if no and part in parts:
                message = f"Part {part.value.upper()} is on record: ending it is a change"
                raise AnswerRefusedError("on_record", ("body", name), message)
        status = self.ltss.status
        if body.part_a in ("premium_free", "bought") and MedicarePart.A not in parts:
            free = body.part_a == "premium_free"
            status.record_medicare(who, MedicarePart.A, said, on, premium_free=free)
        if body.part_b and MedicarePart.B not in parts:
            status.record_medicare(who, MedicarePart.B, said, on)
        if body.part_b or body.part_a in ("premium_free", "bought"):
            answers.pop("without_medicare", None)
        elif body.part_a == "none" and body.part_b is False:
            answers["without_medicare"] = True

    def _medical(
        self, who: uuid.UUID, amount: str, answers: dict[str, Any], said: Provenance, on: date
    ) -> None:
        """Once only: a different amount later is a change."""
        if not answers.get("medical_open"):
            message = "The medical expenses are on record: another amount is a change"
            raise AnswerRefusedError("on_record", ("body", "medical_expenses"), message)
        answers.pop("medical_open")
        if answers.get("own_costs"):
            answers["medical_expenses"] = amount
        elif Decimal(amount) > 0:
            self.ltss.finances.record_expense(
                who, ExpenseType.MEDICAL, Decimal(amount), Frequency.MONTHLY, said, on
            )

    def _transfers(
        self,
        application: Application,
        listed: list[ApplicationPerson],
        body: LtssAnswersIn,
        said: Provenance,
    ) -> None:
        ids = {p.ref: p.person_id for p in listed}
        for i, t in enumerate(body.transfers or []):
            at = ("body", "transfers", str(i))
            if t.by not in ids:
                raise AnswerRefusedError("unknown_ref", (*at, "by"), "Not one of the people on it")
            if t.transferred_on > application.application_date:
                message = "Transferred after the application date"
                raise AnswerRefusedError("date_after_application", (*at, "transferred_on"), message)
            self.ltss.record_transfer(ids[t.by], t, said)

    def _exemptions(
        self, given: list[PersonFact], found: list[ExemptionIn], said: Provenance
    ) -> None:
        """Why something given away causes no penalty, or that a reason said doesn't hold."""
        on_record = {t.fact_id: t for t in given}
        for i, e in enumerate(found):
            row = on_record.get(e.transfer)
            if row is None:
                at = ("body", "exemptions", str(i), "transfer")
                raise AnswerRefusedError("unknown_ref", at, "Not given away by anyone on it")
            kept = {k: v for k, v in current_attributes(row).items() if v is not None}
            kept.pop("exemption", None)
            if e.exemption is not None:
                kept["exemption"] = e.exemption.value
            self.ltss.answers.correct(row.fact_id, kept, said)

    def _share(
        self,
        application: Application,
        listed: list[ApplicationPerson],
        body: LtssAnswersIn,
        answers: dict[str, Any],
        said: Provenance,
    ) -> None:
        """What the patient share needs, all of it at once and in place of what was said."""
        who, on = application.applicant_person_id, application.application_date
        applicant = next(p.ref for p in listed if p.person_id == who)
        setting = CareSetting(answers["setting"])
        for code, loc, message in share_problems(
            body.share,
            setting,
            on,
            people={p.ref for p in listed},
            applicant=applicant,
            spouse_at_home=self._spouse(application, listed) == "at_home",
        ):
            raise AnswerRefusedError(code, ("body", *map(str, loc)), message)
        if answers.get("share_answered") and not answers.get("own_costs"):
            message = "The patient share's answers are on record: another is a change"
            raise AnswerRefusedError("on_record", ("body", "share"), message)
        assert body.share is not None  # noqa: S101 (called only with one)
        share = body.share
        stay = next(iter(self.ltss.status.stays.as_of(on, person_id=who)), None)
        if stay is not None and share.facility is not None:
            message = "A stay is on record: another one is a change"
            raise AnswerRefusedError("on_record", ("body", "share", "facility"), message)
        kept = set(answers) & {"applying", "setting", "retroactive_from", "without_medicare"}
        kept |= set(answers) & {"own_costs", "medical_expenses", "medical_open", "transfers_open"}
        for name in set(answers) - kept:
            del answers[name]
        answers |= self.ltss.record_share(share, setting, who, said)
        answers |= share_costs(share, applicant)
