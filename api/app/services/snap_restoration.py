"""Restore SNAP benefits lost in a past month (7 CFR 273.17; 218-RICR-20-00-1 section 1.19, #171):
docs/architecture/snap-restoration.md.

A worker asks to check one past benefit month of a decided application. Nothing here runs by
itself inside ``determine``: a worker asks explicitly, because restoration looks backward on
purpose, which every guard in ``SnapChanges.check_month`` exists to forbid for an ordinary
decision (losing track of what changed in between). ``check`` evaluates ``snap.eligibility``
again for that month directly through :class:`DeterminationService`, with today's evidence, and
compares the result with what actually stood. Calling it this way, instead of
``SnapDeterminationService.determine``, is deliberate: nothing here changes eligibility, ends an
earlier decision, or asks for a notice, so none of those guards apply, and the one made is
recorded for its own sake (``RestorationRecord``), never as a decision on the application.

**What is restored, and what is not** (218-RICR-20-00-1 section 1.19(A), (D); 7 CFR 273.17(a)):
benefits lost through the agency's error, a reversed disqualification, or the agency's failure to
act within the days 7 CFR 273.12(c)(1)(i) gives it on a reported change that would have raised the
benefit. Not benefits lost through the household's own fault: not reporting a change that would
have helped, not giving verification without good cause, or its own mistaken information. The
system has no worker-asserted fault flag; fault is read from the evidence trail. A fact that was
on record, reported or verified by the day of the decision it would have changed, was the
agency's to use and didn't decide the month correctly: that is the agency's error. A fact that
came onto the record only after that decision was the household's to give sooner, unless the
change is one the household need not report, or a reversed intentional-violation disqualification,
which is never the household's fault either way.

Only one case is covered: the application's SNAP household is the same at the time of the loss
as now, so there is one determination to compare with another. 273.17(g) and section 1.19(I) also
cover a household that changed since the loss, restoring to whichever one now holds a majority of
its members then, or else the one with its head of household then. This system does not yet track
household membership changes across time (no application can add or remove a person after it is
filed; docs/architecture/snap-changes.md#not-covered-yet), so that case cannot arise yet, and this
service does not attempt it.

Overpayments and claims (7 CFR 273.18) are out of scope: this system has no concept of a claim to
offset a restoration against (273.17(d)(4); section 1.19(F)), so none is computed here.

**Method.** 273.17(f) and section 1.19(H) ask for a lump sum added to the next issuance; Rhode
Island's rule gives the household no option to ask for installments (unlike 7 CFR 273.17(f)(1)),
so nothing here offers one.

**DEMO MODE** (#136): ``_correct`` reads policy figures the same way any determination does, so
outside DEMO MODE it refuses with ``UnreviewedParameterError`` unless every figure it needs has
been reviewed. In DEMO MODE it goes on with drafts, and the record is marked ``demo`` for good if
either determination it compares used one: a demo restores nothing for real.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.config import get_settings
from app.models.application import Application
from app.models.determinations import Determination
from app.models.restoration import RestorationRecord
from app.notices.snap import decided_on
from app.params import ParameterSet
from app.rules import EvaluationDates, Outcome
from app.rules.programs.snap.certification import add_months
from app.rules.programs.snap.eligibility import snap_eligibility
from app.services.audit import audit_rows
from app.services.determinations import DeterminationService, conclusions
from app.services.parameters import parameter_set
from app.services.snap_applications import SnapApplicationService
from app.services.snap_changes import SnapChanges, Standing
from app.services.snap_determinations import SnapDeterminationService
from app.services.snap_records import SnapRecords

ZERO = Decimal("0.00")
# A reversed intentional-violation disqualification is restored like an agency error, whatever
# its evidence trail says (7 CFR 273.17(e); 218-RICR-20-00-1 section 1.19(G)).
IPV_REASON = "SNAP-DISQ-IPV"
Reason = Literal[
    "no_difference",
    "outside_lookback",
    "household_fault",
    "agency_error",
    "reversed_disqualification",
    "late_on_reported_change",
]
# Which reasons are not restorable: every one but these.
NOT_RESTORABLE = frozenset({"no_difference", "outside_lookback", "household_fault"})


class RestorationError(Exception):
    """A month cannot be checked for lost benefits. ``code`` names why."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class RestorationResult:
    record: RestorationRecord
    correct: Determination  # the fresh run of snap.eligibility, for its trace and figures
    original: Determination | None  # the decision that actually stood for the month, if any


def _amount(row: Determination | None) -> Decimal:
    if row is None or row.outcome is not Outcome.PASS:
        return ZERO
    return Decimal(conclusions(row)["monthly_allotment"])


