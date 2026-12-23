"""What a later decision on an MSP, EAD, LTSS or MAGI application changes, and from when (#44):
docs/architecture/medicaid-notice.md.

**Nothing gets worse without notice.** 42 CFR 431.211 and 431.210(e) ask for a notice before
Medicaid is reduced or ended, and Rhode Island's own advance-notice period is longer than the
federal floor: 210-RICR-10-05-2 section 2.2.2(C) table row (f) reads "10 days beginning on the
fifth day after the date on the notice of intended action". Read as two periods stacked back to
back, both counted inclusively, that is at least 15 calendar days from the date of the notice to
the earliest day a reduction or termination may take effect (``medicaid.adverse_action_days``;
the regulation never states the total outright, and 14 is also a defensible reading -- see the
parameter file's own notes). A change that gives more, or that changes nothing a household
already has, takes effect by itself: ``ssi_eligibility.grant`` already does that.

**What counts as worse** is read from the eligibility group a decision would give, ranked by
``ssi_eligibility.RANKS``: for MSP, a lower-ranked group (QDWI below QI below SLMB below QMB) or
no group at all; for EAD and LTSS, which have one group each, only a failure where a pass stood
before. Every MAGI coverage group gives full Medicaid (``RANKS`` has none above another), so a MAGI
decision is worse only when it fails where a pass stood: moving between MAGI groups reduces
nothing, and is not an action (42 CFR 431.201). This reads the group and the outcome a
determination already recorded -- it derives no new eligibility rule of its own.

**A renewal is a decision on the month a period ends** (42 CFR 435.916): nothing granted covers
that month, so the coverage a renewal takes away is the period that ends as the month begins, from
the same application or another on the same case (``Baseline.renewal``). Failing, or passing in a
group that gives less, it is a termination or a reduction from that month, or, when its notice
cannot be given in time, from the first month the notice period allows; until then the period
goes on (``DeterminationService.continue_until``).

**The exceptions to advance notice (42 CFR 431.213) and the fraud-shortened notice (431.214)**:
only the first is detected, a confirmed death (431.213(a); ``medicaid.alive``, #52). A decision
that fails for it ends the coverage from the month decided, without waiting for a notice period;
its notice is still recorded as given before it takes effect. Every other notice states the
general rule.

**Continued coverage during a hearing** (431.230, 210-RICR-10-05-2 section 2.2.2(A)(1)) is
enforced the same way a notice recorded too late already is: ``take_effect`` does nothing while
``HearingService.pending_continuation`` finds a timely hearing request, with continuation elected
and not yet decided against the household (``docs/architecture/appeals.md``, #47). The notice is
still recorded as given -- that is a fact about what the household was told, not about whether the
change may proceed -- only the reduction or termination itself is held up.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.determinations import Determination, EligibilitySegment
from app.notices.medicaid import PROGRAMS
from app.notices.snap import Change, decided_on
from app.params import ParameterSet
from app.rules import Outcome, Program
from app.rules.programs.medicaid.death import DECEASED
from app.rules.programs.snap.certification import add_months
from app.services.cases import CaseService
from app.services.determinations import DeterminationService, conclusions
from app.services.hearings import HearingService
from app.services.medicaid_renewals import renews
from app.services.parameters import parameter_set
from app.services.ssi_eligibility import SsiEligibility, rank

# EAD and LTSS have one group each; MSP's and MAGI's own conclusions say which one a decision
# found.
FIXED_GROUP = {"ead": "ead", "ltss": "ltss"}
FOUND_GROUP = {"msp": "msp_group", "magi": "coverage_group"}


class NoChangeError(Exception):
    """A decision changes nothing that the household could be told."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def month_after(day: date) -> date:
    return add_months(day.replace(day=1), 1)


def group_of(row: Determination) -> str | None:
    """The eligibility group ``row`` would give: the program's own group once a decision has
    passed (an MSP group once one was found), or ``None`` on a failure or a pending decision."""
    if row.outcome is not Outcome.PASS:
        return None
    program = PROGRAMS[row.rule_id]
    fixed = FIXED_GROUP.get(program)
    if fixed is not None:
        return fixed
    found = conclusions(row).get(FOUND_GROUP[program])
    return str(found) if found is not None else None


def is_worse(program: Program, new_group: str | None, old_group: str | None) -> bool:
    """Whether ``new_group`` gives less than ``old_group`` (or nothing at all), ranked as
    ``ssi_eligibility.RANKS`` ranks a program's groups. Nothing is worse than nothing.

    ``rank(program, None)`` means something different there (an unknown group, assumed better
    than every other so it is never replaced): here ``None`` means a failure, which gives nothing
    and so is always worse than any real group, never better."""
    if old_group is None:
        return False
    if new_group is None:
        return True
    return rank(program, new_group) < rank(program, old_group)


@dataclass(frozen=True)
class Baseline:
    """The eligibility a person has for a program and month, from an earlier decision on the
    same application."""

    segment: EligibilitySegment
    determination: Determination
    group: str | None
    renewal: bool = False  # the period that ends as the month decided begins (a renewal)


