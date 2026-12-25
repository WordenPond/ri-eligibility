"""Fair hearings and appeals (#47): intake, the continuation-of-benefits window, scheduling and
the hearing officer's decision. Toy rules stand in for the program rules, the same way
test_ssi_eligibility.py does; the real continuation hook is tested in test_medicaid_changes.py
and test_snap_changes.py."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.golden import repository_parameters
from app.models.application import Application, ApplicationStatus
from app.models.determinations import Determination
from app.models.hearings import (
    HearingChannel,
    HearingNotice,
    HearingNoticeKind,
    HearingOutcome,
)
from app.models.notices import DeliveryMethod
from app.models.person import Person
from app.notices import Language
from app.params import Citation
from app.rules import (
    DERIVED,
    Criterion,
    EvaluationDates,
    Evaluator,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)
from app.services import hearings
from app.services.determinations import DeterminationService
from app.services.hearings import (
    AlreadyDecidedError,
    HearingError,
    HearingService,
    Written,
    business_days_after,
)
from app.services.parameters import load_parameters
from tests.figures import reviewed_figures

pytestmark = pytest.mark.db

RHODE_ISLAND = ZoneInfo("America/New_York")

CITE = Citation(source="Test regulation 2.1", url="https://example.org/reg")
APPLIED = date(2026, 11, 4)
NOV = date(2026, 11, 1)
NOW = datetime(2026, 11, 20, tzinfo=UTC)


WRITTEN = Written(
    Language.EN, "Synthetic reasons", "Synthetic facts", "Synthetic evidence", "Rules", "Effect"
)


# A decision on the merits, as the tests that aren't about its words record it.
UPHELD: dict[str, Any] = {"outcome": HearingOutcome.UPHELD, "written": WRITTEN}


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


class Toy(BaseModel):
    passes: bool


def app_id(row: Determination) -> uuid.UUID:
    """Every determination ``decide()`` makes is about an application; narrows the type for
    ``pending_continuation``/``for_application``, which only take a real one."""
    assert row.application_id is not None
    return row.application_id


def _registry() -> RuleRegistry:
    registry = RuleRegistry()
    for program in (Program.MSP, Program.SNAP):

        @rule(
            id=f"toy.{program.value}",
            version=1,
            program=program,
            citation=CITE,
            effective=date(2020, 1, 1),
            relevant_date=RelevantDate.APPLICATION_DATE,
            registry=registry,
        )
        def toy(ctx: RuleContext, facts: Toy) -> Criterion:
            """Toy"""
            return ctx.is_true(ctx.input("passes", facts.passes, DERIVED))

    return registry


class Case:
    def __init__(self, session: Session) -> None:
        self.determinations = DeterminationService(session, _registry())
        self.hearings = HearingService(session)
        self.person = Person()
        self.spouse = Person()
        session.add_all([self.person, self.spouse])
        session.flush()

    def application(self, program: Program = Program.MSP) -> uuid.UUID:
        row = Application(
            program=program,
            applicant_person_id=self.person.id,
            application_date=APPLIED,
            status=ApplicationStatus.SUBMITTED,
            created_by="test-suite",
        )
        self.determinations.session.add(row)
        self.determinations.session.flush()
        return row.id

    def decide(
        self, program: Program = Program.MSP, *, passes: bool = True, with_spouse: bool = False
    ) -> Determination:
        return self.determinations.determine(
            self.determinations.registry.select(f"toy.{program.value}", APPLIED),
            Toy(passes=passes),
            person_id=self.person.id,
            other_person_ids=[self.spouse.id] if with_spouse else (),
            dates=EvaluationDates(application_date=APPLIED, benefit_month=NOV),
            evidence_as_of=NOW,
            application_id=self.application(program),
        )

    def decide_on(self, decided_on: date, program: Program = Program.MSP) -> Determination:
        """A passing decision whose ``created_at`` is a controlled day in the past, to test a
        continuation window that depends on how long ago it was decided. ``determination`` is
        insert-only (``rie_immutable_guard`` blocks UPDATE, even for the owner), so this sets
        ``created_at`` before the row is ever inserted, the same fields ``determine()`` sets,
        rather than updating a row afterwards."""
        session = self.determinations.session
        application_id = self.application(program)
        rule_def = self.determinations.registry.select(f"toy.{program.value}", APPLIED)
        dates = EvaluationDates(application_date=APPLIED, benefit_month=NOV)
        trace = Evaluator(repository_parameters(), dates, self.determinations.registry).evaluate(
            rule_def, Toy(passes=True)
        )
        snapshot = Toy(passes=True).model_dump(mode="json")
        # params_as_of is recorded time (when the database learned the value), not policy
        # time: it must be real "now," matching when the test fixture loaded parameters.
        params_as_of = session.scalar(select(func.clock_timestamp()))
        row = Determination(
            person_id=self.person.id,
            application_id=application_id,
            program=rule_def.program,
            rule_id=rule_def.id,
            rule_version=rule_def.version,
            dates={"application_date": APPLIED.isoformat(), "benefit_month": NOV.isoformat()},
            evidence_as_of=NOW,
            params_as_of=params_as_of,
            param_snapshot_hash="test",
            release_ref=None,
            ruleset_fingerprint=self.determinations.registry.fingerprint(),
            input_type="tests.test_hearings.Toy",
            outcome=trace.outcome,
            reason_codes=trace.reason_codes(),
            created_by="test-suite",
            created_at=datetime.combine(decided_on, datetime.min.time(), tzinfo=UTC),
        )
        row.input_snapshot, row.input_hash = snapshot, "test"
        row.trace, row.trace_hash = trace.to_dict(), "test"
        session.add(row)
        session.flush()
        return row


@pytest.fixture
def case(db_session: Session, owner_session: Session) -> Case:
    # within_continuation_window reads medicaid.adverse_action_days/snap.adverse_action.days
    # from the database, as the real services do; the test database starts with none loaded.
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()
    return Case(db_session)


# -- intake ---------------------------------------------------------------------------------


def test_a_request_is_recorded_against_the_determination(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row,
        person_id=case.person.id,
        requested_on=_today(),
        channel=HearingChannel.PHONE,
        reason="disagree with the amount",
    )
    assert hearing.determination_id == row.id
    assert hearing.application_id == row.application_id
    assert hearing.program == Program.MSP
    assert hearing.continued_benefits_elected is True


def test_a_request_needs_an_application(db_session: Session, case: Case) -> None:
    row = case.decide()
    row.application_id = None
    with pytest.raises(HearingError):
        case.hearings.request(
            row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
        )


def test_a_request_must_be_about_the_person(case: Case) -> None:
    row = case.decide()
    with pytest.raises(HearingError):
        case.hearings.request(
            row, person_id=uuid.uuid4(), requested_on=_today(), channel=HearingChannel.PHONE
        )


def test_a_request_cannot_be_dated_in_the_future(case: Case) -> None:
    row = case.decide()
    with pytest.raises(HearingError):
        case.hearings.request(
            row,
            person_id=case.person.id,
            requested_on=_today() + timedelta(days=1),
            channel=HearingChannel.PHONE,
        )


def test_a_late_request_is_still_recorded(case: Case) -> None:
    """Lateness decides continuation, never whether the request itself is kept (#47)."""
    row = case.decide()
    hearing = case.hearings.request(
        row,
        person_id=case.person.id,
        requested_on=_today() - timedelta(days=200),
        channel=HearingChannel.BY_MAIL,
    )
    assert hearing.requested_on == _today() - timedelta(days=200)


# -- continuation of benefits -----------------------------------------------------------------


def test_a_timely_medicaid_request_is_within_the_continuation_window(case: Case) -> None:
    row = case.decide(Program.MSP)
    decided = row.created_at.astimezone(RHODE_ISLAND).date()  # today, in Rhode Island
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=decided, channel=HearingChannel.IN_PERSON
    )
    assert case.hearings.within_continuation_window(hearing) is True