def _leaf_inputs(node: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every input a trace used or derived, by name, from this step down. Where the same name
    appears more than once (an establishing step re-reading an earlier one) the first found, in
    tree order, is kept: it is the one closest to where the value was actually read."""
    found: dict[str, dict[str, Any]] = {}
    for i in node.get("inputs", []):
        found.setdefault(i["name"], i)
    for child in node.get("children", []):
        for name, i in _leaf_inputs(child).items():
            found.setdefault(name, i)
    return found


def _changed_facts(actual: dict[str, Any], correct: dict[str, Any]) -> list[dict[str, Any]]:
    """The leaf inputs recorded with a ``fact_id`` whose value differs between the two traces, or
    that ``correct`` has and ``actual`` lacks (a fact nobody had yet when ``actual`` was decided).
    Derived values and anything without a ``fact_id`` cannot be traced to one report, so they are
    left out: a changed rule or figure is never the household's fault."""
    before, after = _leaf_inputs(actual), _leaf_inputs(correct)
    return [
        i
        for name, i in after.items()
        if i.get("fact_id") and (name not in before or before[name]["value"] != i["value"])
    ]


class RestorationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.applications = SnapApplicationService(session)
        self.changes = SnapChanges(session)
        self.determined = SnapDeterminationService(session)
        self.determinations = DeterminationService(session)

    def check(
        self, application_id: uuid.UUID, benefit_month: date, *, requested_on: date | None = None
    ) -> RestorationResult:
        """Whether a past ``benefit_month`` of this application was underpaid, and why, or
        ``no_difference`` if not. ``requested_on``: the day the household asked for this to be
        checked, the earliest of the two dates the lookback is counted from (7 CFR 273.17(a)(1));
        today's date if not given, since the agency's own discovery of it, through a worker
        checking, is never later than that.

        Raises ``ApplicationNotFoundError``, or ``RestorationError`` when ``benefit_month`` is not
        the first of a month, or when the application waits on another transaction to decide or
        check it (the same lock ``determine`` takes, so the two can't race each other over what
        stood)."""
        if benefit_month.day != 1:
            raise RestorationError("not_a_month", "benefit_month must be the first of a month")
        if not self.changes.lock(application_id):
            raise RestorationError(
                "already_being_decided",
                "The application is being decided or checked right now. Try again.",
            )
        application, listed = self.applications.get(application_id)
        people = [p.person_id for p in listed]
        requested_on = requested_on or self.session.scalars(select(func.current_date())).one()
        known_at = self.session.scalars(select(func.now())).one()

        # The last day of the month: an approval that starts mid-month (the day it is filed) is
        # found this way, where the first of the month would come before it even stood yet.
        last_day_of_month = add_months(benefit_month, 1) - timedelta(days=1)
        # In DEMO MODE an application may have been decided for good only in that mode; outside
        # it, only a real decision ever governs (#136, as ``SnapDeterminationService`` also
        # checks both kinds while in DEMO MODE and only real ones otherwise).
        kinds = (False, True) if get_settings().demo_mode else (False,)
        standing = next(
            (
                s
                for demo in kinds
                if (
                    s := self.changes.standing_on(
                        application_id, snap_eligibility.id, demo, last_day_of_month, known_at
                    )
                )
            ),
            None,
        )
        begun = self._owed_before(application, benefit_month, known_at)
        on = max(application.application_date, benefit_month)
        correct = self._correct(application, people, benefit_month, known_at, begun)
        actual_amount = _amount(standing.row if standing else None)
        correct_amount = _amount(correct)

        params = parameter_set(self.session, as_of=known_at, allow_drafts=get_settings().demo_mode)
        lookback_months = int(params.get("snap.restoration.lookback_months", requested_on).number())
        records = SnapRecords(self.session, application, people).on(on)
        reason, restorable = self._reason(
            standing,
            correct,
            actual_amount,
            correct_amount,
            benefit_month,
            requested_on,
            records,
            params,
            lookback_months,
        )
        restored = correct_amount - actual_amount if restorable else ZERO
        # Never real if either determination used a figure nobody has reviewed yet (#136).
        demo = correct.demo or (standing is not None and standing.row.demo)
        row = RestorationRecord(
            application_id=application.id,
            person_id=application.applicant_person_id,
            other_person_ids=[p for p in people if p != application.applicant_person_id],
            benefit_month=benefit_month,
            original_determination_id=standing.row.id if standing else None,
            correct_determination_id=correct.id,
            actual_amount=actual_amount,
            correct_amount=correct_amount,
            restorable=restorable,
            restored_amount=restored,
            reason=reason,
            counted_from=requested_on,
            lookback_months=lookback_months,
            demo=demo,
            created_by=current_context().actor_id,
        )
        self.session.add(row)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [row])
        return RestorationResult(row, correct, standing.row if standing else None)

    def get(self, restoration_id: uuid.UUID) -> RestorationRecord:
        row = self.session.get(RestorationRecord, restoration_id)
        if row is None:
            raise LookupError(f"restoration {restoration_id} not found")
        return row

    # -- what should have been paid ----------------------------------------------------------

    def _owed_before(
        self, application: Application, benefit_month: date, known_at: datetime
    ) -> date | None:
        """Check that an application can owe ``benefit_month``: not a month before its first one
        (the month of application, or a recertification's first month), which it never covered.
        Except, for an application filed after the household's period ended and delayed by the
        agency's fault, the months from the day its new period should have begun (7 CFR
        273.14(e)(3); 218-RICR-20-00-1 section 1.7(D)(3)(d); #45): that day, returned. Raises
        ``RestorationError`` with ``before_application`` otherwise."""
        renews = self.determined.certified_until(application, known_at)
        first = (
            renews + timedelta(days=1) if renews else application.application_date.replace(day=1)
        )
        restored = None if renews else self.determined.restored_from(application, known_at)
        if benefit_month < first and (restored is None or benefit_month < restored):
            raise RestorationError(
                "before_application",
                f"This application covers {first:%B %Y} and the months after it, not an earlier "
                "one.",
            )
        return restored

    def _correct(
        self,
        application: Application,
        people: list[uuid.UUID],
        benefit_month: date,
        known_at: datetime,
        restored: date | None = None,
    ) -> Determination:
        """``snap.eligibility`` run again for ``benefit_month`` with every fact on record now,
        as its own determination: not a decision on the application (nothing here calls
        ``SnapChanges.check_month``, ``decided`` or asks for a notice), but recorded the same way
        so it can be explained and replayed like any other. The facts are read as true on
        ``benefit_month``, or the application date if that is later, exactly as
        ``SnapDeterminationService.determine`` reads them for any month: a benefit month is
        always the first of a month, which an application filed later in the same month
        otherwise comes before."""
        applied = application.application_date
        on = max(applied, benefit_month)
        facts = self.determined.facts(application, people, known_at, on)
        if restored is not None:  # paid from that day, as ``determine`` pays the first month
            facts = facts.model_copy(update={"restored_from": restored})
        return self.determinations.determine(
            snap_eligibility,
            facts,
            person_id=application.applicant_person_id,
            dates=EvaluationDates(application_date=applied, benefit_month=benefit_month),
            evidence_as_of=known_at,
            application_id=application.id,
            other_person_ids=people,
        )

    # -- whether it is restored, and why -------------------------------------------------------

    def _reason(
        self,
        standing: Standing | None,
        correct: Determination,
        actual_amount: Decimal,
        correct_amount: Decimal,
        benefit_month: date,
        requested_on: date,
        records: list[Any],
        params: ParameterSet,
        lookback_months: int,
    ) -> tuple[Reason, bool]:
        if correct_amount <= actual_amount:
            return "no_difference", False
        if not self._within_lookback(benefit_month, requested_on, lookback_months):
            return "outside_lookback", False
        if self._reversed_ipv(standing, correct):
            return "reversed_disqualification", True
        if standing is None:
            # Nobody ever decided this month, so there is no decision date to compare a report
            # against, and never the household's to have given sooner: the agency's error.
            return "agency_error", True
        changed = _changed_facts(standing.row.trace, correct.trace)
        if not changed:
            # The amount differs (a rule or figure changed, say), but nothing the household
            # reported did: never the household's fault.
            return "agency_error", True
        decided_by = decided_on(standing.row)
        agency_days = self._agency_action_days(benefit_month, params)
        by_fact = {str(r.id): r.said.reported_on for r in records}

        def _late(came: date | None) -> bool:
            return came is not None and came + agency_days <= benefit_month

        late = any(_late(by_fact.get(fact["fact_id"])) for fact in changed)
        agency_had_it = any(
            (came := by_fact.get(fact["fact_id"])) is not None and came <= decided_by
            for fact in changed
        )
        if late:
            return "late_on_reported_change", True
        if agency_had_it:
            return "agency_error", True
        return "household_fault", False

    def _within_lookback(self, benefit_month: date, requested_on: date, months: int) -> bool:
        """7 CFR 273.17(a)(1); 218-RICR-20-00-1 section 1.19(A)(1): not more than the lookback
        months before ``requested_on``, counted to the first of the benefit month."""
        cutoff = add_months(requested_on.replace(day=1), -months)
        return benefit_month >= cutoff

    def _agency_action_days(self, benefit_month: date, params: ParameterSet) -> timedelta:
        """7 CFR 273.12(c)(1)(i); 218-RICR-20-00-1 section 1.13.1(D)(1)(c), (D)(2)."""
        days = int(params.get("snap.restoration.agency_action_days", benefit_month).number())
        return timedelta(days=days)

    def _reversed_ipv(self, standing: Standing | None, correct: Determination) -> bool:
        """Whether someone barred by an intentional-violation disqualification when the month
        actually stood can take part now, because the disqualification was reversed by a hearing
        or a court (7 CFR 273.17(e); 218-RICR-20-00-1 section 1.19(G))."""
        if standing is None or standing.row.outcome is not Outcome.PASS:
            return False
        before = conclusions(standing.row).get("ineligible_members", {})
        correct_passed = correct.outcome is Outcome.PASS
        after = conclusions(correct).get("ineligible_members", {}) if correct_passed else {}
        barred_before = {p for p, codes in before.items() if IPV_REASON in codes}
        return any(p not in after or IPV_REASON not in after.get(p, []) for p in barred_before)


__all__ = [
    "NOT_RESTORABLE",
    "Reason",
    "RestorationError",
    "RestorationResult",
    "RestorationService",
]
