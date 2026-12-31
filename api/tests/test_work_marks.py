"""Every change to what the work queues read leaves a mark, in the same transaction (ADR 0013):
docs/architecture/work-queue.md. A queue that misses a change would never show it."""

import re
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import acting_as
from app.core.config import get_settings
from app.db.privileges import OWNER_ONLY_TABLES, TABLE_PRIVILEGES
from app.db.temporal import EvidenceSource
from app.db.work_marks import MARKS, NOT_MARKED, trigger_name
from app.facts import REGISTRY
from app.models.financial import Frequency, Income, IncomeType, ResourceType
from app.models.hearings import HearingChannel, HearingOutcome
from app.models.household import RelationshipType
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.models.person import Person
from app.models.work import WorkItem, WorkMark, WorkQueue
from app.rules import Program
from app.services.evidence import Provenance
from app.services.financial import FinancialEvidence
from app.services.household import HouseholdGraph
from app.services.person import PersonService
from app.services.task_queues import TaskQueues, _evidence_models
from tests.db_helpers import RegisterFacts, fti_access
from tests.test_hearings import WRITTEN, Case, _today, app_id, case
from tests.test_ltss_applications import reviewed
from tests.test_record_scope import assister
from tests.test_snap_determinations import Family
from tests.test_snap_determinations import registered as snap_registered

pytestmark = pytest.mark.db

__all__ = ["case", "reviewed", "snap_registered"]  # fixtures

START = date(2026, 1, 1)
SAID = Provenance(source=EvidenceSource.SELF_ATTESTED)
IRS = Provenance(source=EvidenceSource.FDSH_IRS)
Marked = Callable[[], set[uuid.UUID]]


@pytest.fixture
def marked(db_session: Session) -> Marked:
    """The people and applications marked since it was last asked."""
    seen = 0

    def since() -> set[uuid.UUID]:
        nonlocal seen
        db_session.flush()
        rows = db_session.execute(
            select(WorkMark.id, WorkMark.person_id, WorkMark.application_id).where(
                WorkMark.id > seen
            )
        ).all()
        seen = max((r.id for r in rows), default=seen)
        return {r.person_id or r.application_id for r in rows}

    return since


def _person(session: Session) -> uuid.UUID:
    person = Person()
    session.add(person)
    session.flush()
    return person.id


def _wages(session: Session, person: uuid.UUID, said: Provenance = SAID) -> Any:
    return FinancialEvidence(session).record_income(
        person, IncomeType.WAGES, Decimal(100), Frequency.MONTHLY, said, START
    )


# -- which tables mark ------------------------------------------------------------------


def test_every_table_marks_or_says_why_it_does_not() -> None:
    """A new table has to be put in one of the lists, as in ``TABLE_PRIVILEGES``."""
    assert set(MARKS) | set(NOT_MARKED) == set(TABLE_PRIVILEGES)
    assert not set(MARKS) & set(NOT_MARKED)
    assert not OWNER_ONLY_TABLES & {*MARKS, *NOT_MARKED}
    assert all(NOT_MARKED.values())


def test_the_live_triggers_are_the_ones_listed(db_session: Session) -> None:
    rows = db_session.execute(
        text(
            "SELECT c.oid::regclass::text AS on_table, t.tgname, t.tgenabled, t.tgtype, "
            "pg_get_triggerdef(t.oid) AS said FROM pg_trigger t JOIN pg_class c ON c.oid = "
            "t.tgrelid WHERE t.tgfoid = 'rie_mark_work'::regproc"
        )
    ).all()
    live = {r.on_table: tuple(re.findall(r"'([a-z_]+:[a-z_]+)'", r.said)) for r in rows}
    assert live == MARKS
    for row in rows:
        assert (row.tgname, row.tgenabled) == (trigger_name(row.on_table), "O")
        # For each row (1), after it is written, on insert (4) and update (16).
        assert row.tgtype == 1 + 4 + 16, row.on_table


def test_every_kind_of_evidence_marks() -> None:
    """The queue of changes looks in all of them."""
    assert {m.__tablename__ for m in _evidence_models()} <= set(MARKS)


