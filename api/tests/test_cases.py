"""Continuity across renewals (#45, ADR 0008): docs/adr/0008-case-continuity.md.

SNAP's hook into ``SnapDeterminationService.determine`` and MSP/EAD/LTSS/MAGI's shared hook into
``SsiEligibility.grant`` (through ``ApplicationService.determine``) are tested here;
``CaseService`` itself has no HTTP surface yet (#45 is still open for the worker's screens and the
renewal process: ex parte renewal, a prepopulated form, the notice when coverage lapses)."""

import uuid
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.application import Application, ApplicationStatus
from app.models.case import Case, CaseStatus
from app.models.person import Person
from app.rules import Program
from app.services import snap_changes
from app.services.cases import CaseService
from app.services.parameters import load_parameters
from tests.db_helpers import DemoMode, verify_all
from tests.figures import draft_figures
from tests.test_magi_applications import alone as magi_alone
from tests.test_magi_applications import decided as magi_decided
from tests.test_magi_applications import file as magi_file
from tests.test_magi_applications import ids as magi_ids
from tests.test_magi_applications import reviewed as magi_reviewed
from tests.test_magi_applications import worker as magi_worker
from tests.test_snap_determinations import (
    Family,
    Mint,
    TestClient,
    _again,
    _prove_income,
    _urgent,
    family,
    registered,
)
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "magi_reviewed", "magi_worker", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


def _application(session: Session, program: Program, person_id: uuid.UUID) -> Application:
    application = Application(
        program=program,
        applicant_person_id=person_id,
        application_date=date(2026, 11, 4),
        status=ApplicationStatus.SUBMITTED,
        created_by="test-suite",
    )
    session.add(application)
    session.flush()
    return application


def _case(session: Session, application_id: object, person_id: uuid.UUID) -> Case | None:
    """As recorded now: the API decides through its own session and connection, so this one has
    to be told its identity-mapped rows may be stale, not just commit its own (empty) work."""
    session.commit()
    session.expire_all()
    return CaseService(session).of_application(uuid.UUID(str(application_id)), person_id)


def test_a_first_approval_opens_a_case(family: Family) -> None:
    shown = _urgent(family).determine()
    assert shown["outcome"] == "pass"
    case = _case(family.session, family.application, family.ids["ana"])
    assert case is not None
    assert (case.program, case.status) == (Program.SNAP, CaseStatus.OPEN)
    assert case.case_head_person_id == family.ids["ana"]
    assert case.opened_from_application_id == uuid.UUID(family.application)
    assert case.renewal_due_date == date.fromisoformat(shown["values"]["certification_end"])


def test_a_denial_opens_no_case(family: Family) -> None:
    wages = {"person": "ana", "type": "wages", "amount": "9000.00", "frequency": "monthly"}
    shown = family.file(income=[wages]).complete().determine()
    assert shown["outcome"] == "fail"
    assert _case(family.session, family.application, family.ids["ana"]) is None


def test_a_recertification_filed_within_the_period_continues_the_same_case(
    family: Family,
) -> None:
    """RI has no 30-day late-filing grace period (218-RICR-20-00-1 section 1.7(A)(2)): filed
    while still certified, this is a true recertification (docs/research/03-snap.md section
    4.4) and continues the first application's case."""
    _urgent(family)
    _prove_income(family)
    first = family.determine()
    opened = _case(family.session, family.application, family.ids["ana"])
    assert opened is not None

    _again(family, date(2026, 12, 2))
    _prove_income(family, date(2026, 12, 2))
    second = family.determine()
    assert second["outcome"] == "pass"
    continued = _case(family.session, family.application, family.ids["ana"])
    assert continued is not None
    assert continued.id == opened.id
    assert continued.opened_from_application_id == uuid.UUID(first["application_id"])
    assert continued.renewal_due_date == date.fromisoformat(second["values"]["certification_end"])


