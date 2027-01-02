"""Audit log: fail-closed context, what gets recorded, hash chain, immutability, partitions."""

import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.core import audit as core_audit
from app.core.audit import (
    ActorType,
    AuditAction,
    AuditContext,
    AuditContextError,
    Outcome,
    Purpose,
    RecordScope,
    acting_as,
    current_context,
)
from app.core.config import get_settings
from app.core.crypto import FieldCipher, StaticKeyProvider
from app.db.session import _session_factory, get_audit_engine, get_engine
from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.main import create_app
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.financial import Frequency, IncomeType, ResourceType
from app.models.household import Relationship
from app.models.person import IdentifierType, SexAtBirth
from app.models.status import (
    CoverageType,
    DisabilitySource,
    DisabilityType,
    ImmigrationDocumentType,
    ImmigrationStatus,
)
from app.services.audit import AuditLog, Event, _Batches, default_audit_log, subjects_of
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.financial import FinancialEvidence
from app.services.household import AddressIn, HouseholdGraph
from app.services.person import DemographicsIn, NameIn, PersonService
from app.services.status import StatusEvidence
from tests.db_helpers import RegisterFacts, fti_access

pytestmark = pytest.mark.db

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
IRS = Provenance(source=EvidenceSource.FDSH_IRS)
START = date(2026, 1, 1)
# Synthetic SSN (area 900, group 01-49) and synthetic document/account numbers.
SSN = "900-01-0001"
WORKER = AuditContext("worker-0001", ActorType.USER, Purpose.CASE_MANAGEMENT)


def _events(db: Session) -> list[AuditEvent]:
    db.expire_all()
    return list(db.scalars(select(AuditEvent).order_by(AuditEvent.seq)))


def _person(db: Session) -> uuid.UUID:
    svc = PersonService(db)
    person = svc.create_person(
        SELF,
        START,
        NameIn(given_name="Synthetic", family_name="Person"),
        DemographicsIn(date_of_birth=date(1980, 1, 1), sex_at_birth=SexAtBirth.FEMALE),
    )
    db.commit()
    return person.id


@pytest.fixture
def no_context() -> Iterator[None]:
    token = core_audit._context.set(None)
    yield
    core_audit._context.reset(token)


# -- context -------------------------------------------------------------------------------


def test_audited_operations_fail_closed_without_context(
    db_session: Session, owner_session: Session, no_context: None
) -> None:
    with pytest.raises(AuditContextError, match="no audit context"):
        current_context()
    # Two layers: the database refuses the API role's write (row-level security) ...
    with pytest.raises(DBAPIError, match="row-level security"):
        _person(db_session)
    db_session.rollback()
    # ... and the application refuses even where RLS does not bind (the owner).
    with pytest.raises(AuditContextError, match="no audit context"):
        _person(owner_session)
    owner_session.rollback()
    assert owner_session.scalar(text("SELECT count(*) FROM audit_event")) == 0


def test_context_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(AuditContextError, match="needs an actor"):
        AuditContext("  ", ActorType.USER, Purpose.CASE_MANAGEMENT)
    with pytest.raises(AuditContextError, match="needs a reason"):
        AuditContext("w", ActorType.USER, Purpose.BREAK_THE_GLASS, reason=" ")
    assert AuditContext("w", ActorType.USER, Purpose.BREAK_THE_GLASS, reason="on call").reason
    monkeypatch.setattr(core_audit, "get_settings", lambda: SimpleNamespace(is_production=True))
    with pytest.raises(AuditContextError, match="not allowed in production"):
        AuditContext("w", ActorType.SYSTEM, Purpose.TESTING)
    assert AuditContext("w", ActorType.USER, Purpose.APPEAL).purpose is Purpose.APPEAL


def test_acting_as_nests_and_restores(audit_actor: AuditContext) -> None:
    with acting_as(WORKER):
        assert current_context() is WORKER
    assert current_context() is audit_actor


# -- what is recorded ----------------------------------------------------------------------