def test_the_queues_read_no_table_that_does_not_mark(
    api: TestClient,
    db_session: Session,
    mint: Callable[..., str],
    snap_registered: None,
    reviewed: None,
) -> None:
    """Whatever they read is marked, or is a figure, a draft or the like. It is read from the
    statements themselves, so a queue that begins to read another table fails here."""
    family = Family(api, db_session, mint)
    assert family.file().complete().determine()["outcome"] == "pass"
    _wages(db_session, family.ids["ana"])
    db_session.commit()

    read: set[str] = set()

    def listen(_c: Any, _u: Any, statement: str, *_: Any) -> None:
        read.update(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_.]+)", statement))

    event.listen(Engine, "before_cursor_execute", listen)
    try:
        found = TaskQueues(db_session).read()
    finally:
        event.remove(Engine, "before_cursor_execute", listen)
    assert found.out.changes and found.out.notices  # it got as far as reading the evidence
    assert {"application", "determination", "income", "relationship"} <= read
    known_as_they_are = {"application_draft", "parameter_load", "parameter_value"}
    assert (read & set(TABLE_PRIVILEGES)) - set(MARKS) <= known_as_they_are


# -- what a change marks ----------------------------------------------------------------


def test_recording_and_closing_evidence_marks_the_person(
    db_session: Session, marked: Marked
) -> None:
    person = _person(db_session)
    db_session.commit()
    assert marked() == {person}
    _wages(db_session, person)
    db_session.commit()
    assert marked() == {person}
    # Closed by SQL, as the evidence repository does it: the ORM's events never see this.
    db_session.execute(
        text(
            "UPDATE income SET recorded_period = "
            "tstzrange(lower(recorded_period), clock_timestamp()) WHERE person_id = :p"
        ),
        {"p": person},
    )
    db_session.commit()
    assert marked() == {person}


def test_one_transaction_marks_a_subject_once(db_session: Session) -> None:
    person = _person(db_session)
    for _ in range(3):
        _wages(db_session, person)
    db_session.commit()
    count = select(WorkMark).where(WorkMark.person_id == person)
    assert len(db_session.scalars(count).all()) == 1
    _wages(db_session, person)
    db_session.commit()
    assert len(db_session.scalars(count).all()) == 2


def test_a_change_undone_leaves_no_mark_and_one_kept_does(
    db_session: Session, marked: Marked
) -> None:
    person = _person(db_session)
    db_session.commit()
    marked()
    _wages(db_session, person)
    db_session.rollback()
    assert marked() == set()
    with pytest.raises(RuntimeError), db_session.begin_nested():
        _wages(db_session, person)
        raise RuntimeError
    _wages(db_session, person)  # the first mark went with the savepoint
    db_session.commit()
    assert marked() == {person}


def test_a_merge_and_undoing_it_mark_both(db_session: Session, marked: Marked) -> None:
    duplicate, survivor = _person(db_session), _person(db_session)
    db_session.commit()
    marked()
    people = PersonService(db_session)
    people.merge(duplicate, survivor, "the same person")
    db_session.commit()
    assert marked() == {duplicate, survivor}
    people.unmerge(duplicate, "not the same person")
    db_session.commit()
    assert marked() == {duplicate, survivor}  # whom it was merged into is only in the old row


def test_what_is_between_two_people_marks_both(db_session: Session, marked: Marked) -> None:
    a, b = _person(db_session), _person(db_session)
    db_session.commit()
    marked()
    graph = HouseholdGraph(db_session)
    for change in (
        lambda: graph.relate(a, b, RelationshipType.PARENT, SAID, START),
        lambda: graph.set_parental_control(b, a, SAID, START),
        lambda: graph.claim_dependent(a, b, 2026, SAID, START),
    ):
        change()
        db_session.commit()
        assert marked() == {a, b}


