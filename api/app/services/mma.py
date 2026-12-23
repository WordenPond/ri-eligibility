"""The MMA file: everyone dually eligible for Medicare and Medicaid, sent to CMS (#52).

States must send CMS a file "identifying each full-benefit dual eligible individual enrolled in
the State for each month", with a dual eligible type code and institutional status, at least
monthly and, from April 1, 2022, with updates every business day (42 CFR 423.910(d); 85 FR
25510). CMS asks for partial duals too, and uses the file for Part D auto-enrollment, Extra Help
deeming and the phased-down State contribution (MAPD State User Guide v13.0, 11/19/2025, §4).

Two kinds of file, in the layout of the guide's §7 (180-byte records: header, details, trailer):

- **monthly:** a current-month record for everyone dual in the month (§4.1, §5.2);
- **daily:** a record for each month, from the current one back 36 months (the most CMS takes
  without the MMCO's approval, §5.2), whose status changed in what is on record since the last
  file: what is on record now, or ``N`` with the old code when someone is no longer dual then.

There is no connection to CMS, and there can't be one from this repository: the only client is
:class:`SyntheticCms`, which takes only synthetic Social Security numbers and refuses to run in
production. See docs/architecture/mma.md.
"""

import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Protocol

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.models.person import (
    IdentifierType,
    NameUse,
    PersonDemographic,
    PersonIdentifier,
    PersonName,
    SexAtBirth,
)
from app.rules.programs.snap.certification import add_months
from app.services.audit import default_audit_log
from app.services.dual_status import DualMonth, DualStatus, DualStatuses, Institutional, Timeline
from app.services.identifiers import is_synthetic_ssn
from app.services.person import PersonService

if TYPE_CHECKING:
    from app.services.buy_in import BuyInFile, BuyInRecord

# The USPS code of the State sending the file (Table 7-2, 7-4).
STATE = "RI"
RECORD_LENGTH = 180
# CMS processes records "up to 36 months of retroactivity from the current reporting month"
# without the MMCO's approval (§5.2, p. 85).
RETRO_MONTHS = 36
# A Social Security number the State doesn't know: nine 9s, which the guide's edits treat as no
# number ("a valid SSN (not 9-filled)", §5.4).
NO_SSN = "9" * 9
SEX = {SexAtBirth.MALE: "M", SexAtBirth.FEMALE: "F"}  # anything else is "U" (item 12)


class MmaRefusedError(Exception):
    """The MMA client would not take the file. The message never holds a value."""


@dataclass(frozen=True)
class MmaRecord:
    """One person's dual status for one month: a ``DET`` record (Table 7-3)."""

    person_id: uuid.UUID  # never sent: the State Medicaid ID (item 7) is left blank
    month: date
    eligible: bool  # item 3: N when someone who was dual that month no longer is
    mbi: str | None
    ssn: str | None
    given_name: str
    family_name: str
    middle_name: str | None
    suffix: str | None
    sex: str
    date_of_birth: date
    status: DualStatus
    institutional: Institutional

    def line(self) -> str:
        """The 180 bytes of the record. FPL (item 15) is 9, unknown: the guide says not to
        derive it from the dual code. Drug coverage (item 16) is always 9. The LIS items (18-29)
        apply to LIS records only and are blank."""
        return _fixed(
            "DET",
            f"{self.month:%m%Y}",
            "Y" if self.eligible else "N",
            _char(self.mbi or "", 15),
            "M" if self.mbi else " ",
            self.ssn or NO_SSN,
            _char("", 20),
            _char(self.given_name, 12),
            _char(self.family_name, 20),
            _char(self.middle_name or "", 15),
            _char(self.suffix or "", 4),
            self.sex,
            f"{self.date_of_birth:%m%d%Y}",
            self.status.value,
            "9",
            "9",
            self.institutional.value,
        )