def test_a_medicaid_request_after_the_action_date_is_not_within_the_window(case: Case) -> None:
    decided = _today() - timedelta(days=40)
    row = case.decide_on(decided, Program.MSP)
    # medicaid.adverse_action_days is 15: 30 days after the decision is past the action date.
    hearing = case.hearings.request(
        row,
        person_id=case.person.id,
        requested_on=decided + timedelta(days=30),
        channel=HearingChannel.IN_PERSON,
    )
    assert case.hearings.within_continuation_window(hearing) is False


def test_pending_continuation_finds_a_timely_elected_request(case: Case) -> None:
    row = case.decide(Program.MSP)
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.ONLINE
    )
    found = case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP)
    assert found is not None
    assert found.id == hearing.id


def test_pending_continuation_finds_a_spouses_own_request_but_not_the_applicants(
    case: Case,
) -> None:
    """7 CFR 273.15(a): a household member besides the applicant may ask for their own hearing.
    ``pending_continuation`` must find it for the person who actually asked, not for the
    determination's own ``person_id`` -- and must not treat the applicant as covered by it."""
    row = case.decide(Program.MSP, with_spouse=True)
    hearing = case.hearings.request(
        row, person_id=case.spouse.id, requested_on=_today(), channel=HearingChannel.ONLINE
    )
    found = case.hearings.pending_continuation(app_id(row), case.spouse.id, Program.MSP)
    assert found is not None
    assert found.id == hearing.id
    assert case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP) is None


