"""What keeps an everyday page as quick with 300,000 applications as with a few
(docs/architecture/load-test.md): each question a page asks can be answered from an index.

With sequential scans discouraged PostgreSQL still chooses one when no index can be used, so a
plan with one in it is a question that reads the whole table."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, event, select, text
from sqlalchemy.orm import Session

from app.core.audit import AuditContext, acting_as
from app.models.determinations import Determination, about
from app.models.person import Person
from app.schemas.snap_application import SnapApplicationListIn
from app.services.determinations import DeterminationService
from app.services.magi_applications import MagiApplicationService
from app.services.person import PersonService
from app.services.person_case import PersonCase
from app.services.snap_applications import SnapApplicationService
from app.services.snap_interviews import interviews
from tests.test_determinations import _determine, setup
from tests.test_record_scope import WORKER, _create, assister, people

__all__ = ["people", "setup"]  # fixtures, used by name


def _plans(session: Session, ask: Callable[[], Any]) -> str:
    """How PostgreSQL would answer everything ``ask`` sends, as the API's role."""
    sent: list[tuple[str, Any]] = []

    def keep(_c: Any, _cur: Any, statement: str, given: Any, *_: Any) -> None:
        if statement.startswith("SELECT") and "set_config" not in statement:
            sent.append((statement, given))

    event.listen(Engine, "before_cursor_execute", keep)
    try:
        ask()
    finally:
        event.remove(Engine, "before_cursor_execute", keep)
    assert sent
    session.execute(text("SET LOCAL enable_seqscan = off"))
    connection = session.connection()
    return "\n".join(
        row[0]
        for statement, given in sent
        for row in connection.exec_driver_sql(f"EXPLAIN {statement}", given)
    )


@pytest.fixture
def someone(people: PersonService) -> uuid.UUID:
    return _create(people, "Avery")


def test_a_person_s_case_reads_no_whole_table(db_session: Session, someone: uuid.UUID) -> None:
    case = PersonCase(db_session, someone)
    plans = _plans(db_session, lambda: (case._applications(), case._determinations()))
    assert "Seq Scan" not in plans


def test_the_records_merged_into_one_are_found_by_an_index(
    db_session: Session, people: PersonService, someone: uuid.UUID
) -> None:
    plans = _plans(db_session, lambda: people.records_of(someone))
    assert "ix_person_merged_into_person_id" in plans


@pytest.mark.parametrize("oldest_first", [False, True])
def test_a_page_of_applications_is_read_in_order(db_session: Session, oldest_first: bool) -> None:
    service = SnapApplicationService(db_session)
    how = SnapApplicationListIn(oldest_first=oldest_first)
    plans = _plans(db_session, lambda: service.list_applications(how))
    assert "ix_application_program_date" in plans
    assert "Seq Scan on application" not in plans


def test_interviews_are_found_by_the_applicant(db_session: Session) -> None:
    plans = _plans(db_session, lambda: interviews(db_session, uuid.uuid4()))
    assert "person_id = (InitPlan" in plans


def test_only_the_applications_on_the_page_are_asked_whether_they_are_decided(
    db_session: Session,
) -> None:
    these = [uuid.uuid4()]
    service = MagiApplicationService(db_session)
    asked = str(service._decided(these))
    assert asked.count("determination.application_id IN") == 2  # who has one, and who has one open
    assert "application_id IS NOT NULL" not in asked


def test_decisions_naming_someone_give_ids_in_scope_only(
    setup: tuple[DeterminationService, uuid.UUID],
) -> None:
    """The function runs with its owner's rights, past row-level security, so it has to check the
    context and the scope itself (migration 0040)."""
    service, applicant = setup
    session = service.session
    secdef, config, public = session.execute(
        text(
            "SELECT prosecdef, proconfig, "
            "(SELECT count(*) FROM aclexplode(proacl) a WHERE a.grantee = 0) "
            "FROM pg_proc WHERE proname = 'rie_determinations_naming'"
        )
    ).one()
    assert (secdef, config, public) == (True, ["search_path=public, pg_temp"], 0)

    spouse, stranger = Person(), Person()
    session.add_all([spouse, stranger])
    session.commit()
    row = _determine(service, applicant, people=[spouse.id])
    asked = text("SELECT rie_determinations_naming(:p)")

    def named(person: uuid.UUID, who: AuditContext = WORKER) -> list[uuid.UUID]:
        with acting_as(who):
            found = list(
                session.scalars(text("SELECT rie_determinations_naming(:p)"), {"p": person})
            )
            session.rollback()
        return found

    spouse_id, row_id = spouse.id, row.id
    assert named(spouse_id) == [row_id]
    assert named(stranger.id) == [] and named(applicant) == []  # who applied isn't "someone else"
    assert named(spouse_id, assister("someone-else")) == []
    session.execute(text("SELECT set_config('rie.actor', '', true)"))
    assert session.scalars(asked, {"p": spouse_id}).all() == []
    session.rollback()


def test_a_decision_is_found_through_whoever_it_names(
    setup: tuple[DeterminationService, uuid.UUID], owner_session: Session
) -> None:
    service, applicant = setup
    spouse = Person()
    service.session.add(spouse)
    service.session.commit()
    row = _determine(service, applicant, people=[spouse.id])
    for person in (applicant, spouse.id):
        found = service.session.scalars(select(Determination.id).where(about(person))).all()
        assert found == [row.id]
    # The function's own question, asked as its owner, can use the index.
    owner_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = owner_session.scalars(
        text("EXPLAIN SELECT id FROM determination WHERE other_person_ids @> ARRAY[:p]::uuid[]"),
        {"p": applicant},
    ).all()
    assert "ix_determination_other_person_ids" in "\n".join(plan)