def test_writes_record_who_what_and_whose(db_session: Session) -> None:
    with acting_as(WORKER):
        person_id = _person(db_session)
    events = _events(db_session)
    assert [(e.action, e.resource_type) for e in events] == [
        (AuditAction.CREATE, "person_name"),
        (AuditAction.CREATE, "person_demographic"),
        (AuditAction.CREATE, "person"),
    ]
    for e in events:
        assert e.actor_id == "worker-0001" and e.actor_type is ActorType.USER
        assert e.purpose is Purpose.CASE_MANAGEMENT and e.outcome is Outcome.SUCCESS
        assert e.subject_person_ids == [person_id]
        assert e.data_classes == ["pii"] and len(e.resource_ids) == 1
    # Never a value: no names or dates anywhere in the events.
    blob = repr([(e.fields, e.resource_type, e.reason) for e in events])
    assert "Synthetic" not in blob and "1980" not in blob


def test_corrections_changes_and_retractions(db_session: Session) -> None:
    person_id = _person(db_session)
    svc = PersonService(db_session)
    (name,) = svc.names.as_of(START, person_id=person_id)
    seq_before = _events(db_session)[-1].seq
    fixed = svc.names.correct(name.fact_id, SELF, family_name="Persona")
    db_session.commit()
    changed = svc.names.change(fixed.lineage_id, date(2026, 6, 1), SELF, family_name="Other")
    db_session.commit()
    svc.names.retract(changed.fact_id)
    db_session.commit()
    events = [e for e in _events(db_session) if e.seq > seq_before]
    assert [e.action for e in events] == [
        AuditAction.UPDATE,
        AuditAction.UPDATE,
        AuditAction.DELETE,
    ]
    assert events[0].resource_ids == [fixed.id]
    assert set(events[1].resource_ids) == {changed.id} | {
        r.id for r in svc.names.history(fixed.fact_id) if r.valid_period.upper
    }
    assert events[2].resource_ids == [changed.id]


def test_identifier_search_and_reveal(db_session: Session) -> None:
    person_id = _person(db_session)
    svc = PersonService(db_session)
    ident = svc.add_identifier(person_id, IdentifierType.SSN, SSN, SELF, START)
    db_session.commit()
    seq_before = _events(db_session)[-1].seq
    with acting_as(WORKER):
        assert [p.id for p in svc.find_people_by_identifier(IdentifierType.SSN, SSN)] == [person_id]
        assert svc.find_people_by_identifier(IdentifierType.SSN, "900-01-0002") == []
        assert svc.reveal_identifier(ident) == "900010001"
    search, empty, reveal = [e for e in _events(db_session) if e.seq > seq_before]
    assert (search.action, search.resource_ids, search.subject_person_ids) == (
        AuditAction.SEARCH,
        [ident.id],
        [person_id],
    )
    assert search.fields == ["value:ssn"]
    assert (empty.action, empty.resource_ids, empty.subject_person_ids) == (
        AuditAction.SEARCH,
        [],
        [],
    )
    assert (reveal.action, reveal.resource_ids, reveal.fields) == (
        AuditAction.REVEAL,
        [ident.id],
        ["value"],
    )
    for e in (search, empty, reveal):
        assert "900" not in repr((e.fields, e.resource_type))


def test_key_rotation_is_an_update_not_a_reveal(db_session: Session) -> None:
    keys = {"t-old": b"o" * 32, "t2": b"n" * 32}
    old = PersonService(db_session, FieldCipher(StaticKeyProvider(keys, "t-old", b"i" * 32)))
    new = PersonService(db_session, FieldCipher(StaticKeyProvider(keys, "t2", b"i" * 32)))
    person_id = _person(db_session)
    ident = old.add_identifier(person_id, IdentifierType.SSN, SSN, SELF, START)
    db_session.commit()
    seq_before = _events(db_session)[-1].seq
    rotated = new.rotate_identifier(ident)
    db_session.commit()
    assert rotated is not None
    events = [e for e in _events(db_session) if e.seq > seq_before]
    assert [(e.action, e.resource_ids) for e in events] == [(AuditAction.UPDATE, [rotated.id])]


