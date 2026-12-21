"""Give the notice of a stored determination (#114): docs/architecture/snap-notice.md."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.person import NameUse, PersonName
from app.notices import Language, in_force, versions
from app.notices.medicaid import KINDS as MEDICAID_KINDS
from app.notices.medicaid import PROGRAMS, MedicaidNotice
from app.notices.snap import KINDS, RHODE_ISLAND, Change, Contacts, SnapNotice, decided_on
from app.params import ParameterError, ParameterSet, UnreviewedParameterError
from app.rules.programs.magi.community_engagement import ASKED
from app.rules.programs.medicaid.renewal import ASKED as RENEWAL_ASKED
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.notice import NoticeOut
from app.services.audit import audit_rows
from app.services.determinations import conclusions
from app.services.medicaid_changes import MedicaidChanges
from app.services.medicaid_changes import NoChangeError as MedicaidNoChangeError
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.services.snap_applications import EvidenceReader
from app.services.snap_changes import NoChangeError as SnapNoChangeError
from app.services.snap_changes import SnapChanges

# Read at startup, so that a broken or missing file stops the deployment and not a notice.
SNAP_WORDING = versions("snap")
MEDICAID_WORDING = versions("medicaid")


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
        self.medicaid_changes = MedicaidChanges(session)

    def notice(self, row: Determination, language: Language) -> Notice:
        """The notice of a determination, the same each time it is asked for, and whom to call
        now. Raises ``NoNoticeError`` when there is none to give."""
        if row.fti:  # a printed notice must not repeat federal tax information (IRS Pub 1075)
            raise NoNoticeError(
                "uses_federal_tax_information",
                "This decision used federal tax information, which a notice may not repeat",
            )
        if row.rule_id in PROGRAMS and row.application_id is not None:
            # Not decided, a decision has a notice only when it asks for something: the notice of
            # noncompliance with community engagement (42 CFR 435.558(a)(1)), or a renewal form
            # (435.916(a)(3), #45).
            found = conclusions(row)
            waits = bool(found.get(ASKED)) or bool(found.get(RENEWAL_ASKED))
            if row.outcome not in MEDICAID_KINDS and not waits:
                raise NoNoticeError("not_decided", "The application is not decided yet")

            def medicaid(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
                wording = in_force(MEDICAID_WORDING, decided_on(row))
                change = self.medicaid_changes.change(row, params)
                base = self.medicaid_changes.baseline(row)
                renewed = base.determination if base is not None and base.renewal else None
                written = MedicaidNotice(
                    row, names, params, wording, language, change, renewed=renewed
                )
                return written.out(contacts), change

            return self._written(row, medicaid)
        if row.rule_id != snap_eligibility.id or row.application_id is None:
            raise NoNoticeError(
                "not_a_snap_decision", "Only the decision on an application has a notice"
            )
        # An application that is not decided yet has a notice of what is missing (#159). Not a
        # later month of one that was approved or denied.
        pending = row.outcome not in KINDS
        if pending and self.changes.decided_before(row):
            raise NoNoticeError("not_decided", "The application is not decided yet")

        def snap(names: dict[str, str], params: ParameterSet, contacts: Contacts) -> Any:
            written = SnapNotice(
                row,
                names,
                params,
                in_force(SNAP_WORDING, decided_on(row)),
                language,
                None if pending else self.changes.change(row, params),
            )
            return written.out(contacts), written.change

        return self._written(row, snap)

    def _written(
        self,
        row: Determination,
        write: Callable[[dict[str, str], ParameterSet, Contacts], tuple[NoticeOut, Change | None]],
    ) -> Notice:
        """A notice that ``write`` writes with everyone's name, the figures held when the
        decision was made, and whom to call now."""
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
        contacts = Contacts(
            office_phone=settings.notice_office_phone,
            legal_aid_name=settings.notice_legal_aid_name,
            legal_aid_phone=settings.notice_legal_aid_phone,
        )
        try:
            out, change = write({str(n.person_id): _full(n) for n in names}, params, contacts)
        except (SnapNoChangeError, MedicaidNoChangeError) as exc:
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
        return Notice(out, names, change)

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
        decision on the application."""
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
        medicaid = row.rule_id in PROGRAMS
        if out.kind in ("pending", "renewal"):
            # It gives the household its days from the day it is dated, and asks for what is
            # missing now (RICR 1.3.8(B)(1)(c); a renewal form, 42 CFR 435.916(a)(3)(i)(B)).
            if given > decided_on(row):
                raise DeliveryError(
                    "this notice gives the household its time to answer from the day it is "
                    "dated. Decide again for a notice dated today"
                )
            if self.changes.any_later(row, same_person=medicaid):
                raise NoNoticeError(
                    "decided_again",
                    "The application was decided again after this. Give the notice of the latest "
                    "decision.",
                )
        # Giving it once more, or in the other language, changes nothing.
        change = written.change if out.waits and not self.deliveries(row.id) else None
        if change:
            changes: MedicaidChanges | SnapChanges = (
                self.medicaid_changes if medicaid else self.changes
            )
            if not changes.is_latest(row):
                raise NoNoticeError(
                    "decided_again",
                    "The application was decided again after this. Give the notice of the latest "
                    "decision.",
                )
            # The household can ask that benefits go on until the day before they change.
            notice_days = timedelta(days=changes.notice_days(row))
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
            if medicaid:
                self.medicaid_changes.take_effect(row, change)
            else:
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
