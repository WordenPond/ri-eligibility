"""Dual eligible status: whether someone entitled to Medicare also has Medicaid, and of which
kind, month by month (#52).

CMS's codes (MAPD State User Guide v13.0, 11/19/2025, §5.7 and Table 7-3 item 14; MMCO,
"Technical Instructions to Utilize CMS Data on Dually Enrolled Beneficiaries", 10/03/2024):

| Code | Who | Benefit |
|---|---|---|
| 01 | QMB only | partial |
| 02 | QMB plus full Medicaid | full |
| 03 | SLMB only | partial |
| 04 | SLMB plus full Medicaid | full |
| 05 | QDWI | partial |
| 06 | QI | partial |
| 08 | other full-benefit dual: full Medicaid without QMB, SLMB, QDWI or QI | full |

09, 10, 99 and 00 are never sent on the MMA file (§5.7). The status is derived from what is on
record, never stored: an MSP segment (``qmb``, ``slmb``, ``qi``, ``qdwi``), any segment of full
Medicaid (``non_magi_medicaid``: EAD or LTSS; ``magi_medicaid``: every MAGI group, CHIP-funded
children included, since Rhode Island's CHIP is an expansion of Medicaid), and Medicare Part A or
B entitlement in the month. Nobody is dual after the month they died in (fact type ``death``,
docs/architecture/death.md). Without Medicare nobody is dual (42 CFR 423.772 "full-benefit dual
eligible individual"; SSA 1905(p)(1)(A)). The MMA file (``app/services/mma.py``) and the buy-in
exchange (``app/services/buy_in.py``) read it here; T-MSIS codes the same segments itself
(docs/architecture/mma.md).

Everything is read as known at a given time, so a daily file can compare what was on record when
the last file was made with what is on record now. See docs/architecture/mma.md.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.status import MedicareEntitlement, MedicarePart
from app.rules import Program
from app.rules.programs.ltss.transfers import INSTITUTIONS, CareSetting
from app.rules.programs.snap.certification import add_months
from app.services.deaths import CODE as DEATH
from app.services.person import PersonService
from app.services.ssi_eligibility import rank


class DualStatus(StrEnum):
    QMB_ONLY = "01"
    QMB_PLUS = "02"
    SLMB_ONLY = "03"
    SLMB_PLUS = "04"
    QDWI = "05"
    QI = "06"
    OTHER_FULL = "08"


# "Full-benefit dually eligible beneficiaries are dual-status codes: 02, 04, and 08" (§5.7).
FULL_BENEFIT = frozenset({DualStatus.QMB_PLUS, DualStatus.SLMB_PLUS, DualStatus.OTHER_FULL})


class Institutional(StrEnum):
    """MMA institutional status (Table 7-3 item 17): ``Y`` in a Medicaid-paid institution all
    month, ``H`` home and community-based services, ``N`` neither. Only a full-benefit dual can
    be ``Y`` or ``H`` (§6.3; 42 CFR 423.772; SSA 1902(q)(1)(B))."""

    INSTITUTION = "Y"
    HOME_AND_COMMUNITY = "H"
    NO = "N"


FULL_MEDICAID = (Program.MAGI_MEDICAID, Program.NON_MAGI_MEDICAID)
PROGRAMS = (Program.MSP, *FULL_MEDICAID)
LTSS = "ltss"


def dual_status(msp_group: str | None, full_medicaid: bool, medicare: bool) -> DualStatus | None:
    """The code for one month, or None when the person is not dual then.

    QI and QDWI exclude anyone otherwise eligible for Medicaid (SSA 1902(a)(10)(E)(iv),
    1905(s)(4)), so the record should never hold both. If it does, the full benefit is reported
    (08), the reading that favors the person: it deems them for full Extra Help."""
    if not medicare:
        return None
    if msp_group == "qmb":
        return DualStatus.QMB_PLUS if full_medicaid else DualStatus.QMB_ONLY
    if msp_group == "slmb":
        return DualStatus.SLMB_PLUS if full_medicaid else DualStatus.SLMB_ONLY
    if full_medicaid:
        return DualStatus.OTHER_FULL
    if msp_group == "qdwi":
        return DualStatus.QDWI
    if msp_group == "qi":
        return DualStatus.QI
    return None


@dataclass(frozen=True)
class DualMonth:
    """One person's dual status for one month. ``person_id`` is the surviving record."""

    person_id: uuid.UUID
    month: date
    status: DualStatus
    institutional: Institutional


