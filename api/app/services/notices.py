"""Give the notice of a stored determination (#114): docs/architecture/snap-notice.md."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.person import NameUse, PersonName
from app.notices import Language, in_force, versions
from app.notices.snap import KINDS, RHODE_ISLAND, Contacts, SnapNotice, decided_on
from app.params import ParameterError, UnreviewedParameterError
from app.rules import Outcome
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import NoticeOut
from app.services.audit import audit_rows
from app.services.determinations import conclusions
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.services.snap_applications import EvidenceReader

# Read at startup, so that a broken or missing file stops the deployment and not a notice.
SNAP_WORDING = versions("snap")
# What an approval tells a household it gets, and for whom and how long. When a later decision on
# the same application changes any of it, the household needs a notice of that change (7 CFR
# 273.12(c), 273.13).
AMOUNTS = ("monthly_allotment", "initial_month_allotment")
TERMS = ("member_roles", "members_until", "certification_start", "certification_end")


class NoNoticeError(Exception):
    """There is no approval or denial notice of this determination."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class DeliveryError(Exception):
    """A notice cannot be recorded as given with the date asked for."""


@dataclass(frozen=True)
class Notice:
    out: NoticeOut
    names: list[PersonName]  # the records that the names in it come from


class NoticeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)

    def notice(self, row: Determination, language: Language) -> Notice:
        """The notice of a determination, the same each time it is asked for, and whom to call
        now. Raises ``NoNoticeError`` when there is none to give."""
        if row.rule_id != snap_eligibility.id or row.application_id is None:
            raise NoNoticeError(
                "not_a_snap_decision", "Only the decision on a SNAP application has a notice"
            )
        if row.outcome not in KINDS:
            raise NoNoticeError("not_decided", "The application is not decided yet")
        settings = get_settings()
        if row.demo and not settings.demo_mode:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "This was decided in DEMO MODE, with policy figures that nobody had reviewed",
            )
        if self._changes_benefits(row):
            raise NoNoticeError(
                "changes_benefits",
                "An earlier decision approved other benefits, so the household needs a notice of "
                "the change. There is none yet.",
            )
        names = self._names(row)
        written = SnapNotice(
            row,
            {str(n.person_id): _full(n) for n in names},
            parameter_set(self.session, as_of=row.params_as_of, allow_drafts=settings.demo_mode),
            in_force(SNAP_WORDING, decided_on(row)),
            language,
        )
        try:
            out = written.out(
                Contacts(
                    office_phone=settings.notice_office_phone,
                    legal_aid_name=settings.notice_legal_aid_name,
                    legal_aid_phone=settings.notice_legal_aid_phone,
                )
            )
        except UnreviewedParameterError as exc:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "A person has to review the policy figures in the notice first",
            ) from exc
        except ParameterError as exc:
            raise NoNoticeError(
                "parameters_missing",
                "A policy figure in the notice was not on record when this was decided",
            ) from exc
        return Notice(out, names)

    def record_given(
        self,
        row: Determination,
        language: Language,
        method: DeliveryMethod,
        given_on: date | None = None,
    ) -> NoticeDelivery:
        """Record that the household was given this notice, in this language, on ``given_on``
        (today in Rhode Island by default), and how. Rendering it first makes sure there is a
        notice to give (otherwise ``NoNoticeError``) and pins the wording version that went out,
        so what was given stays reproducible even after the words change. The whole household is
        named in the audit log. Append-only: a giving is never changed or undone."""
        out = self.notice(row, language).out
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        today = now.astimezone(RHODE_ISLAND).date()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        if given < decided_on(row):
            raise DeliveryError("a notice cannot be given before the decision was made")
        record = NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language=language.value,
            wording_version=out.wording_version,
            kind=out.kind,
            method=method,
            given_on=given,
            created_by=current_context().actor_id,
        )
        self.session.add(record)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [record])
        return record

    def deliveries(self, determination_id: uuid.UUID) -> list[NoticeDelivery]:
        """Every record of this determination's notice being given, earliest first."""
        return list(
            self.session.scalars(
                select(NoticeDelivery)
                .where(NoticeDelivery.determination_id == determination_id)
                .order_by(NoticeDelivery.given_on, NoticeDelivery.created_at)
            )
        )

    def _changes_benefits(self, row: Determination) -> bool:
        """Whether the application was approved before, for anything else than now. What was
        decided in DEMO MODE was never real, so it doesn't count for a real decision, nor the
        other way around."""
        approved = self.session.scalars(
            select(Determination)
            .where(
                Determination.application_id == row.application_id,
                Determination.rule_id == row.rule_id,
                Determination.outcome == Outcome.PASS,
                (func.cardinality(Determination.draft_parameters) > 0).is_(row.demo),
                Determination.params_as_of < row.params_as_of,
            )
            .order_by(Determination.params_as_of)
            .limit(1)
        ).first()
        return approved is not None and _granted(approved) != _granted(row)

    def _names(self, row: Determination) -> list[PersonName]:
        """Everyone's legal name on the day of the decision, as known when its evidence was
        read."""
        people = {p: str(p) for p in (row.person_id, *row.other_person_ids)}
        evidence = EvidenceReader(decided_on(row), row.evidence_as_of, people)
        names = evidence.by_person(self.people.names, name_use=NameUse.LEGAL)
        if names.keys() != people.keys():
            raise NoNoticeError("name_missing", "Someone on the application has no name on record")
        return list(names.values())


def _granted(row: Determination) -> list[Any]:
    found = conclusions(row)
    amounts = [Decimal(found.get(name, 0)) for name in AMOUNTS]
    return [*amounts, *(found.get(name) for name in TERMS)]


def _full(name: PersonName) -> str:
    parts = (name.given_name, name.middle_name, name.family_name, name.suffix)
    return " ".join(part for part in parts if part)


__all__ = ["DeliveryError", "NoNoticeError", "Notice", "NoticeService"]