def test_pending_continuation_is_none_without_a_request(case: Case) -> None:
    row = case.decide(Program.MSP)
    assert case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP) is None


def test_pending_continuation_is_none_when_continuation_was_declined(case: Case) -> None:
    row = case.decide(Program.MSP)
    case.hearings.request(
        row,
        person_id=case.person.id,
        requested_on=_today(),
        channel=HearingChannel.ONLINE,
        continued_benefits_elected=False,
    )
    assert case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP) is None


def test_pending_continuation_is_none_once_upheld(case: Case) -> None:
    row = case.decide(Program.MSP)
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.ONLINE
    )
    case.hearings.decide(hearing, decided_on_day=_today(), **UPHELD)
    assert case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP) is None


def test_pending_continuation_is_none_once_withdrawn(case: Case) -> None:
    row = case.decide(Program.MSP)
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.ONLINE
    )
    case.hearings.decide(hearing, outcome=HearingOutcome.WITHDRAWN, decided_on_day=_today())
    assert case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP) is None


def test_a_snap_withdrawal_by_word_of_mouth_keeps_benefits_going_for_its_days(
    case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    """7 CFR 273.15(j)(2), (k)(2)(v): not reduced until the household had the letter that confirms
    it and let its 10 days pass; one in writing, or a Medicaid one, ends it at once."""
    row = case.decide(Program.SNAP)
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    decision = case.hearings.decide(
        hearing,
        outcome=HearingOutcome.WITHDRAWN,
        decided_on_day=_today(),
        withdrawn_orally=True,
    )

    def going_on() -> bool:
        found = case.hearings.pending_continuation(app_id(row), case.person.id, Program.SNAP)
        return found is not None

    assert case.hearings.reinstate_until(decision) is None  # the days haven't begun
    assert going_on()
    letter = HearingNotice(
        hearing_request_id=hearing.id,
        kind=HearingNoticeKind.DECISION,
        hearing_decision_id=decision.id,
        language="en",
        wording_version=1,
        method=DeliveryMethod.BY_MAIL,
        given_on=_today(),
        created_by="test-suite",
    )
    case.hearings.session.add(letter)
    case.hearings.session.flush()
    until = _today() + timedelta(days=15)  # 5 days for the mail, then 10
    assert case.hearings.reinstate_until(decision) == until
    assert going_on()
    monkeypatch.setattr(hearings, "_today", lambda: until)
    assert going_on()
    monkeypatch.setattr(hearings, "_today", lambda: until + timedelta(days=1))
    assert not going_on()


def test_pending_continuation_is_none_once_reversed(case: Case) -> None:
    """A reversal is superseded by the redecision, not by continuation (#47)."""
    row = case.decide(Program.MSP)
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.ONLINE
    )
    case.hearings.decide(
        hearing,
        outcome=HearingOutcome.REVERSED,
        decided_on_day=_today(),
        redecide_month=NOV,
        written=WRITTEN,
    )
    assert case.hearings.pending_continuation(app_id(row), case.person.id, Program.MSP) is None


