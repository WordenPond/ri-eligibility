"""A sign-in linked to the person it is, or acts for (#20): docs/architecture/account-links.md.

Through the API as its own role: a worker gives a code, the person types it, and row-level
security then shows them their own records, and nobody else's.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.audit import Outcome
from app.models.account_link import AccountLink
from app.models.audit import AuditEvent
from app.notices.snap import RHODE_ISLAND
from app.services.account_links import ALPHABET, LENGTH, new_code, normalized
from app.services.person import PersonService
from tests.auth_helpers import bearer
from tests.test_msp_applications import (  # noqa: F401 (fixtures)
    Mint,
    body,
    couple,
    file,
    registered,
    worker,
)
from tests.test_representatives import medicaid

pytestmark = pytest.mark.db

Headers = dict[str, str]


def _links(person: str) -> str:
    return f"/v1/people/{person}/account-links"


@pytest.fixture
def household(api: TestClient, worker: Headers, registered: None) -> dict[str, str]:  # noqa: F811
    """Ann applied with Bo; someone else applied on their own."""
    together = file(api, worker, couple())
    alone = file(api, worker, body())
    ids = {p["ref"]: p["person_id"] for p in together["people"]}
    return {"ann": ids["ann"], "bo": ids["bo"], "other": alone["people"][0]["person_id"]}


@pytest.fixture
def applicant(mint: Mint) -> Headers:
    return bearer(mint(sub="applicant-0001", roles=["applicant"]))


def _issue(api: TestClient, worker: Headers, person: str, **how: Any) -> dict[str, Any]:  # noqa: F811
    issued = api.post(_links(person), json={"kind": "self"} | how, headers=worker)
    assert issued.status_code == 201, issued.text
    return issued.json()  # type: ignore[no-any-return]


def _claim(api: TestClient, who: Headers, code: str) -> Any:
    return api.post("/v1/me/account-links", json={"code": code}, headers=who)


def _sees(api: TestClient, who: Headers, household: dict[str, str]) -> set[str]:
    return {
        name
        for name, person in household.items()
        if api.get(f"/v1/me/people/{person}", headers=who).status_code == 200
    }


def test_codes_are_easy_to_read_and_type() -> None:
    code = new_code()
    assert len(code) == LENGTH + 2 and code[4] == code[9] == "-"
    assert set(code.replace("-", "")) <= set(ALPHABET)
    assert not set("ILOU01") & set(ALPHABET)
    assert normalized(" abcd-efgh jkmn ") == "ABCDEFGHJKMN"


def test_an_applicant_sees_their_household_once_linked(
    api: TestClient,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
    db_session: Session,
) -> None:
    assert api.get("/v1/me/people", headers=applicant).json() == {"people": []}
    assert _sees(api, applicant, household) == set()

    issued = _issue(api, worker, household["ann"])
    code = issued["code"]
    assert (issued["kind"], issued["linked"], issued["representative"]) == ("self", False, None)
    assert issued["expires_at"] > (datetime.now(UTC) + timedelta(days=13)).isoformat()
    # Only a keyed digest is kept.
    row = db_session.get_one(AccountLink, uuid.UUID(issued["link_id"]))
    assert row.code_digest != code and normalized(code) not in row.code_digest

    assert _claim(api, applicant, "AAAA-BBBB-CCCC").json() == {"detail": "code_not_usable"}
    claimed = _claim(api, applicant, code.lower().replace("-", " "))
    assert claimed.status_code == 201, claimed.text
    assert claimed.json()["person_id"] == household["ann"]
    assert claimed.json()["kind"] == "self"
    assert claimed.json()["given_name"]

    people = api.get("/v1/me/people", headers=applicant).json()["people"]
    assert [p["person_id"] for p in people] == [household["ann"]]
    # Ann, and Bo on the application she made; never the other household.
    assert _sees(api, applicant, household) == {"ann", "bo"}
    case = api.get(f"/v1/me/people/{household['ann']}", headers=applicant).json()
    assert [a["applicant"] for a in case["applications"]] == [True]
    # What only a worker sees isn't there: a death can be a report nobody confirmed.
    assert not {"death", "medicare_number", "renewals"} & set(case)
    # Staff routes stay closed to an applicant.
    assert api.get(_links(household["ann"]), headers=applicant).status_code == 403
    assert api.get(f"/v1/people/{household['ann']}", headers=applicant).status_code == 403

    listed = api.get(_links(household["ann"]), headers=worker).json()["links"]
    assert [(link["linked"], link["ended_at"]) for link in listed] == [(True, None)]
    assert "code" not in listed[0] and "subject" not in listed[0]


def test_a_code_works_once_and_for_one_sign_in(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
) -> None:
    code = _issue(api, worker, household["ann"])["code"]
    assert _claim(api, applicant, code).status_code == 201
    someone = bearer(mint(sub="applicant-0002", roles=["applicant"]))
    assert _claim(api, someone, code).json() == {"detail": "code_not_usable"}
    assert _claim(api, applicant, code).status_code == 404
    assert _sees(api, someone, household) == set()


def test_an_ended_or_expired_code_links_nothing(
    api: TestClient,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
    owner_session: Session,
) -> None:
    ended = _issue(api, worker, household["ann"])
    done = api.post(f"{_links(household['ann'])}/{ended['link_id']}/end", headers=worker)
    assert done.status_code == 200 and done.json()["ended_at"]
    assert _claim(api, applicant, ended["code"]).status_code == 404
    again = api.post(f"{_links(household['ann'])}/{ended['link_id']}/end", headers=worker)
    assert again.status_code == 404

    expired = _issue(api, worker, household["ann"])
    owner_session.execute(
        text("UPDATE account_link SET expires_at = now() - interval '1 second' WHERE id = :id"),
        {"id": expired["link_id"]},
    )
    owner_session.commit()
    assert _claim(api, applicant, expired["code"]).status_code == 404
    assert _sees(api, applicant, household) == set()


def test_ending_a_link_takes_the_records_away(
    api: TestClient,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
) -> None:
    issued = _issue(api, worker, household["ann"])
    _claim(api, applicant, issued["code"])
    assert _sees(api, applicant, household) == {"ann", "bo"}
    api.post(f"{_links(household['ann'])}/{issued['link_id']}/end", headers=worker)
    assert _sees(api, applicant, household) == set()
    assert api.get("/v1/me/people", headers=applicant).json() == {"people": []}


def test_a_merge_ends_every_self_link_of_both_records(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
    db_session: Session,
) -> None:
    """Someone filed as "other", with a number nobody had, and was linked as that record. A worker
    merges it into Ann's as a duplicate: had the link held, it would now show Ann's whole case.
    Every self link of either record ends, a code still waiting too; a representative's doesn't
    (decision of 2026-12-28)."""
    other, ann = household["other"], household["ann"]
    _claim(api, applicant, _issue(api, worker, other)["code"])
    assert _sees(api, applicant, household) == {"other"}
    waiting = _issue(api, worker, ann)
    designated = api.post(f"/v1/people/{ann}/representatives", json=medicaid(), headers=worker)
    lineage = designated.json()["lineage_id"]
    rep = bearer(mint(sub="rep-0001", roles=["authorized_representative"]))
    issued = _issue(api, worker, ann, kind="representative", representative=lineage)
    _claim(api, rep, issued["code"])

    PersonService(db_session).merge(uuid.UUID(other), uuid.UUID(ann), "the same person")
    db_session.commit()

    assert _sees(api, applicant, household) == set()
    assert api.get("/v1/me/people", headers=applicant).json() == {"people": []}
    stranger = bearer(mint(sub="applicant-0002", roles=["applicant"]))
    assert _claim(api, stranger, waiting["code"]).status_code == 404
    assert _sees(api, rep, household) == {"ann", "other"}
    ended = db_session.scalars(
        select(AccountLink)
        .where(AccountLink.kind == "self")
        .execution_options(populate_existing=True)
    ).all()
    assert len(ended) == 2
    assert all(row.ended_at is not None and row.ended_by for row in ended)


def test_too_many_wrong_codes_in_a_day_are_refused(
    api: TestClient,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
    db_session: Session,
) -> None:
    code = _issue(api, worker, household["ann"])["code"]
    for _ in range(5):
        assert _claim(api, applicant, "AAAA-BBBB-CCCC").status_code == 404
    assert _claim(api, applicant, code).json() == {"detail": "too_many_tries"}
    denied = db_session.scalars(
        select(AuditEvent.fields)
        .where(AuditEvent.resource_type == "account_link")
        .where(AuditEvent.outcome == Outcome.DENIED)
    ).all()
    # Each wrong code is recorded, with nothing of what was typed.
    assert denied == [["subject", "linked_at"]] * 5


def test_a_representative_sees_the_person_while_the_designation_holds(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    household: dict[str, str],
) -> None:
    bo = household["bo"]
    designated = api.post(f"/v1/people/{bo}/representatives", json=medicaid(), headers=worker)
    assert designated.status_code == 201, designated.text
    lineage = designated.json()["lineage_id"]

    wrong = api.post(
        _links(bo),
        json={"kind": "representative", "representative": str(uuid.uuid4())},
        headers=worker,
    )
    assert wrong.status_code == 422
    assert wrong.json()["detail"][0]["type"] == "not_a_representative"
    assert api.post(_links(bo), json={"kind": "representative"}, headers=worker).status_code == 422
    assert (
        api.post(_links(bo), json={"kind": "self", "representative": lineage}, headers=worker)
    ).status_code == 422

    issued = _issue(api, worker, bo, kind="representative", representative=lineage)
    rep = bearer(mint(sub="rep-0001", roles=["authorized_representative"]))
    claimed = _claim(api, rep, issued["code"]).json()
    assert (claimed["person_id"], claimed["kind"]) == (bo, "representative")
    # Bo only: not Ann, though Bo is on her application.
    assert _sees(api, rep, household) == {"bo"}

    api.post(
        f"/v1/people/{bo}/representatives/{lineage}/end",
        # Ended today in Rhode Island, as row-level security reads it: never UTC's date.
        json={"ended_on": datetime.now(RHODE_ISLAND).date().isoformat()},
        headers=worker,
    )
    assert _sees(api, rep, household) == set()


def test_only_staff_give_codes(
    api: TestClient, mint: Mint, applicant: Headers, household: dict[str, str]
) -> None:
    for roles in (["applicant"], ["assister"], ["auditor"], ["policy_admin"]):
        who = bearer(mint(sub="someone", roles=roles))
        response = api.post(_links(household["ann"]), json={"kind": "self"}, headers=who)
        assert response.status_code == 403, roles
    supervisor = bearer(mint(sub="supervisor-0001", roles=["supervisor"]))
    assert (
        api.post(_links(household["ann"]), json={"kind": "self"}, headers=supervisor).status_code
        == 201
    )
    assert (
        api.post(_links(str(uuid.uuid4())), json={"kind": "self"}, headers=supervisor).status_code
        == 404
    )
    assert api.get(_links(str(uuid.uuid4())), headers=supervisor).status_code == 404
    # Staff never claim a code: they see everyone already.
    assert _claim(api, supervisor, "AAAA-BBBB-CCCC").status_code == 403


def test_codes_are_never_logged_or_audited(
    api: TestClient,
    worker: Headers,  # noqa: F811
    applicant: Headers,
    household: dict[str, str],
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    code = _issue(api, worker, household["ann"])["code"]
    _claim(api, applicant, code)
    plain = normalized(code)
    assert code not in caplog.text and plain not in caplog.text
    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "account_link")
    ).all()
    assert [e.action.value for e in events] == ["create", "update"]
    assert all(code not in str(e.fields) and plain not in str(e.fields) for e in events)
