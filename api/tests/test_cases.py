"""Continuity across renewals (#45, ADR 0008): docs/adr/0008-case-continuity.md.

Only SNAP's hook into ``SnapDeterminationService.determine`` is tested here; the ``CaseService``
itself has no HTTP surface yet (#45 is still open for the worker's screens and the other
programs)."""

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
from tests.db_helpers import DemoMode
from tests.figures import draft_figures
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

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


def _case(session: Session, application_id: object) -> Case | None:
    """As recorded now: the API decides through its own session and connection, so this one has
    to be told its identity-mapped rows may be stale, not just commit its own (empty) work."""
    session.commit()
    session.expire_all()
    application = session.get(Application, application_id)
    if application is None or application.continues_case_id is None:
        return None
    return session.get(Case, application.continues_case_id)


def test_a_first_approval_opens_a_case(family: Family) -> None:
    shown = _urgent(family).determine()
    assert shown["outcome"] == "pass"
    case = _case(family.session, family.application)
    assert case is not None
    assert (case.program, case.status) == (Program.SNAP, CaseStatus.OPEN)
    assert case.case_head_person_id == family.ids["ana"]
    assert case.opened_from_application_id == uuid.UUID(family.application)
    assert case.renewal_due_date == date.fromisoformat(shown["values"]["certification_end"])


def test_a_denial_opens_no_case(family: Family) -> None:
    wages = {"person": "ana", "type": "wages", "amount": "9000.00", "frequency": "monthly"}
    shown = family.file(income=[wages]).complete().determine()
    assert shown["outcome"] == "fail"
    assert _case(family.session, family.application) is None


def test_a_recertification_filed_within_the_period_continues_the_same_case(
    family: Family,
) -> None:
    """RI has no 30-day late-filing grace period (218-RICR-20-00-1 section 1.7(A)(2)): filed
    while still certified, this is a true recertification (docs/research/03-snap.md section
    4.4) and continues the first application's case."""
    _urgent(family)
    _prove_income(family)
    first = family.determine()
    opened = _case(family.session, family.application)
    assert opened is not None

    _again(family, date(2026, 12, 2))
    _prove_income(family, date(2026, 12, 2))
    second = family.determine()
    assert second["outcome"] == "pass"
    continued = _case(family.session, family.application)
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
    applications = [
        Application(
            program=Program.SNAP,
            applicant_person_id=person.id,
            application_date=date(2026, 11, 4),
            status=ApplicationStatus.SUBMITTED,
            created_by="test-suite",
        )
        for _ in range(2)
    ]
    db_session.add_all(applications)
    db_session.flush()

    cases = CaseService(db_session)
    first = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[0],
        continues_application_id=None,
        case_head_person_id=person.id,
        renewal_due_date=date(2027, 10, 31),
    )
    second = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[1],
        continues_application_id=None,  # unrelated: nothing still certifies this household
        case_head_person_id=person.id,
        renewal_due_date=date(2026, 12, 4),
    )
    db_session.commit()
    assert second.id != first.id
    assert second.opened_from_application_id == applications[1].id
    assert cases.of_application(applications[1].id).id == second.id
    assert cases.of_application(applications[0].id).id == first.id


def test_a_later_month_of_the_same_certification_period_does_not_reopen_the_case(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    day = date(2026, 11, 20)
    _urgent(family, day)
    _prove_income(family, day)
    first = family.determine()
    opened = _case(family.session, family.application)
    assert opened is not None

    monkeypatch.setattr(snap_changes, "decided_on", lambda _: day)
    later = family.determine(month="2026-12-01")
    assert later["outcome"] == "pass"
    still = _case(family.session, family.application)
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
    assert _case(family.session, family.application) is None


def test_every_case_is_scoped_to_one_program(family: Family) -> None:
    _urgent(family).determine()
    cases = family.session.scalars(select(Case)).all()
    assert {c.program for c in cases} == {Program.SNAP}


def test_of_application_is_none_without_a_case_or_an_application(db_session: Session) -> None:
    cases = CaseService(db_session)
    assert cases.of_application(uuid.uuid4()) is None  # no such application

    person = Person()
    db_session.add(person)
    db_session.flush()
    application = Application(
        program=Program.SNAP,
        applicant_person_id=person.id,
        application_date=date(2026, 11, 4),
        status=ApplicationStatus.SUBMITTED,
        created_by="test-suite",
    )
    db_session.add(application)
    db_session.commit()
    assert cases.of_application(application.id) is None  # not linked to any case


def test_continue_or_open_is_a_no_op_once_already_recorded(db_session: Session) -> None:
    """Calling it again with the same renewal date, already linked, changes nothing and records
    no further audit event (#45: a defensive re-decide should not thrash the case)."""
    person = Person()
    db_session.add(person)
    db_session.flush()
    application = Application(
        program=Program.SNAP,
        applicant_person_id=person.id,
        application_date=date(2026, 11, 4),
        status=ApplicationStatus.SUBMITTED,
        created_by="test-suite",
    )
    db_session.add(application)
    db_session.flush()

    cases = CaseService(db_session)
    due = date(2027, 10, 31)
    first = cases.continue_or_open(
        program=Program.SNAP,
        application=application,
        continues_application_id=None,
        case_head_person_id=person.id,
        renewal_due_date=due,
    )
    again = cases.continue_or_open(
        program=Program.SNAP,
        application=application,
        continues_application_id=application.id,
        case_head_person_id=person.id,
        renewal_due_date=due,
    )
    db_session.commit()
    assert again.id == first.id
    assert again.renewal_due_date == due


def test_due_for_renewal_finds_only_open_cases_due_by_the_day(db_session: Session) -> None:
    person = Person()
    db_session.add(person)
    db_session.flush()
    applications = [
        Application(
            program=Program.SNAP,
            applicant_person_id=person.id,
            application_date=date(2026, 11, 4),
            status=ApplicationStatus.SUBMITTED,
            created_by="test-suite",
        )
        for _ in range(3)
    ]
    db_session.add_all(applications)
    db_session.flush()

    cases = CaseService(db_session)
    due_soon = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[0],
        continues_application_id=None,
        case_head_person_id=person.id,
        renewal_due_date=date(2026, 12, 1),
    )
    cases.continue_or_open(
        program=Program.SNAP,
        application=applications[1],
        continues_application_id=None,
        case_head_person_id=person.id,
        renewal_due_date=date(2027, 6, 1),  # not due yet
    )
    closed = cases.continue_or_open(
        program=Program.SNAP,
        application=applications[2],
        continues_application_id=None,
        case_head_person_id=person.id,
        renewal_due_date=date(2026, 12, 1),
    )
    closed.status = CaseStatus.CLOSED
    db_session.commit()

    found = cases.due_for_renewal(Program.SNAP, date(2026, 12, 1))
    assert [c.id for c in found] == [due_soon.id]
