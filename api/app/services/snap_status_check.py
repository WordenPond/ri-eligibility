"""Asking SAVE about the immigration status of the noncitizens on a SNAP application (#43): 7 CFR
273.2(f)(1)(ii), (10); docs/architecture/snap-answers.md#electronic-status-checks.

Only noncitizens who said what their status is, and haven't proved it: citizenship is verified only
if it is questionable (273.2(f)(2)), and whoever declined to give a status, or doesn't want USCIS
asked, takes no part (273.2(f)(1)(ii)(A)). When SAVE confirms the status, the record is verified by
it, with the date SAVE gives. When it doesn't, the record stays as it is: the agency has to send
USCIS Form G-845, and nobody is delayed or denied over the status meanwhile ((f)(10)(iii)). A
worker records that the form was sent with ``uscis-check``; this never says so itself.

Every check is kept as the registered fact ``snap_status_check`` ((f)(10)(v)), apart from MAGI's
``status_check``, which begins a Medicaid reasonable opportunity period. Recording decides nothing.
Callers own the transaction and hold the application's lock (``alone``).
"""

from dataclasses import dataclass
from datetime import datetime

from app.core.logging import get_logger
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.status import CITIZEN_STATUSES
from app.notices.snap import RHODE_ISLAND
from app.schemas.snap_answers import ChangeIn, ImmigrationStatusAnswer, RecordKind
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.snap_answers import SnapAnswerService
from app.services.status_data import StatusDataClient

log = get_logger(__name__)


@dataclass(frozen=True)
class StatusChecked:
    """How many people were asked about, how many statuses SAVE confirmed, and how many couldn't
    be asked about for want of a Social Security number."""

    asked: int
    confirmed: int
    without_ssn: int


class SnapStatusCheck:
    def __init__(self, answers: SnapAnswerService, client: StatusDataClient) -> None:
        self.answers = answers
        self.client = client
        self.facts = PersonFactService(answers.session)

    def check(self) -> StatusChecked:
        """Raises the client's refusal; the caller must then roll back."""
        today = datetime.now(RHODE_ISLAND).date()
        asked = confirmed = without = 0
        for person in self.answers.people:
            on = self.answers.joined.get(person, self.answers.applied)
            held = {r.kind: r for r in self.answers.records.on(on) if r.person_id == person}
            record = held.get(RecordKind.IMMIGRATION_STATUS)
            if record is None or RecordKind.STATUS_DECLINED in held:
                continue
            # While Form G-845 is out (``checking``), its answer is what counts.
            if record.answers["status"] in CITIZEN_STATUSES or record.accepted or record.checking:
                continue
            number = self.answers.number_of(person, on)
            if number is None:
                without += 1
                continue
            found = self.client.status(self.answers.evidence.people.reveal_identifier(number))
            asked += 1
            result = "no_record" if found is None else "not_confirmed"
            if found is not None and found.status == record.answers["status"]:
                result = "confirmed"
                confirmed += 1
                said = ImmigrationStatusAnswer(status=found.status)
                if found.status_since is not None:
                    said = ImmigrationStatusAnswer(
                        status=found.status, granted_on=found.status_since
                    )
                self.answers.immigration_status(
                    person,
                    ChangeIn[ImmigrationStatusAnswer](
                        answers=said,
                        source="fdsh_vlp",
                        reported_on=today,
                        verified=True,
                        version=record.version,
                    ),
                )
            self.facts.record(
                person,
                "snap_status_check",
                {"asked_on": today.isoformat(), "found": result},
                Provenance(EvidenceSource.FDSH_VLP, VerificationStatus.VERIFIED, reported_on=today),
                on,
            )
        log.info("snap_status_checked", application_id=str(self.answers.application.id))
        return StatusChecked(asked, confirmed, without)