class MedicaidChanges:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.determinations = DeterminationService(session)

    def notice_days(self, row: Determination, params: ParameterSet | None = None) -> int:
        """How many days before a reduction or termination the household has to be told, as held
        and in force when the decision was made."""
        params = params or parameter_set(
            self.session, as_of=row.params_as_of, allow_drafts=get_settings().demo_mode
        )
        return int(params.get("medicaid.adverse_action_days", decided_on(row)).number())

    def baseline(self, row: Determination) -> Baseline | None:
        """What an earlier decision on the same application granted this person for this
        program and month, as it stood the moment ``row`` was decided. None if nothing did: there
        is nothing for this decision to take away.

        Read as of ``row.created_at``, never from today's live segments
        (``DeterminationService.segments``, bitemporal): a later decision's own notice may since
        have taken effect and changed what is on record now, but that must not change what an
        earlier decision's own notice says. The notice of one decision never changes (as for
        SNAP, ``snap_changes.py``)."""
        if row.application_id is None:
            return None
        month = date.fromisoformat(row.dates["benefit_month"])
        for segment in self.determinations.segments(row.person_id, row.program, row.created_at):
            lower, upper = segment.period.lower, segment.period.upper
            if lower is None or lower > month or (upper is not None and upper <= month):
                continue
            determination = self.determinations.get(segment.determination_id)
            if determination.application_id == row.application_id and determination.id != row.id:
                return Baseline(segment, determination, segment.eligibility_group)
        return self._renewed(row, month)

    def _renewed(self, row: Determination, month: date) -> Baseline | None:
        """The period a decision of ``month`` renews: one that ends with its term as the month
        begins, granted on the same application or on another of the same case. None if there is
        none. As ``medicaid_renewals.RenewalReader.renewed``, but as it stood when ``row`` was
        decided."""
        assert row.application_id is not None  # noqa: S101 (baseline checks it)
        linked = CaseService(self.session).applications(row.application_id, row.person_id)
        for segment in self.determinations.segments(row.person_id, row.program, row.created_at):
            if segment.period.upper != month or segment.ended_by_determination_id is not None:
                continue  # a period cut short by a decision isn't renewed
            determination = self.determinations.get(segment.determination_id)
            if determination.id == row.id or not renews(determination, month):
                continue  # itself, or a month before the application: nothing to renew
            if determination.application_id in linked:
                return Baseline(segment, determination, segment.eligibility_group, renewal=True)
        return None

    def change(self, row: Determination, params: ParameterSet | None = None) -> Change | None:
        """What ``row`` changes for a person whose month is already covered by an earlier
        decision on the same application. None when it gives at least as much as stands: then
        ``ssi_eligibility.grant`` already took effect by itself, and there is nothing more to
        tell the household here. Since ``baseline`` reads the state as it stood when ``row`` was
        decided, this always answers the same for the same ``row`` (``_written``), whether or not
        its notice, or a later decision's, has since been given.

        Raises ``NoChangeError`` when what was granted ends on its own before the notice period
        could run out: there is nothing more to tell the household."""
        if row.outcome not in (Outcome.PASS, Outcome.FAIL):
            return None  # not decided: it takes nothing away
        base = self.baseline(row)
        if base is None:
            return None
        new_group = group_of(row)
        if not is_worse(row.program, new_group, base.group):
            return None
        month = date.fromisoformat(row.dates["benefit_month"])
        if DECEASED in row.reason_codes:
            # A confirmed death: the notice may be sent no later than the date of action
            # (42 CFR 431.213(a)), so nothing waits for a notice period. The coverage ends from
            # the month decided, the first after the death, however long ago that was.
            start = month
        else:
            start = month_after(decided_on(row) + timedelta(days=self.notice_days(row, params)))
        end = base.segment.period.upper
        assert end is not None  # noqa: S101 (ssi_eligibility.grant always sets a renewal date)
        kind: Literal["reduction", "termination"] = (
            "termination" if new_group is None else "reduction"
        )
        if base.renewal:  # from the month renewed, or once the household can have been told
            return Change(kind, base.determination, max(end, start), end, end, waits=True)
        if start >= end:
            raise NoChangeError(
                "period_over",
                "What was granted ends on its own before the notice period would run out. "
                "Nothing more to tell the household here.",
            )
        return Change(kind, base.determination, start, end, end, waits=True)

    def take_effect(self, row: Determination, change: Change) -> None:
        """Make ``change`` happen: end what an earlier decision on the application gave from
        ``change.effective`` on, and grant the lesser group ``row`` gives, if any, into the gap
        this opens (``ssi_eligibility.SsiEligibility.grant``, the same way a first approval is
        granted). Nothing in DEMO MODE, and nothing while a timely hearing request keeps benefits
        going (``HearingService.pending_continuation``, #47): the notice is still recorded as
        given, but the change itself waits for the hearing to be decided or withdrawn."""
        if row.demo:
            return
        assert row.application_id is not None  # noqa: S101 (a notice is always about one)
        if HearingService(self.session).pending_continuation(
            row.application_id, row.person_id, row.program
        ):
            return
        base = self.baseline(row)
        if base is not None and base.renewal:
            # What the renewal gives, if anything, was granted when it was decided: the period
            # renewed goes on only while its notice could not yet take effect.
            if change.effective > change.end:
                renewed = [
                    s
                    for s in self.determinations.segments(row.person_id, row.program)
                    if s.determination_id == base.determination.id and s.period.upper == change.end
                ]
                for segment in renewed:  # as on record now, if nothing changed it since
                    self.determinations.continue_until(segment, change.effective, ended_by=row)
            return
        self.determinations.end(row, change.effective, person_id=row.person_id)
        SsiEligibility(self.determinations).grant(row, group_of(row))

    def is_latest(self, row: Determination) -> bool:
        """Whether no decision of the same rule on the application was made after ``row``."""
        later = select(Determination.id).where(
            Determination.application_id == row.application_id,
            Determination.rule_id == row.rule_id,
            Determination.person_id == row.person_id,
            (func.cardinality(Determination.draft_parameters) > 0).is_(row.demo),
            Determination.params_as_of > row.params_as_of,
        )
        return self.session.scalars(later.limit(1)).first() is None


__all__ = [
    "Baseline",
    "MedicaidChanges",
    "NoChangeError",
    "group_of",
    "is_worse",
    "month_after",
]
