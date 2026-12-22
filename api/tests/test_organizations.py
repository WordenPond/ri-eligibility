"""Organizations and their members (#20): docs/architecture/organizations.md.

Kept by account admins, who see no case data; read by the database itself to decide who shares
which saved drafts (``rie_org()``). Through the API as its own role, and the database directly.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditAction, AuditContext, Purpose, acting_as
from app.models.audit import AuditEvent
from app.models.organization import AppUser
from tests.auth_helpers import bearer

pytestmark = pytest.mark.db

ORGS = "/v1/organizations"
Mint = Callable[..., str]


@pytest.fixture(autouse=True)
def purged(db_session: Session) -> None:
    """Every test here writes; db_session's teardown purges what it wrote."""


@pytest.fixture
def admin(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="account-admin-0001", roles=("account_admin",)))


def signed_in(api: TestClient, mint: Mint, sub: str, username: str | None = None) -> str:
    who = bearer(mint(sub=sub, roles=("assister",), preferred_username=username or sub))
    assert api.get("/v1/me", headers=who).status_code == 200
    return sub


def create(api: TestClient, admin: dict[str, str], code: str, name: str | None = None) -> Any:
    made = api.post(ORGS, json={"code": code, "name": name or code.title()}, headers=admin)
    assert made.status_code == 201, made.text
    return made.json()


def add(api: TestClient, admin: dict[str, str], org: str, sub: str) -> Any:
    return api.post(f"{ORGS}/{org}/members", json={"subject": sub}, headers=admin)


def problems(response: Any) -> list[tuple[str, list[Any]]]:
    return [(p["type"], p["loc"]) for p in response.json()["detail"]]


# -- who may ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "role",
    [
        "applicant",
        "authorized_representative",
        "assister",
        "eligibility_worker",
        "supervisor",
        "policy_admin",
        "auditor",
    ],
)
def test_only_account_admins_manage_organizations(api: TestClient, mint: Mint, role: str) -> None:
    who = bearer(mint(sub="someone-0001", roles=(role,)))
    some = uuid.uuid4()
    for method, url in (
        ("GET", ORGS),
        ("POST", ORGS),
        ("PATCH", f"{ORGS}/{some}"),
        ("POST", f"{ORGS}/{some}/deactivate"),
        ("GET", f"{ORGS}/{some}/members"),
        ("POST", f"{ORGS}/{some}/members"),
        ("POST", f"{ORGS}/{some}/members/{some}/end"),
        ("GET", "/v1/users"),
    ):
        assert api.request(method, url, headers=who, json={}).status_code == 403, (method, url)
    assert api.get(ORGS).status_code == 401


def test_an_account_admin_sees_no_case_data(api: TestClient, admin: dict[str, str]) -> None:
    for url in ("/v1/snap/applications", "/v1/application-drafts", "/v1/tasks"):
        assert api.get(url, headers=admin).status_code == 403, url


# -- organizations ---------------------------------------------------------------------------


def test_organizations_are_created_renamed_and_listed(
    api: TestClient, admin: dict[str, str]
) -> None:
    b = create(api, admin, "navigators-b", "Zeta Navigators")
    a = create(api, admin, "navigators-a", "  Alpha Navigators ")
    assert a | {"id": None} == {
        "id": None,
        "code": "navigators-a",
        "name": "Alpha Navigators",
        "active": True,
        "deactivated_at": None,
        "members": 0,
    }
    listed = api.get(ORGS, headers=admin).json()["organizations"]
    assert [o["code"] for o in listed] == ["navigators-a", "navigators-b"]

    renamed = api.patch(f"{ORGS}/{b['id']}", json={"name": "Beta Navigators"}, headers=admin)
    assert (renamed.status_code, renamed.json()["name"]) == (200, "Beta Navigators")
    assert api.patch(f"{ORGS}/{uuid.uuid4()}", json={"name": "X"}, headers=admin).status_code == 404

    taken = api.post(ORGS, json={"code": "navigators-a", "name": "Again"}, headers=admin)
    assert (taken.status_code, problems(taken)) == (409, [("code_taken", ["body", "code"])])
    for body in (
        {"code": "Navigators", "name": "Caps"},
        {"code": "a/b", "name": "Slash"},
        {"code": "a" * 64, "name": "Long"},
        {"code": "ok", "name": "   "},
        {"code": "ok", "name": "x" * 201},
        {"code": "ok", "name": "Extra", "colour": "red"},
    ):
        assert api.post(ORGS, json=body, headers=admin).status_code == 422, body


