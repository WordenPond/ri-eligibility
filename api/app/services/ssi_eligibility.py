"""Eligibility from the decisions on an MSP, EAD, LTSS or MAGI application (#231, #42): the
segments a decision that passed grants, and what a later one may change.

A decision that passes grants its month until ``period_end``, the end of the eligibility period
the rule worked out: a month before the month of application by itself, from that month on
until the renewal is due, and QI no later than the end of the calendar year. A later decision on
the same application keeps the renewal date of the period it falls in.

A decision only ever gives more here: it fills months that aren't covered and replaces a
lesser group (QDWI, QI, SLMB, QMB; EAD, LTSS), but never takes the place of a group that is as
good or better, from any application. One that fails, or gives less, is recorded and changes
nothing by itself. What actually takes something away is a separate step, gated on a notice of
adverse action at least `medicaid.adverse_action_days` ahead (42 CFR 431.206, 431.211): see
`MedicaidChanges` (#44, `app/services/medicaid_changes.py`), which reads what `grant` already
recorded and decides from it, deriving no eligibility rule of its own.

A grant that actually adds a period opens or continues a case for its person (#45, ADR 0008):
the determination's own application and person, by `CaseService.open_for`, since MSP/EAD/LTSS
can find a continuing case from existing `EligibilitySegment` history, without scanning prior
applications the way SNAP has to.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, cast

from sqlalchemy.dialects.postgresql import Range

from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.rules import Outcome, Program
from app.services.cases import CaseService
from app.services.determinations import DeterminationService, conclusions

# Each program's groups from the least to the most it gives.
RANKS: dict[Program, tuple[str, ...]] = {
    Program.MSP: ("qdwi", "qi", "slmb", "qmb"),
    Program.NON_MAGI_MEDICAID: ("ead", "ltss"),
    # Every MAGI group gives full Medicaid: none takes the place of another (#42).
    Program.MAGI_MEDICAID: (),
}
QI = "qi"


@dataclass(frozen=True)
class Granted:
    """A period a decision made someone eligible for: ``end`` is the first day after it."""

    person_id: uuid.UUID
    determination_id: uuid.UUID
    eligibility_group: str
    start: date
    end: date
    segment: EligibilitySegment


def rank(program: Program, group: str | None) -> int:
    """How much a group gives. One this module doesn't know outranks every other, so it is
    never replaced."""
    groups = RANKS[program]
    return groups.index(group) if group in groups else len(groups)


def _gaps(start: date, end: date, taken: list[tuple[date, date | None]]) -> list[tuple[date, date]]:
    """The parts of ``[start, end)`` outside every period in ``taken``."""
    gaps: list[tuple[date, date]] = []
    at = start
    for lower, upper in sorted(taken):
        if lower > at:
            gaps.append((at, min(lower, end)))
        if upper is None or upper >= end:
            return [g for g in gaps if g[0] < g[1]]
        at = max(at, upper)
    gaps.append((at, end))
    return [g for g in gaps if g[0] < g[1]]


def _start(segment: EligibilitySegment) -> date:
    """Its first day: every segment has one."""
    return cast(date, segment.period.lower)


class SsiEligibility:
    def __init__(self, determinations: DeterminationService) -> None:
        self.determinations = determinations
        self.cases = CaseService(determinations.session)

    def grant(self, row: Determination, group: str | None) -> list[Granted]:
        """Grant what ``row`` makes its person eligible for, in ``group``, and nothing that
        would take anything away."""
        values: dict[str, Any] = conclusions(row)
        ends = values.get("period_end")
        if row.outcome is not Outcome.PASS or row.demo or group is None or ends is None:
            return []
        month = date.fromisoformat(row.dates["benefit_month"])
        end = self._renewal(row, month, date.fromisoformat(ends))
        person, program = row.person_id, row.program
        better = [
            (_start(s), s.period.upper)
            for s in self.determinations.current(person, program, Range(month, end, bounds="[)"))
            if rank(program, s.eligibility_group) >= rank(program, group)
        ]
        granted = []
        for start, stop in _gaps(month, end, better):
            segment = self.determinations.grant(row, start, stop, group, person_id=person)
            granted.append(Granted(person, row.id, group, start, stop, segment))
        # The case opens or continues only once something was actually granted (#45, ADR 0008):
        # a decision that gives nothing new, because a better group already covers the period,
        # does not touch it.
        if granted and row.application_id is not None:
            application = self.determinations.session.get(Application, row.application_id)
            if application is not None:
                self.cases.continue_or_open(
                    program=program,
                    application=application,
                    person_id=person,
                    existing_case=self.cases.open_for(person, program),
                    renewal_due_date=end,
                )
        return granted

    def _renewal(self, row: Determination, month: date, end: date) -> date:
        """``end``, or sooner the renewal date of the period on record from the same application
        that the month falls in: the latest end of a segment from it that began by then. A month
        before the month of application, a period of its own, ends before any later month, and
        a QI period sets no renewal date for another group."""
        on_record = self.determinations.current(
            row.person_id, row.program, Range(date.min, None, bounds="[)")
        )
        due = [
            s.period.upper
            for s in on_record
            if s.eligibility_group != QI
            and _start(s) <= month
            and self.determinations.get(s.determination_id).application_id == row.application_id
        ]
        if not due or None in due:
            return end
        latest = max(d for d in due if d is not None)
        return min(end, latest) if latest > month else end
