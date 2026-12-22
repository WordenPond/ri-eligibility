"""What a later decision on a SNAP application changes, and from when (#131, #157):
docs/architecture/snap-changes.md.

**Nothing gets worse without notice.** A decision that lowers or ends the benefits changes nothing
by itself. It takes effect once the household was given the notice of it, on the day the notice
names (7 CFR 273.13(a), 273.12(c)(2); 218-RICR-20-00-1 sections 1.13.1(D)(3), 1.14(B)). Any other
change takes effect the month after the decision (273.12(c)(1); RICR section 1.13.1(D)(2)).

**The certification period never gets shorter.** While a household stays eligible, the period it
was given may not be cut (7 CFR 273.10(f)(4); RICR sections 1.8(A)(1)(a), 1.24.8(B)(2)). So the end
of it stands, even if a later decision would have given a shorter one.

**A decision can be about a later month** of the certification period (#149), on the facts valid on
the first day of it. Then it changes nothing before that month.

**An approval before everything is verified is never cut.** It ends by itself after a month or two
(7 CFR 273.2(i)(4)(iii); RICR section 1.3.9(F)(4)). The next decision counts from the day after, so
it takes nothing away and leaves no month out.

All of this follows from the decisions on record and the notices given by the time of each one, so
the notice of a decision never changes.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.determinations import Determination
from app.models.notices import NoticeDelivery
from app.notices.snap import Change, decided_on, postponed, starts_on
from app.params import ParameterSet
from app.rules import Outcome
from app.rules.programs.snap.certification import add_months
from app.services.determinations import DeterminationService, conclusions
from app.services.hearings import HearingService
from app.services.parameters import parameter_set

# What an approval tells a household it gets, for whom, and what it has to report.
TERMS = ("member_roles", "members_until", "certification_start", "reporting")


@dataclass(frozen=True)
class Standing:
    """A decision that stands, from a day until the next one that does."""

    start: date
    row: Determination
    end: date  # the last day of the certification period, as it stands with this decision
    first: bool = False  # the approval of the application


class NoChangeError(Exception):
    """A decision changes nothing that the household could be told."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def month_of(row: Determination) -> date:
    """The month that a decision is about: the month of application, or a later one."""
    return date.fromisoformat(row.dates["benefit_month"])


def about_later(row: Determination) -> bool:
    """Whether a decision is about a month after its application's first one: the month of
    application, or a recertification's first month (#45)."""
    return month_of(row) > starts_on(row)


def granted(row: Determination, *, first_month: bool = True) -> list[Any]:
    """What a decision gives the household, but for how long. Nothing, if it was denied.
    ``first_month``: with the amount for the month of application."""
    if row.outcome is not Outcome.PASS:
        return []
    found = conclusions(row)
    amounts = ["monthly_allotment", *(["initial_month_allotment"] if first_month else [])]
    return [*(Decimal(found.get(name, 0)) for name in amounts), *(found.get(n) for n in TERMS)]


def last_day(row: Determination) -> date:
    """The last day of the certification period of an approval."""
    return date.fromisoformat(conclusions(row)["certification_end"])


def is_worse(new: Determination, old: Determination) -> bool:
    """Whether ``new`` reduces or ends what ``old`` gives."""
    if old.outcome is not Outcome.PASS:
        return False
    if new.outcome is not Outcome.PASS:
        return True
    now, before = (Decimal(conclusions(row)["monthly_allotment"]) for row in (new, old))
    return now < before


def _with(standing: Standing, row: Determination, start: date) -> Standing:
    """``row`` from ``start`` on, after ``standing``. The period may get longer, never shorter."""
    approved = row.outcome is Outcome.PASS
    return Standing(start, row, max(standing.end, last_day(row)) if approved else standing.end)


def _same(new: Standing, old: Standing) -> bool:
    """A decision about a later month says nothing about the month of application."""
    first = not (about_later(new.row) or about_later(old.row))
    return (granted(new.row, first_month=first), new.end) == (
        granted(old.row, first_month=first),
        old.end,
    )


