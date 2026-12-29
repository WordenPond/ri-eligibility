"""A person's case view (#48): the applications they are on, their coverage, every decision about
them and every version of every record about them (docs/architecture/case-view.md)."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_ead_applications import URL as EAD_URL
from tests.test_ead_applications import body as ead_body
from tests.test_ltss_applications import URL, Mint, _people, body, file, gift, reviewed, worker
from tests.test_ltss_applications import with_spouse as ltss_couple
from tests.test_magi_applications import alone as magi_alone
from tests.test_magi_applications import file as magi_file
from tests.test_msp_applications import URL as MSP_URL
from tests.test_msp_applications import body as msp_body
from tests.test_snap_determinations import URL as SNAP_URL
from tests.test_snap_determinations import Family
from tests.test_snap_determinations import registered as snap_registered

pytestmark = pytest.mark.db

__all__ = ["reviewed", "snap_registered", "worker"]  # fixtures, used by name

PEOPLE = "/v1/people"


def _case(api: TestClient, who: dict[str, str], person: str, path: str = "") -> Any:
    response = api.get(f"{PEOPLE}/{person}{path}", headers=who)
    assert response.status_code == 200, response.text
    return response.json()


def _couple(api: TestClient, worker: dict[str, str]) -> tuple[str, str, str]:
    """Ann applies, with a gift, and Bo, her husband, stays at home. Decided once."""
    created = file(api, worker, ltss_couple(transfers=[gift()]))
    ann, bo = (p["person_id"] for p in created["people"])
    return created["application_id"], ann, bo


def test_the_applicant_sees_her_application_and_her_decision(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    application, ann, _ = _couple(api, worker)
    made = api.post(f"{URL}/{application}/determine", headers=worker).json()
    [decided] = made["determinations"]

    case = _case(api, worker, ann)
    first = _people("hh006")[0]
    assert (case["given_name"], case["family_name"]) == (first["given_name"], first["family_name"])
    assert [(a["application_id"], a["kind"], a["applicant"]) for a in case["applications"]] == [
        (application, "ltss", True)
    ]
    assert case["applications"][0]["program"] == "non_magi_medicaid"
    assert [
        (d["determination_id"], d["rule_id"], d["month"], d["about_them"], d["outcome"])
        for d in case["determinations"]
    ] == [(decided["determination_id"], "ltss.application", "2026-11-01", True, decided["outcome"])]
    assert case["coverage"] == []  # nothing granted: nothing is verified yet


def test_a_magi_application_has_a_page(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = magi_file(api, worker, magi_alone())
    case = _case(api, worker, created["people"][0]["person_id"])
    assert [(a["application_id"], a["kind"]) for a in case["applications"]] == [
        (created["application_id"], "magi")
    ]


def test_the_spouse_sees_the_decision_that_read_facts_about_him(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    application, _, bo = _couple(api, worker)
    made = api.post(f"{URL}/{application}/determine", headers=worker).json()
    [decided] = made["determinations"]

    case = _case(api, worker, bo)
    assert [(a["kind"], a["applicant"]) for a in case["applications"]] == [("ltss", False)]
    assert [(d["determination_id"], d["about_them"]) for d in case["determinations"]] == [
        (decided["determination_id"], False)
    ]


def test_coverage_is_what_a_decision_granted(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    application, ann = created["application_id"], created["people"][0]["person_id"]
    verify_all(db_session)
    made = api.post(f"{URL}/{application}/determine", headers=worker).json()
    [granted] = made["granted"]

    [coverage] = _case(api, worker, ann)["coverage"]
    assert coverage == {
        "program": "non_magi_medicaid",
        "eligibility_group": granted["eligibility_group"],
        "start": granted["start"],
        "end": granted["end"],
        "determination_id": granted["determination_id"],
        "ended_by_determination_id": None,
        "goes_on": False,  # its period has not ended
    }


def test_each_application_says_which_pages_show_it(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    for url, said, kind in ((MSP_URL, msp_body(), "msp"), (EAD_URL, ead_body(), "ead")):
        created = api.post(url, json=said, headers=worker)
        assert created.status_code == 201, created.text
        person = created.json()["people"][0]["person_id"]
        [application] = _case(api, worker, person)["applications"]
        assert (application["kind"], application["applicant"]) == (kind, True)


# -- the records -------------------------------------------------------------------------------


def test_the_records_of_a_medicaid_application(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    _, ann, bo = _couple(api, worker)

    records = _case(api, worker, ann, "/history")["records"]
    by_kind: dict[str, list[Any]] = {}
    for r in records:
        by_kind.setdefault(r["kind"], []).append(r)
    medicare = sorted(r["versions"][-1]["answers"]["part"] for r in by_kind["medicare"])
    assert medicare == ["a", "b"]
    [care] = by_kind["level-of-care"]
    assert care["versions"][-1]["answers"] == {
        "level": "highest",
        "assessed_by": "eohhs",
        "assessed_on": "2026-10-20",
    }
    [given] = by_kind["asset-transfer"]
    assert given["versions"][-1]["answers"]["equity_value"] == "30000.00"
    assert given["versions"][-1]["valid_from"] == "2025-03-10"
    [spouse] = by_kind["relationships"]
    assert spouse["versions"][-1]["answers"]["kind"] == "spouse"
    assert {ann, bo} == {spouse["versions"][-1]["answers"][end] for end in ("a", "b")}
    assert {"birth-date", "immigration-status", "income", "resource-ownership"} <= set(by_kind)
    assert {r["person_id"] for r in records} <= {ann, bo, None}
    # Bo's own income is his, never hers.
    assert all(r["person_id"] == ann for r in by_kind["income"])


def test_the_records_of_a_snap_household_member(
    api: TestClient, db_session: Session, mint: Mint, snap_registered: None, reviewed: None
) -> None:
    family = Family(api, db_session, mint).file()
    ana = str(family.ids["ana"])
    snap = api.get(f"{SNAP_URL}/{family.application}/history", headers=family.worker).json()
    hers = {
        r["record_id"]: r["versions"]
        for r in snap["records"]
        if r["person_id"] == ana and r["kind"] not in ("lives-together", "eats-together")
    }

    records = _case(api, family.worker, ana, "/history")["records"]
    assert {r["record_id"]: r["versions"] for r in records if r["record_id"] in hers} == hers
    assert not {r["kind"] for r in records} & {"lives-together", "eats-together"}
    [application] = _case(api, family.worker, ana)["applications"]
    assert (application["kind"], application["applicant"]) == ("snap", True)


# -- who may read it, and the audit log --------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "status"),
    [
        ("eligibility_worker", 200),
        ("supervisor", 200),
        ("assister", 403),
        ("applicant", 403),
        ("authorized_representative", 403),
        ("policy_admin", 403),
        ("auditor", 403),
    ],
)
def test_who_may_read_it(
    api: TestClient, worker: dict[str, str], mint: Mint, reviewed: None, role: str, status: int
) -> None:
    _, ann, _ = _couple(api, worker)
    someone = bearer(mint(sub="someone-0001", roles=(role,)))
    for path in ("", "/history"):
        assert api.get(f"{PEOPLE}/{ann}{path}", headers=someone).status_code == status
        assert api.get(f"{PEOPLE}/{ann}{path}").status_code == 401


def test_nobody_is_found_who_isnt_on_record(api: TestClient, worker: dict[str, str]) -> None:
    for path in ("", "/history"):
        assert api.get(f"{PEOPLE}/{uuid.uuid4()}{path}", headers=worker).status_code == 404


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
    reader = bearer(mint(sub="worker-0003"))
    application, ann, _ = _couple(api, reader)
    api.post(f"{URL}/{application}/determine", headers=reader)
    already = len(_reads(db_session, "worker-0003"))

    _case(api, reader, ann)
    shown = {e.resource_type: e for e in _reads(db_session, "worker-0003")[already:]}
    assert set(shown) == {"person_name", "application", "determination"}
    assert shown["person_name"].fields == ["given_name", "family_name"]
    assert [str(i) for i in shown["application"].resource_ids] == [application]
    assert str(shown["determination"].subject_person_ids[0]) == ann
    already += len(shown)

    _case(api, reader, ann, "/history")
    read = {e.resource_type: e for e in _reads(db_session, "worker-0003")[already:]}
    assert {"medicare_entitlement", "person_fact", "income"} <= set(read)
    assert read["medicare_entitlement"].fields == ["part", "premium_free"]
    assert all(str(p) == ann for p in read["medicare_entitlement"].subject_person_ids)
    assert "30000" not in str([e.fields for e in read.values()])