def test_a_filing_with_nothing_to_continue_opens_its_own_case(db_session: Session) -> None:
    """218-RICR-20-00-1 section 1.7(A)(2): a recertification filed after its certification
    period has expired finds no prior application still certifying the household, and
    ``CaseService`` opens a case of its own for it, the same as for any first-time application.
    Fitting a real certification period and its expiry inside the test fixtures' in-force
    window and before today, both at once, is not possible with real dates, so this is tested
    at the service level with two bare applications instead of a full filing and decision."""
    person = Person()
    db_session.add(person)
    db_session.flush()
    applications = [_application(db_session, Program.SNAP, person.id) for _ in range(2)]

    cases = CaseService(db_session)
    first = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[0],
        person_id=person.id,
        continues_application_id=None,
        renewal_due_date=date(2027, 10, 31),
    )
    second = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[1],
        person_id=person.id,
        continues_application_id=None,  # unrelated: nothing still certifies this household
        renewal_due_date=date(2026, 12, 4),
    )
    db_session.commit()
    assert second.id != first.id
    assert second.opened_from_application_id == applications[1].id
    assert cases.of_application(applications[1].id, person.id).id == second.id
    assert cases.of_application(applications[0].id, person.id).id == first.id


def test_a_later_month_of_the_same_certification_period_does_not_reopen_the_case(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    day = date(2026, 11, 20)
    _urgent(family, day)
    _prove_income(family, day)
    first = family.determine()
    opened = _case(family.session, family.application, family.ids["ana"])
    assert opened is not None

    monkeypatch.setattr(snap_changes, "decided_on", lambda _: day)
    later = family.determine(month="2026-12-01")
    assert later["outcome"] == "pass"
    still = _case(family.session, family.application, family.ids["ana"])
    assert still is not None
    assert still.id == opened.id
    assert still.renewal_due_date == date.fromisoformat(first["values"]["certification_end"])


def test_a_demo_decision_opens_no_case(
    api: TestClient,
    db_session: Session,
    owner_session: Session,
    mint: Mint,
    registered: None,
    demo_mode: DemoMode,
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    family = Family(api, db_session, mint)
    demo = _urgent(family).determine()
    assert demo["demo"] is True
    assert _case(family.session, family.application, family.ids["ana"]) is None


def test_a_magi_pass_opens_a_case(
    api: TestClient, magi_worker: dict[str, str], magi_reviewed: None, db_session: Session
) -> None:
    """MAGI shares ``ApplicationService.determine`` with MSP, EAD and LTSS (#42, #45): nothing
    MAGI-specific was wired for it to open or continue a case through ``SsiEligibility.grant``."""
    created = magi_file(api, magi_worker, magi_alone(indian_health_eligible=False))
    who = magi_ids(created)["dad"]
    verify_all(db_session)
    out = magi_decided(api, magi_worker, created["application_id"])
    [granted] = out["granted"]
    case = _case(db_session, created["application_id"], uuid.UUID(who))
    assert case is not None
    assert (case.program, case.status) == (Program.MAGI_MEDICAID, CaseStatus.OPEN)
    assert case.case_head_person_id == uuid.UUID(who)
    assert case.opened_from_application_id == uuid.UUID(created["application_id"])
    assert case.renewal_due_date == date.fromisoformat(granted["end"])


def test_every_case_is_scoped_to_one_program(family: Family) -> None:
    _urgent(family).determine()
    cases = family.session.scalars(select(Case)).all()
    assert {c.program for c in cases} == {Program.SNAP}


def test_of_application_is_none_without_a_case_or_an_application(db_session: Session) -> None:
    person = Person()
    db_session.add(person)
    db_session.flush()
    cases = CaseService(db_session)
    assert cases.of_application(uuid.uuid4(), person.id) is None  # no such application

    application = _application(db_session, Program.SNAP, person.id)
    db_session.commit()
    assert cases.of_application(application.id, person.id) is None  # not linked to any case


def test_of_application_is_per_person(db_session: Session) -> None:
    """An application with several applying people continues a different case for each
    (MSP, EAD, LTSS can decide more than one person on the same filing)."""
    applicant, spouse = Person(), Person()
    db_session.add_all([applicant, spouse])
    db_session.flush()
    application = _application(db_session, Program.MSP, applicant.id)

    cases = CaseService(db_session)
    their_case = cases.continue_or_open(
        program=Program.MSP,
        application=application,
        person_id=applicant.id,
        renewal_due_date=date(2027, 11, 1),
    )
    spouse_case = cases.continue_or_open(
        program=Program.MSP,
        application=application,
        person_id=spouse.id,
        renewal_due_date=date(2027, 11, 1),
    )
    db_session.commit()
    assert their_case.id != spouse_case.id
    assert cases.of_application(application.id, applicant.id).id == their_case.id
    assert cases.of_application(application.id, spouse.id).id == spouse_case.id


def test_continue_or_open_is_a_no_op_once_already_recorded(db_session: Session) -> None:
    """Calling it again with the same renewal date, already linked, changes nothing and records
    no further audit event (#45: a defensive re-decide should not thrash the case)."""
    person = Person()
    db_session.add(person)
    db_session.flush()
    application = _application(db_session, Program.SNAP, person.id)

    cases = CaseService(db_session)
    due = date(2027, 10, 31)
    first = cases.continue_or_open(
        program=Program.SNAP,
        application=application,
        person_id=person.id,
        continues_application_id=None,
        renewal_due_date=due,
    )
    again = cases.continue_or_open(
        program=Program.SNAP,
        application=application,
        person_id=person.id,
        continues_application_id=application.id,
        renewal_due_date=due,
    )
    db_session.commit()
    assert again.id == first.id
    assert again.renewal_due_date == due


def test_due_for_renewal_finds_only_open_cases_due_by_the_day(db_session: Session) -> None:
    person = Person()
    db_session.add(person)
    db_session.flush()
    applications = [_application(db_session, Program.SNAP, person.id) for _ in range(3)]

    cases = CaseService(db_session)
    due_soon = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[0],
        person_id=person.id,
        continues_application_id=None,
        renewal_due_date=date(2026, 12, 1),
    )
    cases.continue_or_open(
        program=Program.SNAP,
        application=applications[1],
        person_id=person.id,
        continues_application_id=None,
        renewal_due_date=date(2027, 6, 1),  # not due yet
    )
    closed = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[2],
        person_id=person.id,
        continues_application_id=None,
        renewal_due_date=date(2026, 12, 1),
    )
    closed.status = CaseStatus.CLOSED
    db_session.commit()

    found = cases.due_for_renewal(Program.SNAP, date(2026, 12, 1))
    assert [c.id for c in found] == [due_soon.id]