def test_data_classes_follow_source_table_and_fact_type(
    db_session: Session, register_facts: RegisterFacts
) -> None:
    person_id = _person(db_session)
    register_facts(REGISTRY)
    db_session.commit()
    seq_before = _events(db_session)[-1].seq
    fin = FinancialEvidence(db_session)
    with fti_access():
        fin.record_income(
            person_id, IncomeType.INTEREST, Decimal("5"), Frequency.ANNUALLY, IRS, START
        )
    fin.record_income(person_id, IncomeType.WAGES, Decimal("9"), Frequency.MONTHLY, SELF, START)
    StatusEvidence(db_session).record_disability(
        person_id, DisabilityType.DISABLED, DisabilitySource.SSA, SELF, START
    )
    PersonFactService(db_session).record(
        person_id, "pregnancy", {"expected_due_date": "2026-09-01"}, SELF, START
    )
    db_session.commit()
    classes = {e.resource_type: e.data_classes for e in _events(db_session) if e.seq > seq_before}
    # IRS-sourced income is FTI and lives in its own table; reported income is plain PII.
    assert classes["fti_income"] == ["pii", "fti"]
    assert classes["income"] == ["pii"]
    assert classes["disability"] == ["phi"]
    pregnancy = REGISTRY.get("pregnancy")
    assert classes["person_fact"] == sorted(
        {"pii", *pregnancy.field_classes.values()},
        key=["public", "pii", "phi", "ssa", "fti", "42cfr2"].index,
    )


def test_encrypted_field_reveals_name_their_subjects(db_session: Session) -> None:
    a = _person(db_session)
    b = _person(db_session)
    fin = FinancialEvidence(db_session)
    status = StatusEvidence(db_session)
    acct = fin.create_resource(
        ResourceType.SAVINGS,
        Decimal("10"),
        {a: Decimal("0.5"), b: Decimal("0.5")},
        SELF,
        START,
        account_number="0000-0000-1234",
    )
    imm = status.record_immigration_status(
        a,
        ImmigrationStatus.PAROLEE,
        SELF,
        START,
        document_type=ImmigrationDocumentType.I_94,
        document_number="000-000-001",
    )
    cov = status.record_other_coverage(
        a, CoverageType.MARKETPLACE, "Synthetic Plan", SELF, START, policy_number="SYN-0001"
    )
    db_session.commit()
    seq_before = _events(db_session)[-1].seq
    valuation = fin.valuation(acct.id, START)
    assert valuation is not None
    fin.reveal_account_number(valuation)
    status.reveal_document_number(imm)
    status.reveal_policy_number(cov)
    reveals = [e for e in _events(db_session) if e.seq > seq_before]
    assert [(e.action, e.resource_type, e.fields) for e in reveals] == [
        (AuditAction.REVEAL, "resource_valuation", ["account_number"]),
        (AuditAction.REVEAL, "immigration_status", ["document_number"]),
        (AuditAction.REVEAL, "other_coverage", ["policy_number"]),
    ]
    assert set(reveals[0].subject_person_ids) == {a, b}
    assert reveals[2].data_classes == ["phi"]


def test_disclosures_group_by_table_and_history_is_per_person(db_session: Session) -> None:
    a = _person(db_session)
    b = _person(db_session)
    graph = HouseholdGraph(db_session)
    home = graph.address(
        AddressIn(line1="1 Synthetic Way", city="Providence", state="RI", zip5="02903")
    )
    db_session.commit()
    svc = PersonService(db_session)
    names = [*svc.names.as_of(START, person_id=a), *svc.names.as_of(START, person_id=b)]
    log = default_audit_log()
    with acting_as(WORKER):
        seqs = log.record_disclosure(db_session, [*names, home], fields=["given", "family"])
    assert len(seqs) == 2
    by_seq = {e.seq: e for e in _events(db_session)}
    name_event, address_event = by_seq[seqs[0]], by_seq[seqs[1]]
    assert name_event.action is AuditAction.READ and name_event.resource_type == "person_name"
    assert set(name_event.subject_person_ids) == {a, b}
    assert (address_event.resource_type, address_event.subject_person_ids) == ("address", [])
    history = log.access_history(a)
    assert history[0].seq == seqs[0]
    assert [e.seq for e in history] == sorted((e.seq for e in history), reverse=True)
    assert all(a in e.subject_person_ids for e in history)
    assert all(b not in e.subject_person_ids or a in e.subject_person_ids for e in history)