@dataclass(frozen=True)
class MmaFile:
    kind: str  # "monthly" or "daily"
    created_on: date
    records: tuple[MmaRecord, ...]

    def lines(self) -> list[str]:
        """Header, details and trailer (Tables 7-2 to 7-4). "The header date must match the file
        date" (§7): both carry the month and year the file is made."""
        made = f"{self.created_on:%m%Y}"
        header = _fixed("MMA", STATE, made)
        trailer = _fixed("TRL", f"{len(self.records):08d}", STATE, made)
        return [header, *(r.line() for r in self.records), trailer]


def _char(value: str, width: int) -> str:
    """A text field: plain ASCII, left-justified, blank-filled, cut to its width."""
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return plain[:width].ljust(width)


def _fixed(*fields: str) -> str:
    """The fields one after another, blank-filled to the record's length."""
    line = "".join(fields)
    if len(line) > RECORD_LENGTH:  # pragma: no cover - every field is cut to its width
        raise ValueError("an MMA record is 180 bytes")
    return line.ljust(RECORD_LENGTH)


@dataclass(frozen=True)
class MmaReceipt:
    file_id: uuid.UUID
    accepted: int


class MmaClient(Protocol):
    def submit(self, file: MmaFile) -> MmaReceipt: ...


@dataclass
class SyntheticCms:
    """A stand-in for CMS's MMA intake and buy-in exchange that keeps what it is sent in memory.
    Every record must carry a synthetic Social Security number, so a real person can never be
    sent anywhere from here, and it refuses to run in production."""

    files: list[MmaFile] = field(default_factory=list)
    buy_in_files: list["BuyInFile"] = field(default_factory=list)

    def submit(self, file: MmaFile) -> MmaReceipt:
        self._refuse_real(file.records)
        self.files.append(file)
        return MmaReceipt(uuid.uuid4(), len(file.records))

    def submit_buy_in(self, file: "BuyInFile") -> MmaReceipt:
        """The State buy-in exchange's input file (``app/services/buy_in.py``)."""
        self._refuse_real(file.records)
        self.buy_in_files.append(file)
        return MmaReceipt(uuid.uuid4(), len(file.records))

    def _refuse_real(self, records: Sequence[MmaRecord] | Sequence["BuyInRecord"]) -> None:
        if get_settings().is_production:
            raise MmaRefusedError("The synthetic CMS does not run in production")
        if any(r.ssn is None or not is_synthetic_ssn(r.ssn) for r in records):
            raise MmaRefusedError("The synthetic CMS takes only synthetic Social Security numbers")


@dataclass(frozen=True)
class MmaSummary:
    """What was sent, in counts only: this is what may be logged and printed."""

    file_id: uuid.UUID
    kind: str
    month: date  # the current reporting month
    records: int
    ended: int  # N records: no longer dual in a month they were
    left_out: int  # dual, but not sent: CMS couldn't match them


# What leaves for CMS (Table 7-3). Field names only, never values.
DISCLOSED: Sequence[str] = (
    "given_name",
    "family_name",
    "middle_name",
    "suffix",
    "sex_at_birth",
    "date_of_birth",
    "value_ciphertext",
    "eligibility_group",
    "part",
)


