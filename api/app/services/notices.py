"""Give the notice of a stored determination (#114): docs/architecture/snap-notice.md."""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.person import NameUse, PersonName
from app.notices import Language, in_force, versions
from app.notices.medicaid import KINDS as MEDICAID_KINDS
from app.notices.medicaid import Contacts as MedicaidContacts
from app.notices.medicaid import MedicaidNotice
from app.notices.msp import msp as _msp_dispatch  # noqa: F401 (import registers its DISPATCH)
from app.notices.snap import KINDS, RHODE_ISLAND, Change, Contacts, SnapNotice, decided_on
from app.params import ParameterError, UnreviewedParameterError
from app.rules.programs.abd.ead_application import ead_application
from app.rules.programs.ltss.eligibility import ltss_application
from app.rules.programs.msp.application import msp_application
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import NoticeOut
from app.services.audit import audit_rows
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.services.snap_applications import EvidenceReader
from app.services.snap_changes import NoChangeError, SnapChanges

# Read at startup, so that a broken or missing file stops the deployment and not a notice.
SNAP_WORDING = versions("snap")
MEDICAID_WORDING = versions("medicaid")
# Every rule whose determination this shared framework writes a notice for (#44). Each is decided
# by the generic Determination model, the same way SNAP is (docs/architecture/determinations.md).
MEDICAID_RULE_IDS = frozenset({msp_application.id, ead_application.id, ltss_application.id})


