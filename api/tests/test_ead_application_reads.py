"""Reading applications for Medicaid for elders and adults with disabilities back for the worker's
screens (#48). The reads are shared with MSP (test_msp_application_reads.py); what is EAD's own is
that LTSS applications share its program and are never listed or read here."""

import uuid

import pytest
from fastapi.testclient import TestClient

from tests.auth_helpers import bearer
from tests.test_ead_applications import URL, Mint, body, decide, file, reviewed, worker
from tests.test_ltss_applications import URL as LTSS_URL
from tests.test_ltss_applications import body as ltss_body

pytestmark = pytest.mark.db

__all__ = ["reviewed", "worker"]  # fixtures, used by name


def test_lists_reads_and_shows_the_decisions_of_ead_applications_only(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    ead = file(api, worker, body())
    ltss = api.post(LTSS_URL, json=ltss_body(), headers=worker)
    assert ltss.status_code == 201, ltss.text
    other = ltss.json()["application_id"]

    listed = api.get(URL, headers=worker)
    assert listed.status_code == 200, listed.text
    assert [a["application_id"] for a in listed.json()["applications"]] == [ead["application_id"]]
    assert listed.json()["total"] == 1
    assert api.get(f"{URL}/{other}", headers=worker).status_code == 404
    assert api.get(f"{URL}/{other}/determinations", headers=worker).status_code == 404

    shown = api.get(f"{URL}/{ead['application_id']}", headers=worker).json()
    assert shown["applicant"] == ead["people"][0]["person_id"]
    assert [(p["ref"], p["applying"]) for p in shown["people"]] == [
        (p["ref"], True) for p in ead["people"]
    ]

    made = decide(api, worker, ead["application_id"], month="2026-10-01")
    decisions = api.get(f"{URL}/{ead['application_id']}/determinations", headers=worker).json()
    assert [(d["determination_id"], d["month"]) for d in decisions] == [
        (d["determination_id"], "2026-10-01") for d in made
    ]


def test_who_may_read(api: TestClient, mint: Mint, worker: dict[str, str], reviewed: None) -> None:
    application = file(api, worker, body())["application_id"]
    nobody = bearer(mint(sub="applicant-0001", roles=("applicant",)))
    for path in ("", f"/{application}", f"/{application}/determinations"):
        assert api.get(f"{URL}{path}", headers=nobody).status_code == 403
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=worker).status_code == 404
