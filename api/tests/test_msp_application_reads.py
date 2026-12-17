"""Reading Medicare Savings Program applications back for the worker's screens (#48): the list,
one application and its decisions, through the API as its own role. Filing and deciding are
tested in test_msp_applications.py, whose helpers this uses.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from tests.auth_helpers import bearer
from tests.test_msp_applications import (
    URL,
    Mint,
    _couple,
    _person,
    body,
    couple,
    decide,
    file,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db

__all__ = ["registered", "reviewed", "worker"]  # fixtures, used by name


def _get(api: TestClient, who: dict[str, str], path: str = "", **query: object) -> object:
    response = api.get(f"{URL}{path}", params=query, headers=who)
    assert response.status_code == 200, response.text
    return response.json()


def test_lists_applications_newest_first_with_the_applicant_s_name(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    older = file(api, worker, body(application_date="2026-10-02"))
    newer = file(api, worker, couple())
    found = _get(api, worker)
    assert isinstance(found, dict)
    assert found["total"] == 2
    assert found["page"] == 1
    assert [a["application_id"] for a in found["applications"]] == [
        newer["application_id"],
        older["application_id"],
    ]
    ann = _couple()[0]
    first = found["applications"][0]
    assert first["application_date"] == "2026-11-04"
    assert first["status"] == "submitted"
    assert (first["applicant_given_name"], first["applicant_family_name"]) == (
        ann["given_name"],
        ann["family_name"],
    )
    assert first["decided"] is False
    assert set(first) == {
        "application_id",
        "application_date",
        "submitted_at",
        "status",
        "applicant_given_name",
        "applicant_family_name",
        "decided",
    }


def test_pages_and_filters_by_the_date_filed(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    for day in ("2026-09-01", "2026-10-01", "2026-11-01"):
        file(api, worker, body(application_date=day))
    second = _get(api, worker, page=2, page_size=2)
    assert isinstance(second, dict)
    assert [a["application_date"] for a in second["applications"]] == ["2026-09-01"]
    assert second["total"] == 3
    between = _get(api, worker, filed_from="2026-09-15", filed_to="2026-10-15")
    assert isinstance(between, dict)
    assert [a["application_date"] for a in between["applications"]] == ["2026-10-01"]
    assert between["total"] == 1


def test_a_start_date_after_the_end_date_is_refused(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    refused = api.get(
        URL, params={"filed_from": "2026-11-02", "filed_to": "2026-11-01"}, headers=worker
    )
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["type"] == "date_range"


def test_decided_only_once_everyone_applying_passed_or_failed(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    # Without Part A, and unable to buy it, Ann fails: decided. Self-attested facts that pass
    # would wait on proof instead (pending_verification), which is not decided either.
    no_medicare = _person("ann", 0, part_a="none", may_buy_part_a_after_work=False)
    alone = file(api, worker, body(people=[no_medicare]))["application_id"]
    # Nobody says whether Bo has Part A, so his decision waits on it while Ann's is made.
    both = file(api, worker, couple() | {"people": [no_medicare, _person("bo", 1, part_a=None)]})[
        "application_id"
    ]
    untouched = file(api, worker, body())["application_id"]
    assert [d["outcome"] for d in decide(api, worker, alone, month="2026-12-01")] == ["fail"]
    outcomes = [d["outcome"] for d in decide(api, worker, both, month="2026-12-01")]
    assert outcomes == ["fail", "unknown"]

    def ids(**query: object) -> set[str]:
        found = _get(api, worker, **query)
        assert isinstance(found, dict)
        return {a["application_id"] for a in found["applications"]}

    assert ids(decided="true") == {alone}
    assert ids(decided="false") == {both, untouched}
    found = _get(api, worker)
    assert isinstance(found, dict)
    assert {a["application_id"]: a["decided"] for a in found["applications"]} == {
        alone: True,
        both: False,
        untouched: False,
    }


def test_one_application_shows_its_people_and_who_applies(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, couple(spouse_applying=False))
    found = _get(api, worker, f"/{created['application_id']}")
    assert isinstance(found, dict)
    ids = {p["ref"]: p["person_id"] for p in created["people"]}
    ann, bo = _couple()[:2]
    assert found["application_id"] == created["application_id"]
    assert found["application_date"] == "2026-11-04"
    assert found["status"] == "submitted"
    assert found["applicant"] == ids["ann"]
    assert found["people"] == [
        {
            "person_id": ids["ann"],
            "ref": "ann",
            "given_name": ann["given_name"],
            "family_name": ann["family_name"],
            "applying": True,
        },
        {
            "person_id": ids["bo"],
            "ref": "bo",
            "given_name": bo["given_name"],
            "family_name": bo["family_name"],
            "applying": False,
        },
    ]


def test_lists_each_decision_with_whom_and_which_month_newest_first(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, couple())
    application = created["application_id"]
    assert _get(api, worker, f"/{application}/determinations") == []
    first = decide(api, worker, application)
    later = decide(api, worker, application, month="2026-12-01")
    found = _get(api, worker, f"/{application}/determinations")
    assert isinstance(found, list)
    # Both people are decided in one request, at one time: the later request comes first.
    assert {d["determination_id"] for d in found[:2]} == {d["determination_id"] for d in later}
    assert {d["determination_id"] for d in found[2:]} == {d["determination_id"] for d in first}
    by_id = {d["determination_id"]: d for d in found}
    # One determination for each person applying, the applicant first.
    people = [p["person_id"] for p in created["people"]]
    for made, month in ((first, "2026-11-01"), (later, "2026-12-01")):
        for d, person in zip(made, people, strict=True):
            shown = by_id[d["determination_id"]]
            assert shown["person_id"] == person
            assert shown["month"] == month
            assert shown["outcome"] == d["outcome"]
            assert shown["demo"] is False


@pytest.mark.parametrize("path", ["", "/determinations"])
def test_an_unknown_application_is_not_found(
    api: TestClient, worker: dict[str, str], reviewed: None, path: str
) -> None:
    assert api.get(f"{URL}/{uuid.uuid4()}{path}", headers=worker).status_code == 404


def test_who_may_read(api: TestClient, mint: Mint, worker: dict[str, str], reviewed: None) -> None:
    application = file(api, worker, body())["application_id"]
    nobody = bearer(mint(sub="applicant-0001", roles=("applicant",)))
    for path in ("", f"/{application}", f"/{application}/determinations"):
        assert api.get(f"{URL}{path}", headers=nobody).status_code == 403
        assert api.get(f"{URL}{path}").status_code == 401


def _reads(session: Session, actor: str) -> list[AuditEvent]:
    return list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.actor_id == actor, AuditEvent.action == "read")
            .order_by(AuditEvent.seq)
        )
    )


def test_every_read_is_audited_without_a_value(
    api: TestClient, mint: Mint, reviewed: None, db_session: Session
) -> None:
    reader = bearer(mint(sub="worker-0002"))
    created = file(api, reader, couple())
    application = created["application_id"]
    decided = decide(api, reader, application)
    already = len(_reads(db_session, "worker-0002"))

    _get(api, reader)
    listed = {e.resource_type: e for e in _reads(db_session, "worker-0002")[already:]}
    assert listed["application"].fields == [
        "application_date",
        "applicant_person_id",
        "status",
        "created_at",
    ]
    assert [str(i) for i in listed["application"].resource_ids] == [application]
    assert listed["person_name"].fields == ["given_name", "family_name"]
    already += len(listed)

    _get(api, reader, f"/{application}")
    shown = {e.resource_type: e for e in _reads(db_session, "worker-0002")[already:]}
    assert set(shown) == {"application", "application_person", "person_fact", "person_name"}
    assert shown["person_fact"].fields == ["applying"]
    everyone = {p["person_id"] for p in created["people"]}
    assert {str(p) for p in shown["application_person"].subject_person_ids} == everyone
    already += len(shown)

    _get(api, reader, f"/{application}/determinations")
    (event,) = _reads(db_session, "worker-0002")[already:]
    assert event.resource_type == "determination"
    assert sorted(str(i) for i in event.resource_ids) == sorted(
        d["determination_id"] for d in decided
    )
    assert event.fields == ["person_id", "dates", "outcome", "created_at"]