def test_deactivating_is_final_and_ends_every_membership(
    api: TestClient, mint: Mint, admin: dict[str, str], db_session: Session
) -> None:
    org = create(api, admin, "navigators-a")["id"]
    for sub in ("assister-0101", "assister-0102"):
        assert add(api, admin, org, signed_in(api, mint, sub)).status_code == 201
    done = api.post(f"{ORGS}/{org}/deactivate", headers=admin)
    assert done.status_code == 200
    assert (done.json()["active"], done.json()["members"]) == (False, 0)
    assert done.json()["deactivated_at"] is not None
    members = api.get(f"{ORGS}/{org}/members", headers=admin).json()["members"]
    assert all(m["ended_at"] for m in members) and len(members) == 2

    for again in (
        api.post(f"{ORGS}/{org}/deactivate", headers=admin),
        api.patch(f"{ORGS}/{org}", json={"name": "New"}, headers=admin),
        add(api, admin, org, "assister-0101"),
    ):
        assert (again.status_code, again.json()["detail"][0]["type"]) == (409, "deactivated")
    assert api.post(f"{ORGS}/{uuid.uuid4()}/deactivate", headers=admin).status_code == 404
    # Listed last, and they may now join another.
    other = create(api, admin, "navigators-b")["id"]
    assert add(api, admin, other, "assister-0101").status_code == 201
    listed = api.get(ORGS, headers=admin).json()["organizations"]
    assert [(o["code"], o["active"], o["members"]) for o in listed] == [
        ("navigators-b", True, 1),
        ("navigators-a", False, 0),
    ]


# -- members ---------------------------------------------------------------------------------


def test_one_organization_at_a_time_and_history_kept(
    api: TestClient, mint: Mint, admin: dict[str, str]
) -> None:
    a = create(api, admin, "navigators-a", "Alpha Navigators")["id"]
    b = create(api, admin, "navigators-b")["id"]
    sub = signed_in(api, mint, "assister-0101", "ana.assister")

    unknown = add(api, admin, a, "never-signed-in")
    assert (unknown.status_code, problems(unknown)) == (
        422,
        [("unknown_user", ["body", "subject"])],
    )
    assert add(api, admin, str(uuid.uuid4()), sub).status_code == 404

    joined = add(api, admin, a, sub)
    assert joined.status_code == 201
    member = joined.json()
    assert (member["subject"], member["username"], member["ended_at"]) == (
        sub,
        "ana.assister",
        None,
    )
    for org in (a, b):
        twice = add(api, admin, org, sub)
        assert twice.status_code == 409
        [problem] = twice.json()["detail"]
        assert (problem["type"], problem["organization"]) == (
            "already_member",
            {"id": a, "name": "Alpha Navigators"},
        )

    # Ended: final, and kept. Then they can join another, or the same one again.
    assert api.post(f"{ORGS}/{b}/members/{member['id']}/end", headers=admin).status_code == 404
    ended = api.post(f"{ORGS}/{a}/members/{member['id']}/end", headers=admin)
    assert ended.status_code == 200 and ended.json()["ended_at"]
    again = api.post(f"{ORGS}/{a}/members/{member['id']}/end", headers=admin)
    assert (again.status_code, again.json()["detail"][0]["type"]) == (409, "ended")
    assert add(api, admin, a, sub).status_code == 201
    history = api.get(f"{ORGS}/{a}/members", headers=admin).json()["members"]
    assert [m["ended_at"] is None for m in history] == [True, False]
    assert api.get(f"{ORGS}/{uuid.uuid4()}/members", headers=admin).status_code == 404


def test_people_who_signed_in_can_be_found(
    api: TestClient, mint: Mint, admin: dict[str, str], db_session: Session
) -> None:
    org = create(api, admin, "navigators-a", "Alpha Navigators")["id"]
    signed_in(api, mint, "assister-0101", "ana.assister")
    signed_in(api, mint, "assister-0102", "bo_assister")
    assert add(api, admin, org, "assister-0101").status_code == 201

    def found(q: str) -> list[tuple[str, Any]]:
        users = api.get("/v1/users", params={"q": q}, headers=admin).json()["users"]
        return [(u["username"], u["organization"]) for u in users]

    assert found("ASSISTER") == [
        ("ana.assister", {"id": org, "name": "Alpha Navigators"}),
        ("bo_assister", None),
    ]
    assert found("bo_") == [("bo_assister", None)]
    # Wildcards are only text: neither matches everyone.
    assert found("%") == found("_x_") == []
    # A new username replaces the old one; the user is still the same.
    signed_in(api, mint, "assister-0102", "bo.renamed")
    assert found("bo") == [("bo.renamed", None)]
    user = db_session.scalars(select(AppUser).where(AppUser.subject == "assister-0102")).one()
    assert user.first_seen_at <= user.last_seen_at
    # Signed in without any role: not recorded, so not found.
    roleless = bearer(mint(sub="nobody-0001", roles=(), preferred_username="nobody"))
    assert api.get("/v1/me", headers=roleless).status_code == 403
    assert found("nobody") == []