def test_what_a_resource_is_worth_marks_everyone_who_owns_it(
    db_session: Session, marked: Marked
) -> None:
    a, b, other = _person(db_session), _person(db_session), _person(db_session)
    money = FinancialEvidence(db_session)
    shared = money.create_resource(
        ResourceType.SAVINGS, Decimal(500), {a: Decimal("0.5"), b: Decimal("0.5")}, SAID, START
    )
    money.create_resource(ResourceType.SAVINGS, Decimal(500), {other: Decimal(1)}, SAID, START)
    db_session.commit()
    marked()
    money.revalue(shared.id, date(2026, 2, 1), SAID, fair_market_value=Decimal(900))
    db_session.commit()
    assert marked() == {a, b}


def test_filing_deciding_telling_and_appealing_mark_the_application(
    db_session: Session, marked: Marked, case: Case
) -> None:
    db_session.commit()
    marked()
    row = case.decide()
    application = app_id(row)
    db_session.commit()
    assert marked() == {application, case.person.id}

    db_session.add(
        NoticeDelivery(
            determination_id=row.id,
            person_id=case.person.id,
            language="en",
            method=DeliveryMethod.IN_PERSON,
            given_on=_today(),
            wording_version=1,
            kind="approval",
            created_by="test-suite",
        )
    )
    db_session.commit()
    assert marked() == {application}

    hearing = case.hearings.request(
        row, person_id=case.person.id, requested_on=_today(), channel=HearingChannel.PHONE
    )
    db_session.commit()
    assert marked() == {application}
    case.hearings.schedule(hearing, scheduled_for=datetime(2027, 1, 5, 15, tzinfo=UTC))
    db_session.commit()
    assert marked() == {application}
    case.hearings.decide(
        hearing, outcome=HearingOutcome.UPHELD, decided_on_day=_today(), written=WRITTEN
    )
    db_session.commit()
    assert marked() == {application}


def test_an_application_filed_marks_itself_and_everyone_on_it(
    api: TestClient,
    db_session: Session,
    mint: Callable[..., str],
    marked: Marked,
    snap_registered: None,
    reviewed: None,
) -> None:
    family = Family(api, db_session, mint).file()
    assert marked() == {uuid.UUID(family.application), *family.ids.values()}


def test_federal_tax_information_leaves_no_mark(
    db_session: Session, marked: Marked, register_facts: RegisterFacts
) -> None:
    """Not even that some was recorded."""
    register_facts(REGISTRY)
    person = _person(db_session)
    db_session.commit()
    marked()
    with fti_access():
        _wages(db_session, person, IRS)
        db_session.commit()
        assert db_session.scalar(text("SELECT count(*) FROM fti.fti_income")) == 1
    assert marked() == set()


# -- who writes and sees marks ----------------------------------------------------------


def test_someone_who_sees_little_leaves_a_mark_and_sees_none(
    db_session: Session, marked: Marked
) -> None:
    with acting_as(assister("assister-x")):
        person = _person(db_session)
        db_session.commit()
        assert db_session.scalars(select(WorkMark)).all() == []
    assert marked() == {person}


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO work_mark (person_id, xid) VALUES (gen_random_uuid(), 1)",
        "UPDATE work_mark SET done_at = now()",
        "DELETE FROM work_mark",
        "UPDATE work_item SET closed_at = now()",
        "DELETE FROM work_item",
        "ALTER TABLE income DISABLE TRIGGER tr_income_marks_work",
    ],
)
def test_the_api_cannot_write_or_remove_one(db_session: Session, sql: str) -> None:
    with pytest.raises(DBAPIError, match=r"permission denied|must be owner"):
        db_session.execute(text(sql))
    db_session.rollback()


def test_the_function_has_its_owners_rights_and_nobody_may_call_it(db_session: Session) -> None:
    secdef, config, public, callable_ = db_session.execute(
        text(
            "SELECT prosecdef, proconfig, "
            "(SELECT count(*) FROM aclexplode(proacl) a WHERE a.grantee = 0), "
            "has_function_privilege('rie_mark_work()', 'EXECUTE') "
            "FROM pg_proc WHERE proname = 'rie_mark_work'"
        )
    ).one()
    assert (secdef, config, public) == (True, ["search_path=public, pg_temp"], 0)
    assert callable_ is False


# -- marks never get in the way ---------------------------------------------------------