def _history_plan(session: Session, person_id: uuid.UUID) -> str:
    """How `subject_person_ids @> ARRAY[person]` is planned, with seq scans discouraged."""
    session.execute(text("SET LOCAL enable_seqscan = off"))
    rows = session.execute(
        text("EXPLAIN SELECT seq FROM audit_event WHERE subject_person_ids @> ARRAY[:p]::uuid[]"),
        {"p": person_id},
    )
    return "\n".join(r[0] for r in rows)


def test_access_history_can_use_its_index_through_the_function(
    db_session: Session, owner_session: Session
) -> None:
    """Under row-level security the API's role can't use the GIN index on an array (the operator
    isn't leakproof), so it would read the whole log. rie_access_history runs as its owner, which
    can use the index; access_history reads through it (#178)."""
    a = _person(db_session)
    (name,) = PersonService(db_session).names.as_of(START, person_id=a)
    with acting_as(WORKER):
        (seq,) = default_audit_log().record_disclosure(db_session, [name], fields=["given"])

    # As the API role the index is out of reach, so the plan falls back to a sequential scan; the
    # owner, which the function runs as, uses the index instead.
    api_plan = _history_plan(db_session, a)
    owner_plan = _history_plan(owner_session, a)
    assert "Seq Scan" in api_plan
    assert "Seq Scan" not in owner_plan and "Index" in owner_plan

    # Read through the function: what the direct query gave, newest first. Creating the person
    # recorded events about them as well, before the disclosure.
    direct = db_session.scalars(
        select(AuditEvent.seq).where(AuditEvent.subject_person_ids.contains([a]))
    ).all()
    history = [e.seq for e in default_audit_log().access_history(a)]
    assert history == sorted(direct, reverse=True)
    assert history[0] == seq and len(history) > 1


def test_request_id_and_client_ip_come_from_the_request(db_session: Session) -> None:
    app = create_app()

    def audited() -> dict[str, int]:
        with acting_as(WORKER):
            return {"seq": default_audit_log().record(AuditAction.READ, "zz_test", [])}

    app.add_api_route("/zz-audited", audited)
    response = TestClient(app).get("/zz-audited")
    event = db_session.get(
        AuditEvent, (response.json()["seq"], _events(db_session)[-1].occurred_at)
    )
    assert event is not None
    assert event.request_id == response.headers["x-request-id"]
    assert event.client_ip is None  # the test client's host is not an IP address
    response = TestClient(app, client=("203.0.113.7", 50000)).get("/zz-audited")
    last = _events(db_session)[-1]
    assert (last.seq, str(last.client_ip)) == (response.json()["seq"], "203.0.113.7")


# -- integrity -----------------------------------------------------------------------------


def test_hash_chain_detects_edits_and_removals(db_session: Session, owner_session: Session) -> None:
    log = AuditLog()
    for _ in range(4):
        log.record(AuditAction.READ, "zz_test", [uuid.uuid4()])
    assert log.verify() == []
    seqs = [e.seq for e in _events(db_session)]
    db_session.commit()
    first, second, third = seqs[0], seqs[1], seqs[2]
    # Simulate someone with superuser access bypassing the guards (the API role cannot).
    owner_session.execute(text("SET LOCAL session_replication_role = replica"))
    owner_session.execute(
        text("UPDATE audit_event SET actor_id = 'someone-else' WHERE seq = :s"), {"s": second}
    )
    owner_session.execute(text("DELETE FROM audit_event WHERE seq = :s"), {"s": third})
    owner_session.commit()
    problems = {(p.seq, p.problem) for p in log.verify()}
    assert problems == {(second, "content changed"), (seqs[3], "broken link")}
    # Retention drops the oldest rows: the new first row's link is not checked.
    owner_session.execute(text("SET LOCAL session_replication_role = replica"))
    owner_session.execute(
        text("DELETE FROM audit_event WHERE seq IN (:a, :b)"), {"a": first, "b": second}
    )
    owner_session.commit()
    assert log.verify() == []