def test_every_change_and_list_of_people_is_audited(
    api: TestClient, mint: Mint, admin: dict[str, str], db_session: Session
) -> None:
    org = create(api, admin, "navigators-a")["id"]
    member = add(api, admin, org, signed_in(api, mint, "assister-0101")).json()
    api.patch(f"{ORGS}/{org}", json={"name": "Renamed"}, headers=admin)
    api.get(f"{ORGS}/{org}/members", headers=admin)
    api.get("/v1/users", params={"q": "assister"}, headers=admin)
    api.post(f"{ORGS}/{org}/members/{member['id']}/end", headers=admin)
    api.post(f"{ORGS}/{org}/deactivate", headers=admin)
    events = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.actor_id == "account-admin-0001")
        .order_by(AuditEvent.seq)
    ).all()
    assert [(e.action, e.resource_type) for e in events] == [
        (AuditAction.CREATE, "organization"),
        (AuditAction.CREATE, "organization_membership"),
        (AuditAction.UPDATE, "organization"),
        (AuditAction.READ, "organization_membership"),
        (AuditAction.READ, "app_user"),
        (AuditAction.UPDATE, "organization_membership"),
        (AuditAction.UPDATE, "organization"),
    ]
    assert events[2].fields == ["name"] and events[5].fields == ["ended_at", "ended_by"]


# -- the database ----------------------------------------------------------------------------


def _as(actor: str) -> AuditContext:
    return AuditContext(actor, ActorType.USER, Purpose.CASE_MANAGEMENT)


def test_the_database_says_whose_organization_it_is(
    api: TestClient, mint: Mint, admin: dict[str, str], db_session: Session
) -> None:
    org = create(api, admin, "navigators-a")["id"]
    member = add(api, admin, org, signed_in(api, mint, "assister-0101")).json()

    def org_of(actor: str) -> Any:
        with acting_as(_as(actor)):
            found = db_session.scalar(text("SELECT rie_org()"))
        db_session.rollback()
        return found

    assert str(org_of("assister-0101")) == org
    assert org_of("assister-0999") is None
    db_session.rollback()
    assert db_session.scalar(text("SELECT rie_org()")) is None  # no context, nobody's
    api.post(f"{ORGS}/{org}/members/{member['id']}/end", headers=admin)
    assert org_of("assister-0101") is None


def test_ends_and_deactivations_are_final_and_one_open_membership_each(
    api: TestClient, mint: Mint, admin: dict[str, str], db_session: Session
) -> None:
    org = create(api, admin, "navigators-a")["id"]
    other = create(api, admin, "navigators-b")["id"]
    member = add(api, admin, org, signed_in(api, mint, "assister-0101")).json()
    api.post(f"{ORGS}/{org}/members/{member['id']}/end", headers=admin)
    api.post(f"{ORGS}/{org}/deactivate", headers=admin)
    with acting_as(_as("account-admin-0001")):
        for sql in (
            "UPDATE organization_membership SET ended_at = NULL, ended_by = NULL WHERE id = :id",
            "UPDATE organization SET deactivated_at = NULL, deactivated_by = NULL WHERE id = :o",
        ):
            with pytest.raises(ProgrammingError, match="is final"):
                db_session.execute(text(sql), {"id": member["id"], "o": org})
            db_session.rollback()
        add(api, admin, other, "assister-0101")
        with pytest.raises(IntegrityError, match="ux_organization_membership_open"):
            db_session.execute(
                text(
                    "INSERT INTO organization_membership (id, organization_id, subject, "
                    "started_by) VALUES (:id, :o, 'assister-0101', 'x')"
                ),
                {"id": uuid.uuid4(), "o": other},
            )
        db_session.rollback()
        with pytest.raises(ProgrammingError, match="permission denied"):
            db_session.execute(text("DELETE FROM organization_membership"))
        db_session.rollback()
