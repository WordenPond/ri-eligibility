"""Give the notice of a SNAP restoration check (#171): docs/architecture/snap-restoration.md.

Written straight from the stored ``RestorationRecord``, the same every time it is asked for,
exactly as ``NoticeService`` writes the notice of a determination
(docs/architecture/snap-notice.md). Everything it says, including the lookback months, was
already worked out and stored when the check was made, so unlike a determination's notice it
never has a policy figure left to look up.
"""

import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.person import NameUse, PersonName
from app.models.restoration import RestorationRecord
from app.notices import Language, in_force, versions
from app.notices.snap_restoration import RestorationContacts, SnapRestorationNotice
from app.schemas.notice import ContactOut
from app.schemas.snap_restoration import RestorationNoticeOut
from app.services.person import PersonService
from app.services.snap_applications import EvidenceReader

RHODE_ISLAND = ZoneInfo("America/New_York")
SNAP_WORDING = versions("snap")


class NoRestorationNoticeError(Exception):
    """There is no notice of this restoration check to give."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class RestorationNotice:
    out: RestorationNoticeOut
    name: PersonName  # the record the addressee's name comes from, for the audit log


class RestorationNoticeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.people = PersonService(session)

    def get_on(self, application_id: uuid.UUID, restoration_id: uuid.UUID) -> RestorationRecord:
        """The restoration check, if it is on this application. Raises ``LookupError``
        otherwise."""
        row = self.session.scalars(
            select(RestorationRecord).where(
                RestorationRecord.id == restoration_id,
                RestorationRecord.application_id == application_id,
            )
        ).one_or_none()
        if row is None:
            raise LookupError(f"restoration {restoration_id} not found on {application_id}")
        return row

    def notice(self, row: RestorationRecord, language: Language) -> RestorationNotice:
        """The notice of this check, in ``language``. Raises ``NoRestorationNoticeError`` when
        the applicant has no name on record."""
        checked_on = row.created_at.astimezone(RHODE_ISLAND).date()
        settings = get_settings()
        wording = in_force(SNAP_WORDING, checked_on)
        name = self._name(row)
        addressee = _full(name)
        written = SnapRestorationNotice(
            row, wording.month(language, row.benefit_month), addressee, wording, language
        )
        out = RestorationNoticeOut(
            restoration_id=row.id,
            application_id=row.application_id,
            language=language,
            wording_version=wording.version,
            draft=wording.draft,
            demo=row.demo,
            dated=checked_on,
            addressee=addressee,
            title=written.title(),
            disclaimers=written.disclaimers(),
            sections=written.sections(),
            contacts=[
                ContactOut(label=c.label, name=c.name, phone=c.phone)
                for c in written.contacts(RestorationContacts(settings.notice_office_phone))
            ],
        )
        return RestorationNotice(out, name)

    def _name(self, row: RestorationRecord) -> PersonName:
        """The record of the applicant's legal name, true on the day the check was made (never
        before the application date, unlike ``benefit_month``, which can be earlier in the same
        month than the day the application was actually filed), as known then."""
        on = row.created_at.astimezone(RHODE_ISLAND).date()
        evidence = EvidenceReader(on, row.created_at, {row.person_id: str(row.person_id)})
        names = evidence.by_person(self.people.names, name_use=NameUse.LEGAL)
        found: PersonName | None = names.get(row.person_id)
        if found is None:
            raise NoRestorationNoticeError("name_missing", "The applicant has no name on record")
        return found


def _full(name: PersonName) -> str:
    parts = (name.given_name, name.middle_name, name.family_name, name.suffix)
    return " ".join(part for part in parts if part)


__all__ = ["NoRestorationNoticeError", "RestorationNotice", "RestorationNoticeService"]