def test_chain_links_each_row_to_the_one_before(db_session: Session) -> None:
    log = AuditLog()
    log.record(AuditAction.READ, "zz_test", [])
    log.record(AuditAction.READ, "zz_test", [])
    one, two = _events(db_session)[-2:]
    assert two.seq > one.seq and two.prev_hash == one.hash and len(two.hash) == 32


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_event SET actor_id = 'x'",
        "DELETE FROM audit_event",
        "TRUNCATE audit_event",
        "TRUNCATE {partition}",
    ],
)
def test_audit_rows_are_immutable(owner_session: Session, sql: str) -> None:
    """The triggers stop even the owner (the API role lacks the privileges altogether; see
    test_privileges.py)."""
    AuditLog().record(AuditAction.READ, "zz_test", [])
    partition = owner_session.execute(
        text("SELECT rie_audit_ensure_partition(current_date)")
    ).scalar_one()
    owner_session.commit()
    with pytest.raises(DBAPIError, match="immutable"):
        owner_session.execute(text(sql.format(partition=partition)))
    owner_session.rollback()


def test_break_the_glass_needs_a_reason_in_the_database(db_session: Session) -> None:
    AuditLog().record(AuditAction.READ, "zz_test", [])
    row = _events(db_session)[-1]
    with pytest.raises(IntegrityError, match="break_the_glass_reason"):
        db_session.execute(
            text(
                "INSERT INTO audit_event (occurred_at, event_id, actor_id, actor_type, action, "
                "purpose, resource_type, resource_ids, subject_person_ids, data_classes, "
                "fields, outcome) VALUES (:t, gen_random_uuid(), 'w', 'user', 'read', "
                "'break_the_glass', 'x', '{}', '{}', '{}', '{}', 'success')"
            ),
            {"t": row.occurred_at},
        )
    db_session.rollback()


def test_partitions_are_created_once_per_month(db_session: Session, owner_session: Session) -> None:
    # The API role creates partitions only through the SECURITY DEFINER function.
    name = db_session.execute(
        text("SELECT rie_audit_ensure_partition(DATE '2030-01-15')")
    ).scalar_one()
    again = db_session.execute(
        text("SELECT rie_audit_ensure_partition(DATE '2030-01-31')")
    ).scalar_one()
    bounds = db_session.execute(
        text("SELECT pg_get_expr(relpartbound, oid) FROM pg_class WHERE relname = :n"),
        {"n": name},
    ).scalar_one()
    db_session.commit()
    owner_session.execute(text(f"DROP TABLE {name}"))  # retention (an owner job) drops partitions
    owner_session.commit()
    assert name == again == "audit_event_y2030m01"
    assert "2030-01-01 00:00:00+00" in bounds and "2030-02-01 00:00:00+00" in bounds


def test_everyone_a_row_names_is_a_subject_once() -> None:
    a, b, c = (uuid.uuid4() for _ in range(3))
    assert subjects_of(Determination(person_id=b, other_person_ids=[a, b, c])) == [b, a, c]
    assert subjects_of(Determination(person_id=b, other_person_ids=[])) == [b]
    assert subjects_of(Relationship(from_person_id=a, to_person_id=b)) == [a, b]
    assert subjects_of(Relationship(from_person_id=a, to_person_id=None)) == [a]


def test_the_reporter_is_not_a_subject(db_session: Session) -> None:
    """A parent reporting their child's name is recorded as the reporter, not the subject."""
    child = _person(db_session)
    parent = _person(db_session)
    svc = PersonService(db_session)
    (name,) = svc.names.as_of(START, person_id=child)
    reported = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_by_person_id=parent)
    fixed = svc.names.correct(name.fact_id, reported, given_name="Synthetica")
    db_session.commit()
    event = _events(db_session)[-1]
    assert (event.action, event.resource_ids) == (AuditAction.UPDATE, [fixed.id])
    assert fixed.reported_by_person_id == parent
    assert event.subject_person_ids == [child]