def _known(recorded: Range[Any], at: datetime | None) -> bool:
    """Whether a row was what was on record at ``at`` (None: now). A retraction's closing
    version has an empty recorded period: it was never on record."""
    if recorded.isempty:
        return False
    if at is None:
        return recorded.upper is None
    lower = recorded.lower
    return (lower is None or lower <= at) and (recorded.upper is None or at < recorded.upper)


def _best_msp(segments: list[EligibilitySegment]) -> str | None:
    msp = [s.eligibility_group for s in segments if s.program is Program.MSP]
    return max(msp, key=lambda g: rank(Program.MSP, g), default=None)


def _overlaps(period: Range[date], month: date) -> bool:
    lower, upper = period.lower, period.upper
    return (lower is None or lower < add_months(month, 1)) and (upper is None or upper > month)


def _covers(period: Range[date], month: date) -> bool:
    """Every day of the month."""
    lower, upper = period.lower, period.upper
    return (lower is None or lower <= month) and (upper is None or upper >= add_months(month, 1))


@dataclass(frozen=True)
class Timeline:
    """What was on record, in every recorded version, for some people over some months: enough
    to work out their status as known at any time, without another query."""

    segments: dict[uuid.UUID, list[EligibilitySegment]]
    medicare: dict[uuid.UUID, list[MedicareEntitlement]]
    settings: dict[uuid.UUID, CareSetting | None]  # each LTSS determination's setting
    deaths: dict[uuid.UUID, list[PersonFact]] = field(default_factory=dict)

    def died_before(self, person: uuid.UUID, month: date, known_at: datetime | None) -> bool:
        """Whether, as on record at ``known_at``, the person died before ``month``: they are
        eligible through the month they died in, and nothing after (fact type ``death``)."""
        return any(
            _known(d.recorded_period, known_at)
            and d.valid_period.lower is not None
            and d.valid_period.lower < month
            for d in self.deaths.get(person, [])
        )

    def of(
        self, person: uuid.UUID, month: date, known_at: datetime | None = None
    ) -> DualMonth | None:
        """``person``'s status for ``month`` as on record at ``known_at`` (None: now)."""
        if self.died_before(person, month, known_at):
            return None
        segments = self.segments_in(person, month, known_at)
        medicare = bool(self.medicare_in(person, month, known_at))
        full = any(s.program in FULL_MEDICAID for s in segments)
        status = dual_status(_best_msp(segments), full, medicare)
        if status is None:
            return None
        return DualMonth(person, month, status, self._institutional(status, segments, month))

    def segments_in(
        self, person: uuid.UUID, month: date, known_at: datetime | None = None
    ) -> list[EligibilitySegment]:
        """The segments in force in some part of ``month``, as on record at ``known_at``."""
        return [
            s
            for s in self.segments.get(person, [])
            if _known(s.recorded_period, known_at) and _overlaps(s.period, month)
        ]

    def medicare_in(
        self, person: uuid.UUID, month: date, known_at: datetime | None = None
    ) -> list[MedicareEntitlement]:
        """The Medicare Part A and B records in force in some part of ``month``."""
        return [
            m
            for m in self.medicare.get(person, [])
            if _known(m.recorded_period, known_at) and _overlaps(m.valid_period, month)
        ]

    def msp_group(
        self, person: uuid.UUID, month: date, known_at: datetime | None = None
    ) -> str | None:
        """The best MSP group the person has in ``month``, if any, and none after the month they
        died in: what the buy-in exchange reads (``app/services/buy_in.py``)."""
        if self.died_before(person, month, known_at):
            return None
        return _best_msp(self.segments_in(person, month, known_at))

    def died_in(self, person: uuid.UUID, month: date) -> bool:
        """Whether, as on record now, the person died in ``month``."""
        return any(
            _known(d.recorded_period, None)
            and d.valid_period.lower is not None
            and d.valid_period.lower.replace(day=1) == month
            for d in self.deaths.get(person, [])
        )

    def _institutional(
        self, status: DualStatus, segments: list[EligibilitySegment], month: date
    ) -> Institutional:
        if status not in FULL_BENEFIT:
            return Institutional.NO
        settings = {
            self.settings.get(s.determination_id)
            for s in segments
            if s.program is Program.NON_MAGI_MEDICAID
            and s.eligibility_group == LTSS
            and _covers(s.period, month)
        }
        if settings & INSTITUTIONS:
            return Institutional.INSTITUTION
        if CareSetting.HOME_AND_COMMUNITY in settings:
            return Institutional.HOME_AND_COMMUNITY
        return Institutional.NO