def test_open_for_finds_the_persons_open_case_of_a_program(db_session: Session) -> None:
    person, other = Person(), Person()
    db_session.add_all([person, other])
    db_session.flush()
    cases = CaseService(db_session)
    application = _application(db_session, Program.MSP, person.id)
    opened = cases.continue_or_open(
        program=Program.MSP,
        application=application,
        person_id=person.id,
        renewal_due_date=date(2027, 11, 1),
    )
    db_session.commit()

    assert cases.open_for(person.id, Program.MSP).id == opened.id
    assert cases.open_for(person.id, Program.NON_MAGI_MEDICAID) is None  # a different program
    assert cases.open_for(other.id, Program.MSP) is None  # a different person


def test_latest_application_finds_the_most_recently_linked_filing(db_session: Session) -> None:
    """The one to redecide for a renewal, ex parte (#45): the case's newest linked application,
    not its first (``opened_from_application_id``) — a case can be renewed more than once."""
    person = Person()
    db_session.add(person)
    db_session.flush()
    cases = CaseService(db_session)
    first = _application(db_session, Program.MSP, person.id)
    case = cases.continue_or_open(
        program=Program.MSP,
        application=first,
        person_id=person.id,
        renewal_due_date=date(2027, 11, 1),
    )
    db_session.commit()
    assert cases.latest_application(case.id, person.id) == first.id

    second = _application(db_session, Program.MSP, person.id)
    cases.continue_or_open(
        program=Program.MSP,
        application=second,
        person_id=person.id,
        existing_case=case,
        renewal_due_date=date(2028, 11, 1),
    )
    db_session.commit()
    assert cases.latest_application(case.id, person.id) == second.id


def test_latest_application_is_none_without_a_link(db_session: Session) -> None:
    person = Person()
    db_session.add(person)
    db_session.flush()
    cases = CaseService(db_session)
    assert cases.latest_application(uuid.uuid4(), person.id) is None