class NoNoticeError(Exception):
    """There is no notice of this determination to give."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class DeliveryError(Exception):
    """A notice cannot be recorded as given with the date asked for."""


@dataclass(frozen=True)
class Notice:
    out: NoticeOut
    names: list[PersonName]  # the records that the names in it come from
    change: Change | None  # what it changes, when the application was approved before


class NoticeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)
        self.changes = SnapChanges(session)

    def notice(self, row: Determination, language: Language) -> Notice:
        """The notice of a determination, the same each time it is asked for, and whom to call
        now. Raises ``NoNoticeError`` when there is none to give.

        A SNAP determination (``snap.eligibility``) gets SNAP's own notice, with every amount,
        reason and what comes next (docs/architecture/snap-notice.md). A determination of MSP,
        Medicaid for elders and adults with disabilities, or long-term services and supports gets
        the shared Medicaid fair-hearing and advance-notice framework
        (docs/architecture/medicaid-notice.md), which does not yet have full per-program wording
        for every reason code. Anything else has no notice at all."""
        if row.fti:  # a printed notice must not repeat federal tax information (IRS Pub 1075)
            raise NoNoticeError(
                "uses_federal_tax_information",
                "This decision used federal tax information, which a notice may not repeat",
            )
        if row.application_id is None:
            raise NoNoticeError(
                "not_a_snap_decision", "Only the decision on an application has a notice"
            )
        if row.rule_id in MEDICAID_RULE_IDS:
            return self._medicaid_notice(row, language)
        if row.rule_id != snap_eligibility.id:
            raise NoNoticeError(
                "not_a_snap_decision", "Only the decision on a SNAP application has a notice"
            )
        return self._snap_notice(row, language)

    def _medicaid_notice(self, row: Determination, language: Language) -> Notice:
        if row.outcome not in MEDICAID_KINDS:
            raise NoNoticeError("not_decided", "The application is not decided yet")
        settings = get_settings()
        if row.demo and not settings.demo_mode:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "This was decided in DEMO MODE, with policy figures that nobody had reviewed",
            )
        names = self._names(row)
        written = MedicaidNotice(
            row,
            _full(names[0]),
            in_force(MEDICAID_WORDING, decided_on(row)),
            language,
        )
        out = written.out(
            MedicaidContacts(
                office_phone=settings.notice_office_phone,
                legal_aid_name=settings.notice_legal_aid_name,
                legal_aid_phone=settings.notice_legal_aid_phone,
            )
        )
        return Notice(out, names, None)

    def _snap_notice(self, row: Determination, language: Language) -> Notice:
        # An application that is not decided yet has a notice of what is missing (#159). Not a
        # later month of one that was approved or denied.
        pending = row.outcome not in KINDS
        if pending and self.changes.decided_before(row):
            raise NoNoticeError("not_decided", "The application is not decided yet")
        settings = get_settings()
        if row.demo and not settings.demo_mode:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "This was decided in DEMO MODE, with policy figures that nobody had reviewed",
            )
        names = self._names(row)
        params = parameter_set(
            self.session, as_of=row.params_as_of, allow_drafts=settings.demo_mode
        )
        try:
            written = SnapNotice(
                row,
                {str(n.person_id): _full(n) for n in names},
                params,
                in_force(SNAP_WORDING, decided_on(row)),
                language,
                None if pending else self.changes.change(row, params),
            )
            out = written.out(
                Contacts(
                    office_phone=settings.notice_office_phone,
                    legal_aid_name=settings.notice_legal_aid_name,
                    legal_aid_phone=settings.notice_legal_aid_phone,
                )
            )
        except NoChangeError as exc:
            raise NoNoticeError(exc.code, str(exc)) from exc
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
        return Notice(out, names, written.change)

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
        named in the audit log. Append-only: a giving is never changed or undone.

        A decision that reduces or ends benefits takes effect with this, on the day the notice
        names. So the household has to get it early enough, and it has to be about the latest
        decision on the application.

        Only a SNAP decision's notice can be recorded as given: nothing here tracks delivery of
        the shared Medicaid framework's notice yet (docs/architecture/medicaid-notice.md), a
        determination's own MSP, EAD or LTSS notice, or an eligibility group of its own (#44)."""
        if row.rule_id != snap_eligibility.id:
            raise NoNoticeError(
                "not_a_snap_decision", "Only the decision on a SNAP application has a notice"
            )
        if row.application_id is not None and not self.changes.lock(row.application_id):
            raise NoNoticeError(
                "already_being_decided", "The application is being decided right now. Try again."
            )
        written = self.notice(row, language)
        out = written.out
        now = self.session.scalar(select(func.now()))
        assert now is not None  # noqa: S101 (the database clock is never null)
        today = now.astimezone(RHODE_ISLAND).date()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        if given < decided_on(row):
            raise DeliveryError("a notice cannot be given before the decision was made")
        if out.kind == "pending":
            # It gives the household its days from the day it is dated, and asks for what is
            # missing now (RICR 1.3.8(B)(1)(c)).
            if given > decided_on(row):
                raise DeliveryError(
                    "this notice gives the household its time to answer from the day it is "
                    "dated. Decide again for a notice dated today"
                )
            if self.changes.any_later(row):
                raise NoNoticeError(
                    "decided_again",
                    "The application was decided again after this. Give the notice of the latest "
                    "decision.",
                )
        # Giving it once more, or in the other language, changes nothing.
        change = written.change if out.waits and not self.deliveries(row.id) else None
        if change:
            if not self.changes.is_latest(row):
                raise NoNoticeError(
                    "decided_again",
                    "The application was decided again after this. Give the notice of the latest "
                    "decision.",
                )
            # The household can ask that benefits go on until the day before they change.
            notice_days = timedelta(days=self.changes.notice_days(row))
            if given + notice_days >= change.effective:
                raise DeliveryError(
                    "it is too late to give this notice: the household needs "
                    f"{notice_days.days} days before its benefits change. Decide again for a "
                    "notice with a later date"
                )
        record = NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language=language.value,
            wording_version=out.wording_version,
            kind=out.kind,
            method=method,
            given_on=given,
            effective_on=out.effective_on,
            created_by=current_context().actor_id,
        )
        self.session.add(record)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [record])
        if change:
            self.changes.take_effect(row, change.effective, change.end)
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

    def _names(self, row: Determination) -> list[PersonName]:
        """Everyone's legal name on the day of the decision, as known when its evidence was
        read."""
        people = {p: str(p) for p in (row.person_id, *row.other_person_ids)}
        evidence = EvidenceReader(decided_on(row), row.evidence_as_of, people)
        names = evidence.by_person(self.people.names, name_use=NameUse.LEGAL)
        if names.keys() != people.keys():
            raise NoNoticeError("name_missing", "Someone on the application has no name on record")
        return list(names.values())


def _full(name: PersonName) -> str:
    parts = (name.given_name, name.middle_name, name.family_name, name.suffix)
    return " ".join(part for part in parts if part)


__all__ = ["DeliveryError", "NoNoticeError", "Notice", "NoticeService"]
