"""Decide a SNAP application from the evidence on record (#113):
docs/architecture/snap-determination.md.

The evidence read is what was true on the application date, or on the first day of a later month
that is decided (#149), as known now. It goes to ``snap.eligibility`` as it was recorded. What
nobody has answered is ``None``, and so is a column
that only holds a placeholder because the application does not ask: the rule then reports the
fact as needed. People are called by their person id, never by a name or by the ``ref`` the
client chose for them.
"""

import uuid
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.temporal import EvidenceBase
from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.financial import Employment, Expense, Income, ResourceOwnership, ResourceValuation
from app.models.household import LivingArrangement, ResidenceType
from app.models.notices import NoticeDelivery
from app.models.person import IdentifierType
from app.models.status import DisabilityFact, FacilityType, ImmigrationStatusFact
from app.notices.snap import postponed
from app.notices.snap_expiration import esap, window
from app.params import ParameterError, UnreviewedParameterError
from app.rules import ACCEPTED, REGISTRY, EvaluationDates, Outcome, Program, Recorded, RuleError
from app.rules.programs.snap.eligibility import (
    Circumstances,
    Interview,
    InterviewMissed,
    NotGiven,
    ReportedConditions,
    ReportedEnrollment,
    ReportedLiving,
    ReportedPerson,
    ReportedRelationship,
    ReportedStatus,
    ReportedWork,
    SnapEligibilityFacts,
    SsnAnswer,
    snap_eligibility,
)
from app.rules.programs.snap.reported import (
    LEADS,
    EnergyAssistance,
    HeatingOrCooling,
    Owner,
    ReportedBenefit,
    ReportedDisability,
    ReportedExpense,
    ReportedIncome,
    ReportedResource,
    RiWorksCoverage,
)
from app.schemas.notice import EXPIRATION
from app.services.cases import CaseService
from app.services.determinations import DeterminationService, conclusions
from app.services.facts import PersonFactService, current_attributes
from app.services.nac_queries import left_out_by_matches
from app.services.parameters import parameter_set
from app.services.snap_applications import EvidenceReader, SnapApplicationService
from app.services.snap_changes import NoChangeError, SnapChanges
from app.services.snap_clock import SnapClock
from app.services.snap_delay import late_after_period, late_on_day_30
from app.services.snap_interviews import interviews, last_held, missed
from app.services.snap_joined import people_on
from app.services.snap_records import proofs
from app.services.snap_resource_use import resource_use

log = get_logger(__name__)

# The registered facts a determination reads, and the rule input each becomes.
ANSWERS: dict[str, type[Recorded]] = {
    "disability_benefit": ReportedBenefit,
    "energy_assistance": EnergyAssistance,
    "heating_or_cooling": HeatingOrCooling,
    "immigration_history": ReportedConditions,
    "ri_works_coverage": RiWorksCoverage,
    "snap_household": Circumstances,
    "snap_living_situation": ReportedLiving,
    "snap_work_status": ReportedWork,
    "student_status": ReportedEnrollment,
}
OTHER_FACTS = (
    "identity",
    "immigration_status_declined",
    "pregnancy",
    "snap_disqualification",
    "ssn_status",
)
# A stay in a facility says more than the home address about where someone is living. The kinds
# left out may or may not be institutions, so the rule asks. It never says which kind it was.
STAYS = {
    FacilityType.NURSING_FACILITY: LivingArrangement.NURSING_FACILITY,
    FacilityType.ICF_IID: LivingArrangement.ICF_IID,
    FacilityType.CORRECTIONAL: LivingArrangement.INCARCERATED,
}


