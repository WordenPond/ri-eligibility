"""Reading applications for long-term services and supports back for the worker's screens (#48).
The reads are shared with MSP (test_msp_application_reads.py); what is LTSS's own is that EAD
applications share its program and are never listed or read here, and that the community spouse
is on the application without applying."""

import uuid

import pytest
from fastapi.testclient import TestClient

from tests.auth_helpers import bearer
from tests.test_ead_applications import URL as EAD_URL
from tests.test_ead_applications import body as ead_body
from tests.test_ltss_applications import URL, Mint, decide, file, reviewed, with_spouse, worker

pytestmark = pytest.mark.db

__all__ = ["reviewed", "worker"]  # fixtures, used by name


def test_lists_reads_and_shows_the_decisions_of_ltss_applications_only(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    ltss = file(api, worker, with_spouse())
    ead = api.post(EAD_URL, json=ead_body(), headers=worker)
    assert ead.status_code == 201, ead.text
    other = ead.json()["application_id"]

    listed = api.get(URL, headers=worker)
    assert listed.status_code == 200, listed.text
    assert [a["application_id"] for a in listed.json()["applications"]] == [ltss["application_id"]]
    assert listed.json()["total"] == 1
    assert api.get(f"{URL}/{other}", headers=worker).status_code == 404
    assert api.get(f"{URL}/{other}/determinations", headers=worker).status_code == 404

    shown = api.get(f"{URL}/{ltss['application_id']}", headers=worker).json()
    assert shown["applicant"] == ltss["people"][0]["person_id"]
    assert [(p["ref"], p["applying"]) for p in shown["people"]] == [("ann", True), ("bo", False)]

    made = decide(api, worker, ltss["application_id"])
    decisions = api.get(f"{URL}/{ltss['application_id']}/determinations", headers=worker).json()
    assert [(d["determination_id"], d["person_id"], d["month"]) for d in decisions] == [
        (made["determination_id"], shown["applicant"], "2026-11-01")
    ]


def test_who_may_read(api: TestClient, mint: Mint, worker: dict[str, str], reviewed: None) -> None:
    application = file(api, worker, with_spouse())["application_id"]
    nobody = bearer(mint(sub="applicant-0001", roles=("applicant",)))
    for path in ("", f"/{application}", f"/{application}/determinations"):
        assert api.get(f"{URL}{path}", headers=nobody).status_code == 403
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=worker).status_code == 404
