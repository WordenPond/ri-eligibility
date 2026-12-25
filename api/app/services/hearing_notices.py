"""Give the notices about a fair hearing (#47): docs/architecture/appeals.md#notices."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.hearings import (
    HearingDecision,
    HearingDecisionText,
    HearingNotice,
    HearingNoticeKind,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.models.notices import DeliveryMethod
from app.models.person import NameUse, PersonName
from app.notices import Language, in_force, versions
from app.notices.hearing import (
    Appealed,
    HearingContacts,
    HearingDayNotice,
    HearingDecisionNotice,
    HearingWriter,
)
from app.notices.snap import RHODE_ISLAND, decided_on
from app.params import ParameterError, UnreviewedParameterError
from app.rules import REGISTRY, Program
from app.schemas.hearing_notice import HearingNoticeOut
from app.schemas.notice import CopyOut
from app.services.audit import audit_rows
from app.services.hearings import MERITS, HearingService
from app.services.notices import MEDICAID_WORDING, SNAP_WORDING, DeliveryError, NoNoticeError
from app.services.parameters import parameter_set
from app.services.person import PersonService
from app.services.representatives import Designation
from app.services.snap_applications import EvidenceReader

# Read at startup, so that a broken or missing file stops the deployment and not a notice.
WORDING = versions("hearing")


@dataclass(frozen=True)
class Written:
    out: HearingNoticeOut
    name: PersonName  # the record that the name in it comes from
    designations: list[PersonFact]  # whom it names as getting a copy
    about: HearingSchedule | HearingDecision
    text: HearingDecisionText | None  # what the hearing officer wrote


class HearingNoticeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.hearings = HearingService(session)

    def notice(
        self,
        hearing: HearingRequest,
        kind: HearingNoticeKind,
        language: Language,
        representative: uuid.UUID | None = None,
    ) -> Written:
        """The notice of the day set for a hearing, or of how it ended; or, with
        ``representative``, their copy. Raises ``NoNoticeError`` when there is none to give."""
        settings = get_settings()
        appealed = self.session.get(Determination, hearing.determination_id)
        assert appealed is not None  # noqa: S101 (a request names one on record)
        if appealed.demo and not settings.demo_mode:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "The decision was made in DEMO MODE, with policy figures nobody had reviewed",
            )
        about = self._about(hearing, kind, language)
        recorded = about.created_at.astimezone(RHODE_ISLAND).date()
        copies = self._copies(hearing, about, recorded)
        copy_for = next((d for d in copies if d.row.lineage_id == representative), None)
        if representative is not None and copy_for is None:
            raise NoNoticeError(
                "not_a_representative", "Nobody with this designation gets a copy of this notice"
            )
        name = self._name(hearing.person_id, recorded, about.created_at)
        params = parameter_set(
            self.session, as_of=about.created_at, allow_drafts=settings.demo_mode
        )
        wording = in_force(WORDING, recorded)
        contacts = HearingContacts(
            office_name=settings.notice_hearing_office_name,
            office_address=settings.notice_hearing_office_address,
            office_phone=settings.notice_hearing_office_phone,
            legal_aid_name=settings.notice_legal_aid_name,
            legal_aid_phone=settings.notice_legal_aid_phone,
        )
        shared = (hearing, _appealed(appealed), _full(name), params, wording, language, contacts)
        whose = _named(copy_for) if copy_for else None
        writer: HearingWriter
        text: HearingDecisionText | None = None
        if isinstance(about, HearingSchedule):
            writer = HearingDayNotice(about, *shared, representative=whose)
        else:
            text = self.hearings.texts(about.id).get(language.value)
            held = self._held(hearing, about)
            writer = HearingDecisionNotice(about, text, held, *shared, representative=whose)
        try:
            sections = writer.sections()
        except UnreviewedParameterError as exc:
            raise NoNoticeError(
                "parameters_not_reviewed",
                "A person has to review the policy figures in the notice first",
            ) from exc
        except ParameterError as exc:
            raise NoNoticeError(
                "parameters_missing", "A policy figure in the notice is not on record for its day"
            ) from exc
        demo = appealed.demo or bool(params.drafts_used)
        out = HearingNoticeOut(
            hearing_id=hearing.id,
            application_id=hearing.application_id,
            kind=kind,
            language=language,
            wording_version=wording.version,
            draft=wording.draft,
            demo=demo,
            dated=writer.dated,
            addressee=whose or _full(name),
            title=writer.title(),
            disclaimers=writer.disclaimers(demo),
            sections=sections,
            contacts=writer.contacts(),
            copies=[
                CopyOut(
                    representative=d.row.lineage_id,
                    name=d.value.name,
                    organization=d.value.organization,
                )
                for d in copies
            ],
        )
        return Written(out, name, [d.row for d in copies], about, text)

    def record_given(
        self,
        hearing: HearingRequest,
        kind: HearingNoticeKind,
        language: Language,
        method: DeliveryMethod,
        given_on: date | None = None,
        representative: uuid.UUID | None = None,
    ) -> HearingNotice:
        """Record that the notice was handed over or mailed on ``given_on`` (today in Rhode Island
        by default). Append-only. One given too late for the hearing is still recorded, since it
        is what happened: ``HearingService.told`` says that it was late."""
        self.hearings.lock(hearing)
        written = self.notice(hearing, kind, language, representative)
        now = self.session.scalars(select(func.now())).one()
        today = now.astimezone(RHODE_ISLAND).date()
        given = given_on or today
        if given > today:
            raise DeliveryError("a notice cannot be recorded as given in the future")
        if given < written.about.created_at.astimezone(RHODE_ISLAND).date():
            raise DeliveryError("a notice cannot be given before what it says was recorded")
        day = kind is HearingNoticeKind.SCHEDULED
        row = HearingNotice(
            hearing_request_id=hearing.id,
            kind=kind,
            hearing_schedule_id=written.about.id if day else None,
            hearing_decision_id=None if day else written.about.id,
            language=language.value,
            wording_version=written.out.wording_version,
            method=method,
            given_on=given,
            representative_lineage_id=representative,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return row

    def given(self, hearing: HearingRequest, kind: HearingNoticeKind) -> list[HearingNotice]:
        """Every record of the notice of the day set now, or of the decision that stands, the
        earliest first."""
        about: HearingSchedule | HearingDecision | None
        if kind is HearingNoticeKind.SCHEDULED:
            about = self.hearings.latest_schedule(hearing.id, conferences=False)
        else:
            about = self.hearings.decision(hearing.id)
        return self.hearings.notices(about) if about is not None else []

    def _about(
        self, hearing: HearingRequest, kind: HearingNoticeKind, language: Language
    ) -> HearingSchedule | HearingDecision:
        """What the notice tells of. Raises ``NoNoticeError`` when there is nothing to tell yet."""
        decision = self.hearings.decision(hearing.id)
        if kind is HearingNoticeKind.SCHEDULED:
            if decision is not None:
                raise NoNoticeError("already_decided", "The hearing is over")
            schedule = self.hearings.latest_schedule(hearing.id, conferences=False)
            if schedule is None:
                raise NoNoticeError("no_day_set", "No day was set for the hearing")
            if not schedule.location:
                raise NoNoticeError(
                    "place_missing", "The notice has to say where the hearing is, or how it is held"
                )
            return schedule
        if decision is None:
            raise NoNoticeError("hearing_not_decided", "The hearing is not decided")
        if decision.outcome in MERITS or decision.outcome is HearingOutcome.DISMISSED:
            written = self.hearings.texts(decision.id)
            if not written:
                raise NoNoticeError(
                    "decision_not_written", "The hearing officer has not written the decision"
                )
            if language.value not in written:
                raise NoNoticeError(
                    "not_translated",
                    "The hearing officer's words are not on record in this language",
                )
        return decision

    def _copies(
        self, hearing: HearingRequest, about: HearingSchedule | HearingDecision, on: date
    ) -> list[Designation]:
        """Who gets a copy: settled when the household is first given its notice, as in
        ``HearingService.told``."""
        given = [n for n in self.hearings.notices(about) if n.representative_lineage_id is None]
        before = min((n.created_at for n in given), default=None)
        now = self.session.scalars(select(func.now())).one()
        return self.hearings.copies_due(hearing, on, before or now)

    def _held(self, hearing: HearingRequest, decision: HearingDecision) -> date | None:
        """The day a household that did not appear should have."""
        if decision.outcome is not HearingOutcome.NO_SHOW:
            return None
        schedule = self.hearings.latest_schedule(hearing.id, conferences=False)
        if schedule is None:  # one recorded before a no-show needed a day
            raise NoNoticeError("no_day_set", "No day was set for the hearing")
        return schedule.scheduled_for.astimezone(RHODE_ISLAND).date()

    def _name(self, person_id: uuid.UUID, on: date, known_at: datetime) -> PersonName:
        evidence = EvidenceReader(on, known_at, {person_id: str(person_id)})
        names = evidence.by_person(PersonService(self.session).names, name_use=NameUse.LEGAL)
        found: PersonName | None = names.get(person_id)
        if found is None:
            raise NoNoticeError("name_missing", "The person who asked has no name on record")
        return found


def _appealed(row: Determination) -> Appealed:
    """What a notice says of the decision appealed. The rules involved (R.I. Gen. Laws
    42-35-9(b)(3)) are those of the rule that decided and of each reason it gave; never anything
    of the trace, which can hold federal tax information."""
    found = [
        rule.citation.source
        for rule in REGISTRY.versions(row.rule_id)
        if rule.version == row.rule_version
    ]
    if not row.fti:
        wordings = SNAP_WORDING if row.program is Program.SNAP else MEDICAID_WORDING
        reasons = in_force(wordings, decided_on(row)).reasons
        for code in row.reason_codes:
            found += [c.source for c in reasons[code].cite] if code in reasons else []
    month = row.dates.get("benefit_month") or row.dates["service_month"]
    return Appealed(decided_on(row), date.fromisoformat(month), tuple(dict.fromkeys(found)))


def _full(name: PersonName) -> str:
    parts = (name.given_name, name.middle_name, name.family_name, name.suffix)
    return " ".join(part for part in parts if part)


def _named(designation: Designation) -> str:
    value = designation.value
    return ", ".join(filter(None, [value.name, value.organization]))


__all__ = ["HearingNoticeService", "Written"]