class CannotDecideError(Exception):
    """Nothing can be decided about the application yet, so nothing was recorded."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


# The registered fact of an interview (#45).


def _recorded(row: EvidenceBase) -> dict[str, Any]:
    return {
        "fact_id": row.fact_id,
        "source": row.source,
        "verification": row.verification_status,
        # What is proved already on a record that is not verified as a whole (#155).
        "proved": tuple((name, proof.source) for name, proof in sorted(proofs(row).items())),
    }


def _record(row: EvidenceBase | None) -> Recorded | None:
    """Where a fact came from, and whether it is verified."""
    return Recorded(**_recorded(row)) if row else None


def _answer(record: Recorded | None, name: str) -> Recorded | None:
    """The record of one answer on it, which may be proved by itself."""
    return record.of(name) if record else None


class _Answers:
    """Registered facts about the people on an application."""

    def __init__(self, rows: Iterable[PersonFact]) -> None:
        self.rows: dict[tuple[uuid.UUID, str], list[PersonFact]] = {}
        for row in sorted(rows, key=lambda r: (r.recorded_period.lower, r.id)):
            self.rows.setdefault((row.person_id, row.fact_type_code), []).append(row)

    def value(self, person: uuid.UUID, code: str, field: str) -> Any:
        """``field`` of the latest fact of this kind, or None when there is none."""
        rows = self.rows.get((person, code))
        return current_attributes(rows[-1]).get(field) if rows else None

    def record(self, person: uuid.UUID, code: str) -> Recorded | None:
        """The same of the latest fact of this kind, or None when there is none."""
        rows = self.rows.get((person, code))
        return _record(rows[-1]) if rows else None

    def all(self, person: uuid.UUID, code: str) -> list[Any]:
        """Every fact of this kind, oldest first, as the input the rule takes."""
        model = ANSWERS[code]
        return [
            model.model_validate(
                {k: v for k, v in current_attributes(row).items() if k in model.model_fields}
                | _recorded(row)
            )
            for row in self.rows.get((person, code), [])
        ]

    def latest(self, person: uuid.UUID, code: str) -> Any:
        found = self.all(person, code)
        return found[-1] if found else None


class SnapDeterminationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.applications = SnapApplicationService(session)
        self.answers = PersonFactService(session)
        self.determinations = DeterminationService(session)
        self.changes = SnapChanges(session)
        self.cases = CaseService(session)

    def determine(
        self,
        application_id: uuid.UUID,
        *,
        leave_out_unverified: bool = False,
        month: date | None = None,
        not_given: Sequence[NotGiven] = (),
        interview_missed: InterviewMissed | None = None,
    ) -> Determination:
        """Decide the application, record the determination, and make each member who can take
        part eligible for the certification period if it passed. When the application was approved
        before, ``SnapChanges`` says what changes and from when: nothing is reduced or ended
        before the household was given the notice of it. A decision made in DEMO MODE makes nobody
        eligible. Callers own the transaction.
        ``leave_out_unverified``: go on without what still has to be verified, now that the
        household was told that it can be or had its 30 days. ``month``: the first day of a later
        month of the certification period to decide for, when something changes by then (7 CFR
        273.12(c); 218-RICR-20-00-1 section 1.13.1(D)). Without it, the month of application, or
        for a recertification the first month of the new certification period (#45).
        ``not_given``: what the household was asked for and did not give, once a worker confirmed
        that it caused the delay (``deny_for_missing_proof``). ``interview_missed``: the interview
        it missed, once a worker confirmed that it did not get in touch after
        (``deny_for_missed_interview``).

        Raises ``ApplicationNotFoundError``, or ``CannotDecideError`` when the rules or their
        figures cannot be used yet, a person's record was merged into another, someone else is
        deciding the same application, or that month can't be decided."""
        # Two at once would both try to replace the same people's eligibility.
        if not self.changes.lock(application_id):
            raise CannotDecideError(
                "already_being_decided", "The application is being decided right now. Try again."
            )
        application, listed = self.applications.get(application_id)
        applied = application.application_date
        known_at = self.session.scalars(select(func.now())).one()
        # Applied for before the household's certification period ends, it is a recertification:
        # decided for the month after that period, on what is expected then (RICR 1.7(B), #45).
        renews = self.certified_until(application, known_at)
        first = renews + timedelta(days=1) if renews else applied.replace(day=1)
        month = month or first
        if month < first:
            raise CannotDecideError(
                "before_new_period",
                f"This application recertifies a period that ends {renews:%B %-d, %Y}. Decide "
                f"{first:%B %Y} or a later month.",
            )
        on = max(applied, month)
        # Who joined later counts from the month after they joined (#182): ``on`` is its first day.
        people = people_on(self.session, application, listed, on)
        self._check_decidable(people, month)
        facts = self.facts(
            application, people, known_at, on, leave_out_unverified=leave_out_unverified
        )
        update: dict[str, Any] = {"not_given": list(not_given)} if not_given else {}
        if interview_missed is not None:
            update["interview_missed"] = interview_missed
        if renews:
            update["recertifies"] = renews
        try:
            # Not for a recertification: its first month is never the month of application.
            late = [] if renews else late_on_day_30(self.session, application, people)
            # For one, whether the household's delay cost it part of its new period's first
            # month (7 CFR 273.14(e)(2); RICR 1.7(D)(3)(c); #45).
            after = (
                late_after_period(self.session, application, people, renews)
                if renews and month == first
                else []
            )
            # Filed after its period ended, delayed by the agency's fault: owed benefits back to
            # the day its new period should have begun (273.14(e)(3); RICR 1.7(D)(3)(d); #45).
            restored = (
                None if renews or month != first else self.restored_from(application, known_at)
            )
        except ParameterError:
            late = after = []  # without the days, nobody can say that the household was late
            restored = None
        if late:
            update["late_on_day_30"] = late
        if after:
            update["late_after_period"] = after
        if restored:
            update["restored_from"] = restored
        if update:
            facts = facts.model_copy(update=update)
        try:
            row = self.determinations.determine(
                snap_eligibility,
                facts,
                person_id=application.applicant_person_id,
                dates=EvaluationDates(application_date=applied, benefit_month=month),
                evidence_as_of=known_at,
                application_id=application.id,
                other_person_ids=people,
            )
        except UnreviewedParameterError as exc:
            raise CannotDecideError(
                "parameters_not_reviewed",
                "A person has to review the policy figures before anything can be decided",
            ) from exc
        try:
            self.changes.check_month(row)
        except NoChangeError as exc:
            raise CannotDecideError(exc.code, str(exc)) from exc
        first_decision = not self.changes.decided_before(row)
        if row.outcome in (Outcome.PASS, Outcome.FAIL):
            self.changes.decided(row)
        # The case opens or continues on the first approval of this application only (#45, ADR
        # 0008), not on every later-month redecision: certification_start, and so the renewal
        # date, is fixed by the household's circumstances on the application date and does not
        # move when a later month of the same certification period is decided again.
        if row.outcome is Outcome.PASS and first_decision and not row.demo:
            found = self.recertifies(application, known_at)
            self.cases.continue_or_open(
                program=Program.SNAP,
                application=application,
                person_id=application.applicant_person_id,
                continues_application_id=found[0] if found else None,
                renewal_due_date=date.fromisoformat(conclusions(row)["certification_end"]),
            )
        log.info(
            "snap_determined",
            application_id=str(application.id),
            determination_id=str(row.id),
        )
        return row

    def deny_for_missing_proof(self, application_id: uuid.UUID) -> Determination:
        """A worker confirms that the household caused the delay, and the application is decided
        on that (#159): without what is not verified, and denied if it still waits for what the
        household was asked for in writing. Only once the clock says the application waits on
        the household and the day has come (``SnapClock``). If the household would get something
        without what is missing, it is approved instead.

        Raises ``CannotDecideError`` with ``already_decided``, ``waits_on_agency`` or ``too_early``,
        and whatever ``determine`` raises."""
        application, _ = self.applications.get(application_id)
        clock = SnapClock(self.session).clock(application)
        if clock.decided:
            raise CannotDecideError("already_decided", "The application was decided already")
        if clock.waiting_on != "household" or clock.may_deny_from is None:
            raise CannotDecideError(
                "waits_on_agency",
                "The household was not asked in writing for anything that is still missing, or "
                "its days to answer are not over. The delay is the agency's, and the application "
                "can't be denied for it",
            )
        if clock.today < clock.may_deny_from:
            raise CannotDecideError(
                "too_early",
                f"The application can't be denied for this before {clock.may_deny_from}",
            )
        # The latest overdue request for each, since they come in order.
        overdue = [a for a in clock.asked if a.due_on < clock.today]
        asked = {(f["fact"], f["person"]): a for a in overdue for f in a.facts}
        not_given = [
            NotGiven(
                **f,
                asked_on=asked[(f["fact"], f["person"])].given_on,
                due_on=asked[(f["fact"], f["person"])].due_on,
            )
            for f in clock.still_missing
        ]
        return self.determine(application_id, leave_out_unverified=True, not_given=not_given)

    def deny_for_missed_interview(self, application_id: uuid.UUID) -> Determination:
        """A worker confirms that the household missed its interview and did not get in touch
        after, and the application is denied for it (#45; 7 CFR 273.2(g)(3); 218-RICR-20-00-1
        section 1.3.7(B)): only once the clock says that this is the household's delay, because it
        was given the notice of missed interview, and the day has come. If it would be denied
        anyway, it is denied for that.

        Raises ``CannotDecideError`` with ``already_decided``, ``no_missed_interview``,
        ``waits_on_agency`` (no notice of missed interview given, or the household got in touch)
        or ``too_early``, and whatever ``determine`` raises."""
        application, _ = self.applications.get(application_id)
        clock = SnapClock(self.session).clock(application)
        if clock.decided:
            raise CannotDecideError("already_decided", "The application was decided already")
        gone = clock.missed_interview
        if gone is None:
            raise CannotDecideError(
                "no_missed_interview",
                "No interview was missed since the last one held, or none is needed",
            )
        if gone.may_deny_from is None or gone.notice_given_on is None:
            raise CannotDecideError(
                "waits_on_agency",
                "The household was not given the notice of missed interview, or got in touch "
                "after missing it: a second interview is the agency's to schedule",
            )
        if clock.today < gone.may_deny_from:
            raise CannotDecideError(
                "too_early",
                f"The application can't be denied for this before {gone.may_deny_from}",
            )
        missed = InterviewMissed(missed_on=gone.missed_on, notice_given_on=gone.notice_given_on)
        return self.determine(application_id, interview_missed=missed)

    def _check_decidable(self, people: list[uuid.UUID], benefit_month: date) -> None:
        try:
            REGISTRY.select(snap_eligibility.id, benefit_month)
        except RuleError as exc:
            raise CannotDecideError(
                "rules_not_in_force",
                f"There are no SNAP rules here for {benefit_month:%B %Y}",
            ) from exc
        # What was reported stays with the merged record and later facts go to the other one.
        if any(self.applications.people.resolve(p).id != p for p in people):
            raise CannotDecideError(
                "person_merged", "The record of a person on it was merged into another"
            )

    # -- the evidence -------------------------------------------------------------------

    def facts(
        self,
        application: Application,
        people: list[uuid.UUID],
        known_at: datetime,
        on: date | None = None,
        *,
        leave_out_unverified: bool = False,
    ) -> SnapEligibilityFacts:
        """What was true of ``people`` on ``on`` (the application date by default), as known at
        ``known_at``."""
        on = on or application.application_date
        facts = EvidenceReader(on, known_at, {p: str(p) for p in people})
        graph, applicant = self.applications.graph, application.applicant_person_id
        answers = _Answers(
            facts.of_people(
                self.answers.facts,
                PersonFact.person_id,
                PersonFact.fact_type_code.in_([*ANSWERS, *OTHER_FACTS]),
            )
        )
        return SnapEligibilityFacts(
            applicant=str(applicant),
            people=self._people(
                facts,
                answers,
                self._elsewhere(application, people, on)
                | left_out_by_matches(self.session, application.id, people, on, known_at),
            ),
            relationships=[
                ReportedRelationship(kind=r.kind, a=r.a, b=r.b, **_recorded(row))
                for r, row in self.applications.related(facts)
            ],
            living_together=facts.groups(graph.living_members, "living_group_id"),
            purchase_and_prepare_together=facts.groups(graph.meal_members, "meal_group_id"),
            income=self._income(facts),
            expenses=[
                ReportedExpense(
                    type=row.expense_type,
                    amount=row.amount,
                    frequency=row.frequency,
                    paid_by=str(row.person_id),
                    for_person=str(row.for_person_id) if row.for_person_id else None,
                    **_recorded(row),
                )
                for row in facts.of_people(self.applications.finances.expenses, Expense.person_id)
            ],
            resources=self._resources(facts),
            # Facts about the household as a whole are recorded about the applicant.
            circumstances=answers.latest(applicant, "snap_household") or Circumstances(),
            heating_or_cooling=answers.latest(applicant, "heating_or_cooling"),
            energy_assistance=answers.latest(applicant, "energy_assistance"),
            leave_out_unverified=leave_out_unverified,
            identity=answers.record(applicant, "identity"),
            interview=self._interview(application, known_at),
            owes_postponed_proof=self._owes_postponed_proof(application, known_at),
            number_postponed=self._got_expedited(application, known_at),
            certified_until=self.certified_until(application, known_at),
        )

    def certified_until(self, application: Application, known_at: datetime) -> date | None:
        """The last day of a certification period that the applicant's household is in on the
        day it applies again, if it is in one: a recertification gets no expedited service
        (273.2(i)(4)(iv); RICR 1.3.9(B)(1))."""
        found = self.recertifies(application, known_at)
        return found[1] if found else None

    def recertifies(
        self, application: Application, known_at: datetime
    ) -> tuple[uuid.UUID, date] | None:
        """The prior application this one recertifies, with the last day of the certification
        period it is still in on the day it applies, if any (#45, ADR 0008: continues an
        existing case). Found like ``_owes_postponed_proof``: under records merged into the
        applicant's, and with what DEMO MODE decided only in that mode. When more than one prior
        application still certifies the household, the one with the later end wins."""
        found = self._periods(application, known_at, application.application_date)
        best = max(found, key=lambda each: each[1], default=None)
        return (best[0], best[1]) if best else None

    def restored_from(self, application: Application, known_at: datetime) -> date | None:
        """For an application filed after the household's certification period ended, within
        ``snap.certification.late_filing_days``: the day its new period should have begun, when
        the agency's fault delayed the application. That is so when the household was never
        given the notice of expiration in its window (273.14(b)(1)(i)): then benefits are owed
        back to that day (7 CFR 273.14(e)(3); 218-RICR-20-00-1 section 1.7(D)(3)(d); #45). Not for
        a household certified for one or two months: it was told with its approval. None
        otherwise. Raises ``ParameterError`` when the figures can't be used."""
        applied = application.application_date
        params = parameter_set(self.session, allow_drafts=get_settings().demo_mode)
        days = int(params.get("snap.certification.late_filing_days", applied).number())
        ended = [
            each
            for each in self._periods(application, known_at, applied - timedelta(days=days))
            if each[1] < applied
        ]
        if not ended:
            return None
        other, end, demo = max(ended, key=lambda each: each[1])
        standing = self.changes.standing_on(other, snap_eligibility.id, demo, end, known_at)
        if standing is None or int(conclusions(standing.row).get("certification_months", 0)) <= 2:
            return None
        first, last = window(params, end, end, esap=esap(standing.row))
        told = self.session.scalar(
            select(
                exists().where(
                    NoticeDelivery.determination_id == Determination.id,
                    Determination.application_id == other,
                    NoticeDelivery.kind == EXPIRATION,
                    NoticeDelivery.given_on.between(first, last),
                    NoticeDelivery.created_at <= known_at,
                )
            )
        )
        return None if told else end + timedelta(days=1)

    def _periods(
        self, application: Application, known_at: datetime, day: date
    ) -> list[tuple[uuid.UUID, date, bool]]:
        """The certification periods the applicant's household was in on ``day`` by another of
        its applications filed no later than this one: that application, the last day of the
        period, and whether it was decided in DEMO MODE."""
        applied_before = self.applications.people.records_of(application.applicant_person_id)
        earlier = self.session.scalars(
            select(Determination.application_id)
            .join(Application, Application.id == Determination.application_id)
            .where(
                Determination.program == Program.SNAP,
                Determination.rule_id == snap_eligibility.id,
                Determination.person_id.in_(applied_before),
                Determination.application_id.is_distinct_from(application.id),
                Application.application_date <= application.application_date,
                Determination.created_at <= known_at,
            )
            .distinct()
        ).all()
        kinds = (False, True) if get_settings().demo_mode else (False,)
        return [
            (other, end, demo)
            for other in earlier
            if other is not None
            for demo in kinds
            if (end := self.changes.certified(other, snap_eligibility.id, demo, day, known_at))
        ]

    def _interview(self, application: Application, known_at: datetime) -> Interview:
        """The household's interviews for this application, as known at ``known_at`` (#45): the
        latest held, and the latest missed after it. When it applies again before its period
        ends, whether that period was ESAP's: then it was told that no interview would be needed
        (218-RICR-20-00-1 section 1.24.4(A))."""
        said = interviews(self.session, application.id, known_at)
        last = last_held(said)
        gone = missed(said)
        renewed = self.recertifies(application, known_at)
        return Interview(
            held_on=last.on if last else None,
            held=Recorded(**_recorded(last.row)) if last else Recorded(),
            missed_on=gone.on if gone else None,
            esap_renewed=renewed is not None and self._was_esap(renewed[0], known_at),
        )

    def _was_esap(self, application_id: uuid.UUID, known_at: datetime) -> bool:
        """Whether the latest approval of an application certified the household for the Elderly
        Simplified Application Project."""
        shown = (False, True) if get_settings().demo_mode else (False,)
        approvals = self.session.scalars(
            select(Determination)
            .where(
                Determination.program == Program.SNAP,
                Determination.application_id == application_id,
                Determination.rule_id == snap_eligibility.id,
                Determination.outcome == Outcome.PASS,
                Determination.created_at <= known_at,
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        )
        latest = next((row for row in approvals if row.demo in shown), None)
        return latest is not None and conclusions(latest).get("certification_type") == "esap"

    def _got_expedited(self, application: Application, known_at: datetime) -> bool:
        """Whether this application got expedited service before everything was verified: then
        whoever has no Social Security number yet can take part up to the second full month
        without it (273.2(i)(4)(i)(B); RICR 1.3.9(D)(2)). As in ``_owes_postponed_proof``, what
        DEMO MODE decided counts only in that mode."""
        decided = self.session.scalars(
            select(Determination).where(
                Determination.program == Program.SNAP,
                Determination.application_id == application.id,
                Determination.rule_id == snap_eligibility.id,
                Determination.outcome == Outcome.PASS,
                Determination.created_at <= known_at,
            )
        )
        shown = (False, True) if get_settings().demo_mode else (False,)
        return any(postponed(row) for row in decided if row.demo in shown)

    def _owes_postponed_proof(self, application: Application, known_at: datetime) -> bool:
        """Whether the applicant's last expedited certification postponed proof that is not
        complete yet (273.2(i)(4)(iv); RICR 1.3.9(G)(1)). It is once that application was decided
        again without postponing anything, and a normal certification since settles it too.

        A new application makes new records of its people, so the earlier one is found once the
        applicant's records were merged. Decisions made in DEMO MODE make nobody eligible, so they
        count only in that mode."""
        applied_before = self.applications.people.records_of(application.applicant_person_id)
        earlier = (
            select(Determination)
            .join(Application, Application.id == Determination.application_id)
            .where(
                Determination.program == Program.SNAP,
                Determination.person_id.in_(applied_before),
                Determination.application_id.is_distinct_from(application.id),
                Application.application_date <= application.application_date,
                Determination.outcome.in_([Outcome.PASS, Outcome.FAIL]),
                Determination.created_at <= known_at,
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        )
        denied = set()
        for row in self.session.scalars(earlier):
            if row.demo and not get_settings().demo_mode:
                continue
            if row.outcome is Outcome.FAIL:
                denied.add(row.application_id)
                continue
            return postponed(row) and row.application_id not in denied
        return False

    def _elsewhere(
        self, application: Application, people: list[uuid.UUID], on: date
    ) -> set[uuid.UUID]:
        """Who is certified for SNAP on ``on`` through another application, as on record now.
        Nobody takes part in two households in one month (7 CFR 273.3(a); #182)."""
        found = self.session.scalars(
            select(EligibilitySegment.person_id)
            .join(Determination, Determination.id == EligibilitySegment.determination_id)
            .where(
                EligibilitySegment.person_id.in_(people),
                EligibilitySegment.program == Program.SNAP,
                func.upper_inf(EligibilitySegment.recorded_period),
                EligibilitySegment.period.contains(on),
                Determination.application_id.is_distinct_from(application.id),
            )
        )
        return set(found)

    def _people(
        self, facts: EvidenceReader, answers: _Answers, elsewhere: set[uuid.UUID]
    ) -> list[ReportedPerson]:
        records, status = self.applications.people, self.applications.status
        graph = self.applications.graph
        born = facts.by_person(records.demographics)
        statuses = facts.by_person(status.immigration)
        homes = facts.by_person(graph.residences, residence_type=ResidenceType.HOME)
        stays = facts.by_person(status.stays)
        lives_with = facts.by_person(graph.living_members)
        eats_with = facts.by_person(graph.meal_members)
        # Only that there is a number: it stays encrypted, and the rule does not need it.
        numbers = facts.by_person(records.identifiers, id_type=IdentifierType.SSN)
        findings: dict[uuid.UUID, list[DisabilityFact]] = {}
        for finding in facts.of_people(status.disability, DisabilityFact.person_id):
            findings.setdefault(finding.person_id, []).append(finding)

        def ssn(p: uuid.UUID) -> SsnAnswer | None:
            if p in numbers:
                return SsnAnswer.PROVIDED
            answer = answers.value(p, "ssn_status", "status")
            return SsnAnswer(answer) if answer else None

        return [
            ReportedPerson(
                id=ref,
                birth_date=born[p].date_of_birth if p in born else None,
                status=_status(statuses[p]) if p in statuses else None,
                status_declined=answers.record(p, "immigration_status_declined"),
                conditions=answers.latest(p, "immigration_history"),
                living_arrangement=homes[p].living_arrangement if p in homes else None,
                stay=STAYS.get(stays[p].facility_type, LivingArrangement.OTHER)
                if p in stays
                else None,
                living=answers.latest(p, "snap_living_situation"),
                ssn=ssn(p),
                ssn_record=None if p in numbers else answers.record(p, "ssn_status"),
                disqualifications=answers.value(p, "snap_disqualification", "disqualifications"),
                disqualification_record=answers.record(p, "snap_disqualification"),
                enrollment=answers.latest(p, "student_status"),
                work=answers.latest(p, "snap_work_status"),
                # A pregnancy on record for another program answers this too.
                pregnant=bool(answers.rows.get((p, "pregnancy")))
                or answers.value(p, "snap_work_status", "pregnant"),
                ri_works=answers.latest(p, "ri_works_coverage"),
                findings=[
                    ReportedDisability(
                        determined_by=f.determined_by,
                        va_rating_percent=f.va_rating_percent,
                        **_recorded(f),
                    )
                    for f in findings.get(p, [])
                ],
                benefits=answers.all(p, "disability_benefit"),
                birth_record=_record(born.get(p)),
                place_record=_record(stays.get(p) or homes.get(p)),
                lives_with_record=_record(lives_with.get(p)),
                eats_with_record=_record(eats_with.get(p)),
                pregnancy_record=answers.record(p, "pregnancy")
                or _answer(answers.record(p, "snap_work_status"), "pregnant"),
                takes_part_elsewhere=p in elsewhere,
            )
            for p, ref in facts.refs.items()
        ]

    def _income(self, facts: EvidenceReader) -> list[ReportedIncome]:
        """Never ``fti_income``: a SNAP decision uses no federal tax information, so it stays
        readable without FTI access and gets a notice (#88)."""
        finances = self.applications.finances
        jobs = {
            job.lineage_id: job
            for job in facts.of_people(finances.employment, Employment.person_id)
        }

        def reported(row: Income) -> ReportedIncome:
            # The hours are with the pay, or with the job it is for.
            job = jobs.get(row.employment_lineage_id) if row.employment_lineage_id else None
            with_job = row.hours_per_week is None and job is not None
            return ReportedIncome(
                person=str(row.person_id),
                type=row.income_type,
                amount=row.amount,
                frequency=row.frequency,
                hours_per_week=job.hours_per_week if with_job and job else row.hours_per_week,
                hours_record=Recorded(**_recorded(job)) if with_job and job else None,
                business_expenses=row.business_expenses,
                for_person=str(row.for_person_id) if row.for_person_id else None,
                lead=row.source in LEADS and row.verification_status not in ACCEPTED,
                **_recorded(row),
            )

        return [reported(row) for row in facts.of_people(finances.income, Income.person_id)]

    def _resources(self, facts: EvidenceReader) -> list[ReportedResource]:
        finances = self.applications.finances
        owned: dict[uuid.UUID, list[ResourceOwnership]] = {}
        for share in facts.of_people(finances.ownership, ResourceOwnership.person_id):
            owned.setdefault(share.resource_id, []).append(share)
        worth = {
            v.resource_id: v
            for v in facts.read(finances.valuations, ResourceValuation.resource_id.in_(list(owned)))
        }
        return [
            ReportedResource(
                type=worth[r].resource_type,
                value=worth[r].fair_market_value,
                owed=worth[r].encumbrance,
                **resource_use(worth[r]),
                owners=[
                    Owner(
                        person=str(o.person_id),
                        share=o.ownership_share,
                        can_access=o.can_access,
                        **_recorded(o),
                    )
                    for o in owners
                ],
                **_recorded(worth[r]),
            )
            for r, owners in owned.items()
            if r in worth  # retracted: it was never theirs
        ]


def _status(row: ImmigrationStatusFact) -> ReportedStatus:
    return ReportedStatus(
        status=row.status,
        granted_on=row.status_granted_on,
        prior_status=row.prior_status,
        qualifying_quarters=row.qualifying_quarters,
        # Only a yes counts: false, or empty, is what the column holds when nobody has asked.
        military_connection=row.military_connection or None,
        **_recorded(row),
    )