@pytest.fixture
def another_session(db_session: Session) -> Iterator[Session]:
    engine = create_engine(
        str(get_settings().database_url).replace("postgresql://", "postgresql+psycopg://", 1)
    )
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


def test_two_who_change_one_persons_records_never_wait_for_each_other(
    db_session: Session, another_session: Session, marked: Marked
) -> None:
    person = _person(db_session)
    db_session.commit()
    marked()
    _wages(db_session, person)  # not committed yet
    db_session.flush()
    another_session.execute(text("SET LOCAL lock_timeout = '2s'"))
    _wages(another_session, person)
    another_session.commit()
    db_session.commit()
    marks = db_session.scalars(select(WorkMark).where(WorkMark.person_id == person)).all()
    assert len(marks) == 3  # the person's own, and one for each


def test_a_transaction_number_used_again_after_a_restore_still_marks(
    owner_session: Session,
) -> None:
    """A backup restored elsewhere begins its numbers again; the old marks are still there."""
    person = uuid.uuid4()
    add = text(
        "INSERT INTO work_mark (person_id, xid, marked_at) VALUES (:p, 7, :at) "
        "ON CONFLICT DO NOTHING RETURNING id"
    )
    before, after = "2026-01-01 00:00+00", "2026-06-01 00:00+00"
    assert owner_session.scalar(add, {"p": person, "at": before}) is not None
    assert owner_session.scalar(add, {"p": person, "at": before}) is None
    assert owner_session.scalar(add, {"p": person, "at": after}) is not None


# -- the items --------------------------------------------------------------------------


def _item(case: Case, application: uuid.UUID, **changes: Any) -> WorkItem:
    said: dict[str, Any] = {
        "queue": WorkQueue.TO_DECIDE,
        "program": Program.MSP,
        "kind": "msp",
        "applicant_person_id": case.person.id,
        "person_id": case.person.id,
        "application_id": application,
        "sort_at": datetime(2026, 11, 4, tzinfo=UTC),
    }
    return WorkItem(**(said | changes))


def test_a_thing_waits_once_at_a_time(owner_session: Session, case: Case) -> None:
    application = case.application()
    case.determinations.session.commit()
    first = _item(case, application)
    owner_session.add(first)
    owner_session.commit()
    owner_session.add(_item(case, application))
    with pytest.raises(IntegrityError, match="uq_work_item_open"):
        owner_session.commit()
    owner_session.rollback()
    first.closed_at = first.opened_at
    owner_session.add(_item(case, application))  # it waits again, later
    owner_session.commit()
    assert len(owner_session.scalars(select(WorkItem)).all()) == 2


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"application_id": None}, "names_its_subject"),
        ({"queue": WorkQueue.NOTICE}, "names_its_subject"),
        ({"queue": WorkQueue.CHANGE}, "names_its_subject"),
        ({"queue": WorkQueue.RENEWAL}, "names_its_subject"),
        ({"queue": WorkQueue.RESTORATION}, "names_its_subject"),
        ({"queue": WorkQueue.REMINDER}, "names_its_subject"),
        ({"queue": WorkQueue.HEARING}, "names_its_subject"),
        ({"closed_at": datetime(2020, 1, 1, tzinfo=UTC)}, "closed_after_opened"),
        ({"show_from": date(2027, 2, 1), "show_until": date(2027, 1, 1)}, "shown_in_order"),
    ],
)
def test_an_item_that_makes_no_sense_is_refused(
    owner_session: Session, case: Case, changes: dict[str, Any], constraint: str
) -> None:
    application = case.application()
    case.determinations.session.commit()
    owner_session.add(_item(case, application, **changes))
    with pytest.raises(IntegrityError, match=constraint):
        owner_session.commit()


def test_income_is_still_append_only(db_session: Session) -> None:
    """The mark comes after the guard: it changes nothing about what may be written."""
    person = _person(db_session)
    row = _wages(db_session, person)
    db_session.commit()
    with pytest.raises(DBAPIError, match="permission denied"):
        db_session.execute(text("UPDATE income SET amount = 1 WHERE id = :i"), {"i": row.id})
    db_session.rollback()
    assert db_session.scalars(select(Income.amount)).all() == [Decimal(100)]