# -- its own connections -------------------------------------------------------------------


@pytest.fixture
def one_request_connection(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The API with a single connection for requests. The wait for it is long enough for a slow
    machine to answer several requests one after another."""
    cached = (get_settings, get_engine, get_audit_engine, _session_factory, default_audit_log)

    def fresh() -> None:
        for f in cached:
            f.cache_clear()

    monkeypatch.setenv("DB_POOL_SIZE", "1")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "0")
    monkeypatch.setenv("DB_POOL_TIMEOUT_SECONDS", "20")
    fresh()
    yield
    get_engine().dispose()
    get_audit_engine().dispose()
    monkeypatch.undo()
    fresh()


def test_a_request_never_waits_for_a_second_connection_of_its_own_pool(
    db_session: Session,
    one_request_connection: None,
    api: TestClient,
    mint: Callable[..., str],
) -> None:
    """A disclosure is recorded while the request still holds its connection. When both came from
    one pool, enough requests at once took every connection and all of them failed. With one
    connection for requests, a single request shows it."""
    person = _person(db_session)
    headers = {"Authorization": f"Bearer {mint()}"}

    def read(_: int) -> int:
        return api.get(f"/v1/people/{person}", headers=headers).status_code

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(read, range(4))) == [200] * 4
    disclosed = [
        e
        for e in _events(db_session)
        if (e.action, e.resource_type, e.actor_id) == (AuditAction.READ, "person_name", "user-0001")
    ]
    assert len(disclosed) == 4 and all(e.subject_person_ids == [person] for e in disclosed)


# -- shared transactions -------------------------------------------------------------------

APPLICANT = AuditContext(
    "applicant-0001",
    ActorType.USER,
    Purpose.CLIENT_REQUEST,
    scope=frozenset({RecordScope.OWN}),
)


def _wait_until(true: Callable[[], bool]) -> None:
    end = time.monotonic() + 10
    while not true():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.01)


@contextmanager
def _chain_held(owner_session: Session, log: AuditLog) -> Iterator[Callable[[int], None]]:
    """Someone else is writing to the chain, so callers of ``log`` pile up until the block ends."""
    owner_session.execute(text("SELECT pg_advisory_xact_lock(hashtext('rie_audit_chain'))"))

    def piled_up(callers: int) -> None:
        """The first caller is writing (it waits for the chain) and these wait for it."""
        _wait_until(lambda: log._batches._writing and len(log._batches._waiting) == callers)

    yield piled_up
    owner_session.rollback()


def _as(ctx: AuditContext, log: AuditLog, kind: str, ids: list[uuid.UUID]) -> int:
    with acting_as(ctx):
        return log.record(AuditAction.READ, kind, ids)


def test_events_that_wait_together_share_a_transaction(
    db_session: Session, owner_session: Session
) -> None:
    """Only one transaction at a time can extend the chain. Those who wait for it go together, each
    under its own actor, even when an applicant, who sees only their own records, is one of them."""
    log = AuditLog()
    log.record(AuditAction.READ, "zz_before", [])
    actors = [APPLICANT, WORKER] * 4
    ids = [uuid.uuid4() for _ in actors]
    with ThreadPoolExecutor(9) as pool:
        with _chain_held(owner_session, log) as piled_up:
            first = pool.submit(_as, WORKER, log, "zz_first", [])
            piled_up(0)
            rest = []
            for a, i in zip(actors, ids, strict=True):  # the first, an applicant, writes for all
                rest.append(pool.submit(_as, a, log, "zz_rest", [i]))
                piled_up(len(rest))
            assert not any(f.done() for f in [first, *rest])  # nobody is answered before it
        seqs = [f.result(10) for f in rest]
        assert first.result(10) < min(seqs)
    by_seq = {e.seq: e for e in _events(db_session)}
    assert [(by_seq[s].actor_id, by_seq[s].resource_ids) for s in seqs] == [
        (a.actor_id, [i]) for a, i in zip(actors, ids, strict=True)
    ]
    transactions = db_session.scalar(
        text("SELECT count(DISTINCT xmin::text) FROM audit_event WHERE resource_type = 'zz_rest'")
    )
    assert transactions == 1
    assert log.verify() == []


@pytest.mark.parametrize(
    ("kind", "ids", "error"),
    [("x" * 65, [], DataError), ("zz_bad", ["not an id"], StatementError)],
    ids=["the database refuses it", "it can't be sent"],
)
def test_a_refused_event_fails_only_its_own_caller(
    db_session: Session,
    owner_session: Session,
    kind: str,
    ids: list[uuid.UUID],
    error: type[Exception],
) -> None:
    log = AuditLog()
    with ThreadPoolExecutor(5) as pool:
        with _chain_held(owner_session, log) as piled_up:
            good: list[Future[int]] = [pool.submit(_as, WORKER, log, "zz_good", [])]
            piled_up(0)
            good.append(pool.submit(_as, WORKER, log, "zz_good", []))
            piled_up(1)
            bad = pool.submit(_as, WORKER, log, kind, ids)
            piled_up(2)
            good.append(pool.submit(_as, WORKER, log, "zz_good", []))
            piled_up(3)
        with pytest.raises(error):
            bad.result(10)
        seqs = [f.result(10) for f in good]
    assert sorted(e.seq for e in _events(db_session)) == sorted(seqs)
    assert log.verify() == []


def test_when_the_connection_is_lost_every_caller_in_the_batch_fails(
    db_session: Session, owner_session: Session
) -> None:
    """What was written isn't known then, so nobody is told their access was recorded, and it is not
    tried again. The next batch works."""
    log = AuditLog()
    with ThreadPoolExecutor(4) as pool, _chain_held(owner_session, log):
        lost = pool.submit(_as, WORKER, log, "zz_lost", [])
        writer = text(
            "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND NOT granted AND "
            "database = (SELECT oid FROM pg_database WHERE datname = current_database())"
        )
        _wait_until(lambda: owner_session.scalar(writer) is not None)
        owner_session.execute(
            text("SELECT pg_terminate_backend(:p)"), {"p": owner_session.scalar(writer)}
        )
        with pytest.raises(DBAPIError):
            lost.result(10)
    assert _events(db_session) == []
    log.record(AuditAction.READ, "zz_next", [])
    assert [e.resource_type for e in _events(db_session)] == ["zz_next"]


def test_a_failed_batch_fails_everyone_in_it_once() -> None:
    written: list[int] = []

    def write(events: list[Event]) -> list[int]:
        written.append(len(events))
        if len(written) == 1:
            _wait_until(lambda: len(batches._waiting) == 3)
            return [0]
        raise ConnectionError("gone")

    batches = _Batches(write)
    with ThreadPoolExecutor(4) as pool:
        first = pool.submit(batches.add, [{}])
        _wait_until(lambda: batches._writing)
        rest = [pool.submit(batches.add, [{}]) for _ in range(3)]
        assert first.result(10) == [0]
        for f in rest:
            with pytest.raises(ConnectionError):
                f.result(10)
    assert written == [1, 3]
    assert not batches._writing and batches._waiting == []


def test_one_disclosure_is_recorded_whole_or_not_at_all(db_session: Session) -> None:
    """The events of one call, one for each table, share a transaction and keep their order."""
    person = _person(db_session)
    svc = PersonService(db_session)
    rows = [*svc.names.as_of(START, person_id=person)]
    demographics = svc.demographics.as_of(START, person_id=person)
    before = len(_events(db_session))
    log = AuditLog()
    seqs = log.record_disclosure(db_session, [*rows, *demographics], fields=["family"])
    assert log.record_disclosure(db_session, []) == []
    new = _events(db_session)[before:]
    assert [(e.seq, e.resource_type) for e in new] == list(
        zip(seqs, ["person_name", "person_demographic"], strict=True)
    )
    shared = text("SELECT count(DISTINCT xmin::text) FROM audit_event WHERE seq = ANY(:s)")
    assert db_session.scalar(shared, {"s": seqs}) == 1