# -- scheduling and decision -------------------------------------------------------------------


def test_scheduling_records_the_date(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    scheduled = case.hearings.schedule(hearing, scheduled_for=datetime(2026, 12, 1, 10, tzinfo=UTC))
    assert case.hearings.latest_schedule(hearing.id) is scheduled


def test_rescheduling_keeps_the_latest(case: Case, db_session: Session) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    case.hearings.schedule(hearing, scheduled_for=datetime(2026, 12, 1, 10, tzinfo=UTC))
    # A real reschedule is a separate request (and transaction): commit so created_at can
    # actually differ, since func.now() is stable within one transaction.
    db_session.commit()
    second = case.hearings.schedule(hearing, scheduled_for=datetime(2026, 12, 8, 10, tzinfo=UTC))
    latest = case.hearings.latest_schedule(hearing.id)
    assert latest is not None
    assert latest.id == second.id


def test_a_decision_needs_a_month_to_redecide_when_it_reverses(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    with pytest.raises(HearingError):
        case.hearings.decide(hearing, outcome=HearingOutcome.REVERSED, decided_on_day=_today())


def test_an_upheld_decision_takes_no_month_to_redecide(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    with pytest.raises(HearingError):
        case.hearings.decide(
            hearing,
            outcome=HearingOutcome.UPHELD,
            decided_on_day=_today(),
            written=WRITTEN,
            redecide_month=NOV,
        )


def test_a_hearing_is_decided_once(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    case.hearings.decide(hearing, decided_on_day=_today(), **UPHELD)
    with pytest.raises(AlreadyDecidedError):
        case.hearings.decide(hearing, decided_on_day=_today(), **UPHELD)


def test_a_decided_hearing_cannot_be_rescheduled(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    case.hearings.decide(hearing, decided_on_day=_today(), **UPHELD)
    with pytest.raises(AlreadyDecidedError):
        case.hearings.schedule(hearing, scheduled_for=datetime(2026, 12, 1, 10, tzinfo=UTC))


def test_view_assembles_request_schedule_and_decision(case: Case) -> None:
    row = case.decide()
    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    case.hearings.schedule(hearing, scheduled_for=datetime(2026, 12, 1, 10, tzinfo=UTC))
    decision = case.hearings.decide(hearing, decided_on_day=_today(), **UPHELD)
    view = case.hearings.view(hearing.id)
    assert view.request.id == hearing.id
    assert view.schedule is not None
    assert view.decision is decision


def test_for_application_lists_every_request(case: Case) -> None:
    row = case.decide()
    first = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    assert [h.id for h in case.hearings.for_application(app_id(row))] == [first.id]


# -- business day math -----------------------------------------------------------------------


def test_business_days_after_skips_the_weekend() -> None:
    # Monday 2026-12-21 + 7 working days: skips the following weekend (Dec 26-27).
    assert business_days_after(date(2026, 12, 21), 7) == date(2026, 12, 30)


def test_business_days_after_a_friday_skips_to_monday() -> None:
    assert business_days_after(date(2026, 12, 18), 1) == date(2026, 12, 21)
