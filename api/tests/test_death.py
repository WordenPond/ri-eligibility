"""A person's death: recorded by a worker, and retracted when reported in error (#52)."""

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.models.facts import PersonFact
from app.models.person import SexAtBirth
from app.services.deaths import CODE
from app.services.evidence import Provenance
from app.services.person import DemographicsIn, NameIn, PersonService
from tests.auth_helpers import bearer
from tests.db_helpers import RegisterFacts
from tests.test_msp_applications import Mint, worker  # noqa: F401 (a fixture)

pytestmark = pytest.mark.db

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
BORN = date(1940, 6, 1)
DIED = date(2026, 3, 14)


@pytest.fixture(autouse=True)
def _facts(register_facts: RegisterFacts) -> None:
    register_facts(REGISTRY)


def _person(session: Session) -> uuid.UUID:
    person = PersonService(session).create_person(
        SELF,
        date(2020, 1, 1),
        NameIn(given_name="Ana", family_name="Synthetica"),
        DemographicsIn(date_of_birth=BORN, sex_at_birth=SexAtBirth.FEMALE),
    )
    session.commit()
    return person.id


def _url(person: uuid.UUID, rest: str = "") -> str:
    return f"/v1/people/{person}/death{rest}"


def _said(**changes: Any) -> dict[str, Any]:
    return {
        "died_on": DIED.isoformat(),
        "reported_by": "vital_records",
        "source": "document",
        **changes,
    }


def _deaths(session: Session) -> list[PersonFact]:
    session.expire_all()
    return list(session.scalars(select(PersonFact).where(PersonFact.fact_type_code == CODE)))


def test_recorded_once_and_retracted_when_reported_in_error(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    db_session: Session,
) -> None:
    person = _person(db_session)
    recorded = api.post(_url(person), json=_said(), headers=worker)
    assert recorded.status_code == 201, recorded.text
    (row,) = _deaths(db_session)
    assert recorded.json() == {"lineage_id": str(row.lineage_id), "decided": []}
    assert (row.valid_period.lower, row.valid_period.upper) == (DIED, None)
    assert row.attributes == {"reported_by": "vital_records"}
    assert row.source is EvidenceSource.DOCUMENT

    again = api.post(_url(person), json=_said(died_on="2026-03-15"), headers=worker)
    assert (again.status_code, again.json()["detail"]) == (409, "already_recorded")

    gone = api.post(_url(person, "/retraction"), json={"source": "ssa_sves"}, headers=worker)
    assert (gone.status_code, gone.json()) == (200, {"decided": []})
    # Never written over: the death stays in history, believed from when it was recorded until
    # the retraction, which keeps what showed it was wrong.
    rows = _deaths(db_session)
    assert not any(r.recorded_period.upper is None and not r.recorded_period.isempty for r in rows)
    assert any(r.source is EvidenceSource.SSA_SVES for r in rows)
    # Now a death can be recorded again.
    assert api.post(_url(person), json=_said(), headers=worker).status_code == 201


def test_what_cant_be_so_is_refused(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    db_session: Session,
) -> None:
    person = _person(db_session)
    future = api.post(
        _url(person),
        json=_said(died_on=(date.today() + timedelta(days=2)).isoformat()),
        headers=worker,
    )
    assert (future.status_code, future.json()["detail"]) == (422, "future_date")
    early = (BORN - timedelta(days=1)).isoformat()
    before = api.post(_url(person), json=_said(died_on=early), headers=worker)
    assert (before.status_code, before.json()["detail"]) == (422, "before_birth")
    assert _deaths(db_session) == []


def test_an_unknown_person_or_no_death_on_record(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    db_session: Session,
) -> None:
    nobody = uuid.uuid4()
    assert api.post(_url(nobody), json=_said(), headers=worker).status_code == 404
    retraction = {"source": "caseworker"}
    assert api.post(_url(nobody, "/retraction"), json=retraction, headers=worker).status_code == 404
    alive = _person(db_session)
    assert api.post(_url(alive, "/retraction"), json=retraction, headers=worker).status_code == 404


def test_a_death_on_a_merged_record_is_the_persons(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    db_session: Session,
) -> None:
    kept, merged = _person(db_session), _person(db_session)
    assert api.post(_url(merged), json=_said(), headers=worker).status_code == 201
    PersonService(db_session).merge(merged, kept, "same person")
    db_session.commit()
    again = api.post(_url(kept), json=_said(), headers=worker)
    assert (again.status_code, again.json()["detail"]) == (409, "already_recorded")
    retraction = {"source": "caseworker"}
    assert api.post(_url(kept, "/retraction"), json=retraction, headers=worker).status_code == 200


def test_who_may_record(api: TestClient, mint: Mint, db_session: Session) -> None:
    person = _person(db_session)
    for role in ("auditor", "assister", "applicant"):
        headers = bearer(mint(sub=f"{role}-0001", roles=[role]))
        assert api.post(_url(person), json=_said(), headers=headers).status_code == 403
        retraction = {"source": "caseworker"}
        assert (
            api.post(_url(person, "/retraction"), json=retraction, headers=headers).status_code
            == 403
        )
    assert api.post(_url(person), json=_said()).status_code == 401