def _waits(row: Determination, last: Standing) -> bool:
    """Whether the household has to be told before ``row`` takes the place of ``last``. Not after
    an approval before everything is verified: that is left to end by itself."""
    return is_worse(row, last.row) and not postponed(last.row)


def _too_late(new: Standing, last: Standing) -> bool:
    """Whether a change would only start after the certification period. After an approval before
    everything is verified, a denial still says that nothing follows."""
    if postponed(last.row) and new.row.outcome is not Outcome.PASS:
        return False
    return new.start > new.end


def month_after(day: date) -> date:
    return add_months(day.replace(day=1), 1)


class SnapChanges:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.determinations = DeterminationService(session)

    def lock(self, application_id: uuid.UUID) -> bool:
        """Whether this transaction is now the only one that decides about the application or
        records its notices. Waiting would not do: recorded time is when a transaction began,
        which may be before the other's."""
        key = func.hashtextextended(str(application_id), 0)
        return bool(self.session.scalar(select(func.pg_try_advisory_xact_lock(key))))

    def notice_days(self, row: Determination, params: ParameterSet | None = None) -> int:
        """How many days before a reduction the household has to be told, as held and in force
        when it was decided."""
        params = params or parameter_set(
            self.session, as_of=row.params_as_of, allow_drafts=get_settings().demo_mode
        )
        return int(params.get("snap.adverse_action.days", decided_on(row)).number("notice"))

    def check_month(self, row: Determination) -> None:
        """Make sure that a decision may be about its month. Raises ``NoChangeError`` if not.

        A later month is for a household that was approved, within its certification period, and
        has not begun: a decision changes nothing before the next month anyway. Once a later
        month was decided, an earlier one can't be, because what changed in between would be
        lost."""
        standing, month = self._standing(row), month_of(row)
        if standing and month < month_of(standing[-1].row):
            raise NoChangeError(
                "later_month_decided",
                f"{month_of(standing[-1].row):%B %Y} was already decided. Decide that month or a "
                "later one.",
            )
        if not about_later(row):
            return
        if not standing:
            raise NoChangeError(
                "not_approved_yet",
                "Only the month of application can be decided until the application is approved.",
            )
        if month <= decided_on(row):
            raise NoChangeError(
                "month_has_begun", "Decide for next month or a later one. This one has begun."
            )
        if month > standing[-1].end and postponed(standing[-1].row):
            raise NoChangeError(
                "proof_first",
                "This approval came before everything was verified. With the proof, decide "
                "the month of application again first.",
            )
        if month > standing[-1].end:
            raise NoChangeError(
                "period_over",
                "The certification period ends before that month. The household has to apply "
                "again.",
            )

    def change(self, row: Determination, params: ParameterSet | None = None) -> Change | None:
        """What ``row`` changes for a household that was approved before. None when it is the
        first approval, the same one again, or a denial of what was never approved.

        Raises ``NoChangeError`` when an earlier decision made the same change, or when the
        certification period is over before this one could take effect."""
        standing = self._standing(row)
        if not standing:
            return None
        last = standing[-1]
        worse, waits = is_worse(row, last.row), _waits(row, last)
        if _same(_with(last, row, last.start), last):
            if last.first and not about_later(row):
                return None
            raise NoChangeError(
                "same_as_before",
                "An earlier decision already made this change. The notice of that one tells the "
                "household.",
            )
        if waits:
            # The month after the one in which the notice period runs out.
            told = decided_on(row) + timedelta(days=self.notice_days(row, params))
            start = max(month_after(told), month_of(row))
        else:
            start = self._better_from(standing, row)
        new = _with(last, row, start)
        if _too_late(new, last):
            raise NoChangeError(
                "period_over",
                "The certification period ends before this could change anything. The household "
                "has to apply again.",
            )
        if row.outcome is not Outcome.PASS:
            kind: Literal["reduction", "termination", "change"] = "termination"
        else:
            kind = "reduction" if worse else "change"
        return Change(kind, last.row, start, new.end, last.end, waits)

    def decided(self, row: Determination) -> None:
        """Let a decision that was just made take effect, unless it takes something away. Then
        the household has to be told first, and nothing changes until the notice is recorded as
        given (``NoticeService.record_given``)."""
        standing = self._standing(row)
        if not standing:
            if row.outcome is Outcome.PASS:
                self.take_effect(row, starts_on(row), last_day(row))
            return
        last = standing[-1]
        if _same(_with(last, row, last.start), last):
            if last.first and not about_later(row):
                self.take_effect(row, last.start, last.end)
            return
        if _waits(row, last):
            return
        new = _with(last, row, self._better_from(standing, row))
        if not _too_late(new, last):
            self.take_effect(row, new.start, new.end)

    def take_effect(self, row: Determination, start: date, end: date) -> None:
        """Make the members eligible from ``start`` to ``end``, as ``row`` decided, and end from
        then on what an earlier decision on the application gave anyone. Nothing in DEMO MODE, and
        nothing for a person whose timely hearing request keeps their benefits going
        (``HearingService.pending_continuation``, 7 CFR 273.15(k), #47): the notice is still
        recorded as given, but the change itself waits for that person's hearing to be decided or
        withdrawn. Other household members a hearing wasn't asked for are unaffected."""
        if row.demo:
            return
        assert row.application_id is not None  # noqa: S101 (a notice is always about one)
        hearings = HearingService(self.session)
        found = conclusions(row)
        roles = found.get("member_roles", {}) if row.outcome is Outcome.PASS else {}
        for person in dict.fromkeys((row.person_id, *row.other_person_ids)):
            if hearings.pending_continuation(row.application_id, person, row.program):
                continue
            self.determinations.end(row, start, person_id=person)
            if roles.get(str(person)) != "member":
                continue
            until = date.fromisoformat(found["members_until"].get(str(person), end.isoformat()))
            if start <= min(until, end):
                self.determinations.grant(
                    row, start, min(until, end) + timedelta(days=1), person_id=person
                )

    def decided_before(self, row: Determination) -> bool:
        """Whether the application was approved or denied before ``row``."""
        earlier = self._decisions(row).where(
            Determination.params_as_of < row.params_as_of,
            Determination.outcome.in_([Outcome.PASS, Outcome.FAIL]),
        )
        return self.session.scalars(earlier.limit(1)).first() is not None

    def any_later(self, row: Determination, *, same_person: bool = False) -> bool:
        """Whether the application was decided again after ``row``, whatever the outcome; with
        ``same_person``, for the person ``row`` decides (a Medicaid application decides each
        person applying in a determination of their own)."""
        later = select(Determination.id).where(
            Determination.application_id == row.application_id,
            Determination.rule_id == row.rule_id,
            (func.cardinality(Determination.draft_parameters) > 0).is_(row.demo),
            Determination.params_as_of > row.params_as_of,
        )
        if same_person:
            later = later.where(Determination.person_id == row.person_id)
        return self.session.scalars(later.limit(1)).first() is not None

    def is_latest(self, row: Determination) -> bool:
        """Whether no decision on the application was made after ``row``."""
        later = self._decisions(row).where(Determination.params_as_of > row.params_as_of)
        return self.session.scalars(later.limit(1)).first() is None

    def _decisions(self, row: Determination) -> Select[Determination]:
        """The decisions on the same application, oldest first."""
        return self._on(row.application_id, row.rule_id, row.demo)

    @staticmethod
    def _on(application_id: uuid.UUID | None, rule_id: str, demo: bool) -> Select[Determination]:
        """The decisions on an application, oldest first. What was decided in DEMO MODE was never
        real, so it doesn't count for a real decision, nor the other way around."""
        return (
            select(Determination)
            .where(
                Determination.application_id == application_id,
                Determination.rule_id == rule_id,
                Determination.outcome.in_((Outcome.PASS, Outcome.FAIL)),
                (func.cardinality(Determination.draft_parameters) > 0).is_(demo),
            )
            .order_by(Determination.params_as_of)
        )

    def certified(
        self, application_id: uuid.UUID, rule_id: str, demo: bool, day: date, known_at: datetime
    ) -> date | None:
        """The last day of the certification period that the decisions on an application give the
        household on ``day``, as they stood at ``known_at``. None if they give none then: it was
        never approved, the period is over, or a termination took effect. ``demo``: the decisions
        made in DEMO MODE, or the others."""
        last = self.standing_on(application_id, rule_id, demo, day, known_at)
        approved = last is not None and last.row.outcome is Outcome.PASS
        return last.end if last and approved and day <= last.end else None

    def standing_on(
        self, application_id: uuid.UUID, rule_id: str, demo: bool, day: date, known_at: datetime
    ) -> Standing | None:
        """What the decisions on an application made of it on ``day``, as they stood at
        ``known_at``. None before the first approval that had taken effect by then (#171, for
        restoring benefits lost in a past month: ``app.services.snap_restoration``)."""
        decisions = self._on(application_id, rule_id, demo).where(
            Determination.created_at <= known_at
        )
        then = [s for s in self._stood(decisions, application_id, known_at) if s.start <= day]
        return then[-1] if then else None

    def _standing(self, row: Determination) -> list[Standing]:
        """The decisions that stood when ``row`` was made, by the day each takes effect. Empty if
        the application had not been approved."""
        earlier = self._decisions(row).where(Determination.params_as_of < row.params_as_of)
        return self._stood(earlier, row.application_id, row.created_at)

    def _stood(
        self, decisions: Select[Determination], application_id: uuid.UUID | None, at: datetime
    ) -> list[Standing]:
        """What these decisions on one application, oldest first, made of it by the day each takes
        effect, with the notices given before ``at``."""
        earlier = self.session.scalars(decisions).all()
        told = self._told(application_id, at)
        standing: list[Standing] = []
        for past in earlier:
            if not standing:
                if past.outcome is Outcome.PASS:
                    standing = [Standing(starts_on(past), past, last_day(past), first=True)]
                continue
            last = standing[-1]
            if _same(_with(last, past, last.start), last):
                continue
            if _waits(past, last):
                if past.id not in told:
                    continue  # the household was not told, so it changed nothing
                new = _with(last, past, told[past.id])
            else:
                new = _with(last, past, self._better_from(standing, past))
                if _too_late(new, last):
                    continue
            standing = [s for s in standing if s.start < new.start] + [new]
        return standing

    def _told(self, application_id: uuid.UUID | None, at: datetime) -> dict[uuid.UUID, date]:
        """From when each change that the household had been told about before ``at`` takes
        effect."""
        given = self.session.execute(
            select(NoticeDelivery.determination_id, NoticeDelivery.effective_on)
            .join(Determination, Determination.id == NoticeDelivery.determination_id)
            .where(
                Determination.application_id == application_id,
                NoticeDelivery.effective_on.is_not(None),
                NoticeDelivery.created_at < at,
            )
        )
        return {determination: day for determination, day in given if day is not None}

    def _better_from(self, standing: list[Standing], row: Determination) -> date:
        """The first month after the decision from which ``row`` takes nothing away, and never
        before the month that it is about. While a
        reduction that the household was told about has not started, it still gets more than
        that, and a decision in between must not end it early. After an approval before everything
        is verified, that is the day after it ends at the latest, also when it was decided later."""
        soonest = max(month_after(decided_on(row)), month_of(row))
        last = standing[-1]
        if postponed(last.row):
            after = last.end + timedelta(days=1)  # never before that month (``check_month``)
            return after if is_worse(row, last.row) else min(soonest, after)
        starts = [soonest, *(s.start for s in standing if s.start > soonest)]
        return next(
            start
            for start in starts
            if not is_worse(row, [s.row for s in standing if s.start <= start][-1])
        )


__all__ = ["NoChangeError", "SnapChanges", "granted", "is_worse", "last_day", "month_after"]
