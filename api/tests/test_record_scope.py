"""Whose records each user may see (#20): docs/architecture/record-scope.md.

Row-level security, not only the routes, keeps an assister to the people on the applications they
filed: the database itself is asked here, as the API's role, as well as the API.
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import (
    ActorType,
    AuditContext,
    Purpose,
    RecordScope,
    acting_as,
)
from app.core.auth import ROLE_SCOPES, Principal, Role
from app.db.context import context_settings
from app.db.privileges import TABLE_PRIVILEGES
from app.db.temporal import EvidenceSource
from app.models.audit import AuditEvent
from app.models.household import Address, LivingArrangement, ResidenceType
from app.models.person import IdentifierType, Person, PersonName, SexAtBirth
from app.services.audit import default_audit_log
from app.services.evidence import Provenance
from app.services.household import AddressIn, HouseholdGraph
from app.services.person import DemographicsIn, NameIn, PersonService
from tests.auth_helpers import bearer
from tests.test_msp_applications import URL, body

pytestmark = pytest.mark.db

ON = date(2026, 3, 1)
SAID = Provenance(source=EvidenceSource.SELF_ATTESTED)
Mint = Callable[..., str]

# Tables whose rows are about nobody: the rules' own figures and fact types.
ABOUT_NOBODY = {
    "report_run",  # totals only; the permission report:run is the gate (ADR 0012)
    # A report asked for and its totals, counted by the reports worker (#399): about nobody.
    "report_request",
    "report_count",
    "fact_type",
    "parameter_load",
    "parameter_value",
    # Organizations and who works for them: no case data, scoped by permission (#20).
    "app_user",
    "organization",
    "organization_membership",
    # The managed care plans and the number of each 834 file sent to one (#51).
    "managed_care_plan",
    "x12_interchange",
}


def assister(name: str) -> AuditContext:
    return AuditContext(
        name, ActorType.USER, Purpose.CASE_MANAGEMENT, scope=frozenset({RecordScope.FILED})
    )


WORKER = AuditContext("worker-x", ActorType.USER, Purpose.CASE_MANAGEMENT)
NOBODY = AuditContext("policy-x", ActorType.USER, Purpose.SYSTEM_MAINTENANCE, scope=frozenset())


@pytest.fixture
def people(db_session: Session) -> PersonService:
    return PersonService(db_session, allow_synthetic=True)


def _create(people: PersonService, given: str) -> uuid.UUID:
    person = people.create_person(
        SAID,
        ON,
        NameIn(given, "Synthetica"),
        DemographicsIn(date(1980, 1, 2), SexAtBirth.FEMALE),
    )
    people.session.commit()
    return person.id


def _names(session: Session) -> set[str]:
    session.expire_all()
    return {n.given_name for n in session.scalars(select(PersonName))}


# -- what each role may see -------------------------------------------------------------


def test_each_role_has_its_scope() -> None:
    assert {
        Role.APPLICANT: {RecordScope.OWN, RecordScope.FILED},
        Role.AUTHORIZED_REPRESENTATIVE: {RecordScope.OWN},
        Role.ASSISTER: {RecordScope.FILED},
        Role.ELIGIBILITY_WORKER: {RecordScope.ALL},
        Role.SUPERVISOR: {RecordScope.ALL},
        Role.POLICY_ADMIN: frozenset(),
        Role.AUDITOR: {RecordScope.ALL},
        Role.HEARING_OFFICER: {RecordScope.ALL},
        Role.ACCOUNT_ADMIN: frozenset(),
    } == ROLE_SCOPES
    both = Principal("u", None, frozenset({Role.ASSISTER, Role.ELIGIBILITY_WORKER}))
    assert both.scope == {RecordScope.ALL, RecordScope.FILED}
    assert Principal("u", None, frozenset({Role.POLICY_ADMIN})).scope == frozenset()


def test_the_scope_reaches_postgres_as_a_setting(db_session: Session) -> None:
    with acting_as(assister("assister-a")):
        assert context_settings()["scope"] == "filed"
        assert db_session.scalar(text("SELECT current_setting('rie.scope', true)")) == "filed"
    with acting_as(NOBODY):
        assert db_session.scalar(text("SELECT current_setting('rie.scope', true)")) == ""
    with acting_as(WORKER):
        assert db_session.scalar(text("SELECT current_setting('rie.scope', true)")) == "all"


OWN_WRITES = {
    "audit_event": "rie_has_context()",
    "staff_member": "(rie_has_context() AND ((actor_id)::text = rie_actor()))",
}
# Seen by the sign-in that saved it and nobody else, staff included (apply-online.md).
ONLY_ITS_OWN = {
    "own_application_draft": "(rie_has_context() AND ((created_by)::text = rie_actor()))"
}


def test_every_table_about_people_is_scoped(db_session: Session) -> None:
    for table in TABLE_PRIVILEGES:
        schema, _, name = table.rpartition(".")
        using, check = db_session.execute(
            text(
                "SELECT qual, with_check FROM pg_policies WHERE schemaname = :s AND tablename = :n"
            ),
            {"s": schema or "public", "n": name},
        ).one()
        if table in ABOUT_NOBODY:
            assert using == check == "rie_has_context()", table
            continue
        if table in ONLY_ITS_OWN:
            assert using == check == ONLY_ITS_OWN[table], table
            continue
        if table == "account_link":
            # Anyone but staff adds only a link of their own, as themself, to someone they
            # recorded (an application they filed online).
            assert "rie_actor()" in using and "p.created_by" in check, check
            continue
        assert "rie_scope('all'" in using or "rie_sees_" in using, table
        # Writing is scoped as reading is, except one's own audit events, and one's own row of
        # who the staff are (ADR 0011).
        assert check == OWN_WRITES.get(table, using), table


# -- assisters: the people they filed for ----------------------------------------------


def test_an_assister_sees_whom_they_created_and_nobody_else(
    db_session: Session, people: PersonService
) -> None:
    with acting_as(assister("assister-a")):
        ana = _create(people, "Ana")
    with acting_as(assister("assister-b")):
        bea = _create(people, "Bea")
        assert _names(db_session) == {"Bea"}
        assert db_session.get(Person, ana) is None
    with acting_as(assister("assister-a")):
        assert _names(db_session) == {"Ana"}
        assert db_session.scalars(select(Person.created_by)).all() == ["assister-a"]
    with acting_as(WORKER):
        assert _names(db_session) == {"Ana", "Bea"}
    with acting_as(NOBODY):
        assert _names(db_session) == set()
        assert db_session.scalars(select(Person)).all() == []
    assert {ana, bea}


def test_an_assister_cannot_write_about_someone_they_cannot_see(
    db_session: Session, people: PersonService
) -> None:
    with acting_as(assister("assister-a")):
        ana = _create(people, "Ana")
    with acting_as(assister("assister-b")), pytest.raises(DBAPIError, match="row-level security"):
        people.add_name(ana, SAID, ON, NameIn("Other", "Synthetica"))
    db_session.rollback()
    with acting_as(WORKER):
        assert _names(db_session) == {"Ana"}


def _home(graph: HouseholdGraph, who: uuid.UUID) -> uuid.UUID:
    place = graph.address(AddressIn("1 Synthetic Way", "Providence", "RI", "02903"))
    graph.set_residence(
        who, place.id, ResidenceType.HOME, LivingArrangement.PRIVATE_RESIDENCE, SAID, ON
    )
    graph.session.commit()
    return place.id


def _addresses(session: Session) -> list[uuid.UUID]:
    session.expire_all()
    return list(session.scalars(select(Address.id)))


def test_an_address_is_seen_through_the_people_at_it(
    db_session: Session, people: PersonService
) -> None:
    graph = HouseholdGraph(db_session)
    with acting_as(assister("assister-a")):
        place = _home(graph, _create(people, "Ana"))
    with acting_as(assister("assister-b")):
        assert _addresses(db_session) == []
        # The same address, said by someone who may not see Ana: the one on record, by its id.
        assert _home(graph, _create(people, "Bea")) == place
        assert _addresses(db_session) == [place]
    with acting_as(assister("assister-c")):
        assert _addresses(db_session) == []
    with acting_as(WORKER):
        assert _addresses(db_session) == [place]


def test_the_audit_chain_holds_whoever_writes(db_session: Session, people: PersonService) -> None:
    with acting_as(WORKER):
        _create(people, "Ana")
    with acting_as(assister("assister-a")):
        _create(people, "Bea")
        # Only their own events are theirs to read...
        actors = set(db_session.scalars(select(AuditEvent.actor_id)))
        assert actors == {"assister-a"}
    with acting_as(WORKER):
        _create(people, "Cy")
    # ...yet each event is chained to the last one written, whoever's.
    assert default_audit_log().verify() == []


def test_an_identifier_stays_its_owner_s_whoever_asks(
    db_session: Session, people: PersonService
) -> None:
    number = "900-11-0001"
    with acting_as(WORKER):
        ana = _create(people, "Ana")
        people.add_identifier(ana, IdentifierType.SSN, number, SAID, ON)
        db_session.commit()
    with acting_as(assister("assister-a")):
        assert people.find_people_by_identifier(IdentifierType.SSN, number, on=ON) == []
        assert people.identifier_taken(IdentifierType.SSN, number, on=ON) is True
        assert people.identifier_taken(IdentifierType.SSN, "900-11-0002", on=ON) is False


# -- through the API --------------------------------------------------------------------


@pytest.fixture
def filed(api: TestClient, mint: Mint, registered: None) -> Iterator[dict[str, Any]]:
    """An application filed by assister A, and the headers of everyone who asks about it."""
    who = {
        "a": bearer(mint(sub="assister-a", roles=["assister"])),
        "b": bearer(mint(sub="assister-b", roles=["assister"])),
        "worker": bearer(mint(sub="worker-0001")),
    }
    response = api.post(URL, json=body(), headers=who["a"])
    assert response.status_code == 201, response.text
    yield {"id": response.json()["application_id"], **who}


@pytest.fixture
def registered(owner_session: Session) -> None:
    """On record for every test: tests/conftest.py plants them."""


def test_an_assister_finds_only_the_applications_they_filed(
    api: TestClient, filed: dict[str, Any]
) -> None:
    application = filed["id"]
    for who, found in (("a", 200), ("b", 404), ("worker", 200)):
        response = api.get(f"{URL}/{application}", headers=filed[who])
        assert response.status_code == found, who
    listed = {
        who: [a["application_id"] for a in api.get(URL, headers=filed[who]).json()["applications"]]
        for who in ("a", "b", "worker")
    }
    assert listed == {"a": [application], "b": [], "worker": [application]}


def test_a_policy_admin_signed_in_sees_nobody(
    api: TestClient, mint: Mint, filed: dict[str, Any]
) -> None:
    # Even given a route it may call, nobody's records are in a policy administrator's scope.
    admin = bearer(mint(sub="policy-0001", roles=["policy_admin"]))
    assert api.get(f"{URL}/{filed['id']}", headers=admin).status_code == 403