class DualStatuses:
    def __init__(self, session: Session, people: PersonService | None = None) -> None:
        self.session = session
        self.people = people or PersonService(session)

    def people_in(self, month: date) -> set[uuid.UUID]:
        """Everyone with an MSP or full Medicaid segment on record now in ``month``: whoever
        could be dual then (surviving records)."""
        found = select(EligibilitySegment.person_id).where(
            EligibilitySegment.program.in_(PROGRAMS),
            func.upper_inf(EligibilitySegment.recorded_period),
            EligibilitySegment.period.overlaps(func.daterange(month, add_months(month, 1), "[)")),
        )
        return self._survivors(self.session.scalars(found))

    def changed_since(self, since: datetime) -> set[uuid.UUID]:
        """Everyone whose segments, Medicare Part A or B, or death were recorded or closed
        after ``since``: whose status may have changed for some month (surviving records)."""

        def after(recorded: Any) -> ColumnElement[bool]:
            return or_(func.lower(recorded) > since, func.upper(recorded) > since)

        segments = select(EligibilitySegment.person_id).where(
            EligibilitySegment.program.in_(PROGRAMS), after(EligibilitySegment.recorded_period)
        )
        medicare = select(MedicareEntitlement.person_id).where(
            MedicareEntitlement.part.in_((MedicarePart.A, MedicarePart.B)),
            after(MedicareEntitlement.recorded_period),
        )
        deaths = select(PersonFact.person_id).where(
            PersonFact.fact_type_code == DEATH, after(PersonFact.recorded_period)
        )
        return self._survivors(
            [
                *self.session.scalars(segments),
                *self.session.scalars(medicare),
                *self.session.scalars(deaths),
            ]
        )

    def timeline(self, survivors: Iterable[uuid.UUID], first: date, end: date) -> Timeline:
        """Every recorded version of what decides the status of ``survivors`` (and the records
        merged into them) for the months from ``first`` up to ``end``."""
        owner: dict[uuid.UUID, uuid.UUID] = {}
        for survivor in survivors:
            owner |= {record: survivor for record in self.people.records_of(survivor)}
        window = func.daterange(first, end, "[)")
        segments = self.session.scalars(
            select(EligibilitySegment).where(
                EligibilitySegment.person_id.in_(owner),
                EligibilitySegment.program.in_(PROGRAMS),
                EligibilitySegment.period.overlaps(window),
            )
        ).all()
        medicare = self.session.scalars(
            select(MedicareEntitlement).where(
                MedicareEntitlement.person_id.in_(owner),
                MedicareEntitlement.part.in_((MedicarePart.A, MedicarePart.B)),
                MedicareEntitlement.valid_period.overlaps(window),
            )
        ).all()
        by_segment: dict[uuid.UUID, list[EligibilitySegment]] = defaultdict(list)
        for s in segments:
            by_segment[owner[s.person_id]].append(s)
        by_medicare: dict[uuid.UUID, list[MedicareEntitlement]] = defaultdict(list)
        for m in medicare:
            by_medicare[owner[m.person_id]].append(m)
        ltss = {
            s.determination_id
            for s in segments
            if s.program is Program.NON_MAGI_MEDICAID and s.eligibility_group == LTSS
        }
        by_death: dict[uuid.UUID, list[PersonFact]] = defaultdict(list)
        for d in self.session.scalars(
            select(PersonFact).where(
                PersonFact.person_id.in_(owner), PersonFact.fact_type_code == DEATH
            )
        ):
            by_death[owner[d.person_id]].append(d)
        return Timeline(dict(by_segment), dict(by_medicare), self._settings(ltss), dict(by_death))

    def _settings(self, determinations: set[uuid.UUID]) -> dict[uuid.UUID, CareSetting | None]:
        """Where each LTSS decision's services are given: the setting it was decided on."""
        if not determinations:
            return {}
        rows = self.session.scalars(
            select(Determination).where(Determination.id.in_(determinations))
        )
        found: dict[uuid.UUID, CareSetting | None] = {}
        for row in rows:
            said = (row.input_snapshot or {}).get("setting")
            found[row.id] = CareSetting(said) if said in set(CareSetting) else None
        return found

    def _survivors(self, people: Iterable[uuid.UUID]) -> set[uuid.UUID]:
        return {self.people.resolve(p).id for p in set(people)}