class MmaFiles:
    def __init__(
        self, session: Session, client: MmaClient, people: PersonService | None = None
    ) -> None:
        self.session = session
        self.client = client
        self.people = people or PersonService(session)
        self.duals = DualStatuses(session, self.people)

    def monthly(self, on: date) -> MmaSummary:
        """The full file: a current-month record for everyone dual in the month of ``on``, as on
        record now (§4.1)."""
        month = on.replace(day=1)
        people = sorted(self.duals.people_in(month))
        timeline = self.duals.timeline(people, month, add_months(month, 1))
        found = [timeline.of(p, month) for p in people]
        return self._send("monthly", on, [(d, True) for d in found if d is not None], timeline)

    def daily(self, since: datetime, on: date) -> MmaSummary:
        """The day's changes: each month from the current one back ``RETRO_MONTHS`` whose status
        is not what was on record at ``since``, the time the last file was made (§4.1, §5.2).
        Changes older than that need the MMCO's approval and are not sent."""
        month = on.replace(day=1)
        first = add_months(month, -RETRO_MONTHS)
        people = sorted(self.duals.changed_since(since))
        timeline = self.duals.timeline(people, first, add_months(month, 1))
        changed: list[tuple[DualMonth, bool]] = []
        for person in people:
            at = first
            while at <= month:
                before, now = timeline.of(person, at, since), timeline.of(person, at)
                if now is not None and now != before:
                    changed.append((now, True))
                elif now is None and before is not None:
                    changed.append((before, False))
                at = add_months(at, 1)
        return self._send("daily", on, changed, timeline)

    def _send(
        self, kind: str, on: date, months: list[tuple[DualMonth, bool]], timeline: Timeline
    ) -> MmaSummary:
        """Write a record for each month, send the file, and record what was disclosed. Each
        number is decrypted through ``reveal_identifier``, which records that too."""
        ids = sorted({d.person_id for d, _ in months})
        people = self.people
        names = {
            n.person_id: n
            for n in people.names.as_of(
                on, where=(PersonName.person_id.in_(ids),), name_use=NameUse.LEGAL
            )
        }
        births = {
            d.person_id: d
            for d in people.demographics.as_of(on, where=(PersonDemographic.person_id.in_(ids),))
        }
        kinds = (IdentifierType.SSN, IdentifierType.MEDICARE_MBI)
        numbers: dict[tuple[uuid.UUID, IdentifierType], PersonIdentifier] = {
            (i.person_id, i.id_type): i
            for i in people.identifiers.as_of(
                on,
                where=(
                    PersonIdentifier.person_id.in_(ids),
                    PersonIdentifier.id_type.in_(kinds),
                ),
            )
        }
        revealed: dict[PersonIdentifier, str] = {}

        def reveal(person: uuid.UUID, kind: IdentifierType) -> str | None:
            row = numbers.get((person, kind))
            if row is None:
                return None
            if row not in revealed:
                revealed[row] = people.reveal_identifier(row)
            return revealed[row]

        records: list[MmaRecord] = []
        disclosed: dict[uuid.UUID, Base] = {}
        left_out = 0
        for dual, eligible in sorted(months, key=lambda m: (str(m[0].person_id), m[0].month)):
            person = dual.person_id
            name, birth = names.get(person), births.get(person)
            ssn, mbi = (
                reveal(person, IdentifierType.SSN),
                reveal(person, IdentifierType.MEDICARE_MBI),
            )
            # Item 6: "rejected if there is neither an SSN nor an identifier". The name and date of
            # birth are matched on, and the date of birth is required (§6.1.1, item 13).
            if name is None or birth is None or (ssn is None and mbi is None):
                left_out += 1
                continue
            records.append(
                MmaRecord(
                    person_id=person,
                    month=dual.month,
                    eligible=eligible,
                    mbi=mbi,
                    ssn=ssn,
                    given_name=name.given_name,
                    family_name=name.family_name,
                    middle_name=name.middle_name,
                    suffix=name.suffix,
                    sex=SEX.get(birth.sex_at_birth, "U"),
                    date_of_birth=birth.date_of_birth,
                    status=dual.status,
                    institutional=dual.institutional,
                )
            )
            used = [
                name,
                birth,
                *(r for r in (numbers.get((person, t)) for t in kinds) if r is not None),
                *timeline.segments.get(person, []),
                *timeline.medicare.get(person, []),
            ]
            disclosed |= {r.id: r for r in used}  # type: ignore[attr-defined]
        receipt = self.client.submit(MmaFile(kind, on, tuple(records)))
        default_audit_log().record_disclosure(self.session, list(disclosed.values()), DISCLOSED)
        return MmaSummary(
            file_id=receipt.file_id,
            kind=kind,
            month=on.replace(day=1),
            records=len(records),
            ended=sum(1 for r in records if not r.eligible),
            left_out=left_out,
        )
