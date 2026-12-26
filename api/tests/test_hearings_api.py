"""The fair hearings API (#47): request, read, schedule, decide and the hearing officer's view.
Built on an MSP application decided through the API, the same way test_msp_applications.py does;
the continuation-of-benefits mechanism itself is tested in test_msp_applications.py and
test_snap_changes.py."""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core.audit import Purpose
from tests.auth_helpers import bearer
from tests.test_msp_applications import Mint, body, couple, decide, file, registered, reviewed

pytestmark = pytest.mark.db

__all__ = ["registered", "reviewed"]  # the fixtures

RHODE_ISLAND = ZoneInfo("America/New_York")


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


@pytest.fixture
def officer(mint: Mint) -> dict[str, str]:
    return bearer(
        mint(sub="officer-0001", roles=("hearing_officer",)),
        **{"X-Purpose-Of-Use": Purpose.APPEAL.value},
    )


def _hearing(
    api: TestClient,
    worker: dict[str, str],
    determination_id: str,
    *,
    requested_on: date | None = None,
    **extra: Any,
) -> dict[str, Any]:
    body_ = {
        "determination_id": determination_id,
        "requested_on": (requested_on or _today()).isoformat(),
        "channel": "phone",
        **extra,
    }
    response = api.post("/v1/hearings", json=body_, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _decided(api: TestClient, worker: dict[str, str], db_session: Any) -> dict[str, Any]:
    application = file(api, worker, body())["application_id"]
    [decided] = decide(api, worker, application)
    return decided


def test_requesting_a_hearing(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(
        api, worker, decided["determination_id"], reason="disagree with the income used"
    )
    assert hearing["determination_id"] == decided["determination_id"]
    assert hearing["application_id"] == decided["application_id"]
    assert hearing["continued_benefits_elected"] is True
    assert hearing["channel"] == "phone"


def test_a_household_member_who_is_not_the_applicant_can_request_their_own_hearing(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    """7 CFR 273.15(a): any household member may ask for a hearing, not only the applicant whose
    name the determination is filed under. The request names the real person asking, so a later
    per-person continuation check (``HearingService.pending_continuation``) can find it for them
    and not for the applicant."""
    created = file(api, worker, couple())
    ids = {p["ref"]: p["person_id"] for p in created["people"]}
    ann_determination, _ = decide(api, worker, created["application_id"])
    hearing = _hearing(api, worker, ann_determination["determination_id"], person_id=ids["bo"])
    assert hearing["person_id"] == ids["bo"]
    assert hearing["determination_id"] == ann_determination["determination_id"]


def test_requesting_a_hearing_on_an_unknown_determination_is_404(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    response = api.post(
        "/v1/hearings",
        json={
            "determination_id": "00000000-0000-4000-8000-000000000001",
            "requested_on": _today().isoformat(),
            "channel": "phone",
        },
        headers=worker,
    )
    assert response.status_code == 404, response.text


def test_requesting_a_hearing_in_the_future_is_422(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    decided = _decided(api, worker, db_session)
    response = api.post(
        "/v1/hearings",
        json={
            "determination_id": decided["determination_id"],
            "requested_on": (_today() + timedelta(days=1)).isoformat(),
            "channel": "phone",
        },
        headers=worker,
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["type"] == "future_date"


def test_reading_a_hearing(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    shown = api.get(f"/v1/hearings/{hearing['id']}", headers=worker)
    assert shown.status_code == 200, shown.text
    out = shown.json()
    assert out["request"]["id"] == hearing["id"]
    assert out["schedule"] is None
    assert out["decision"] is None


def test_reading_an_unknown_hearing_is_404(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    response = api.get("/v1/hearings/00000000-0000-4000-8000-000000000001", headers=worker)
    assert response.status_code == 404, response.text


def test_listing_hearings_for_an_application(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    listed = api.get(
        "/v1/hearings", params={"application_id": decided["application_id"]}, headers=worker
    )
    assert listed.status_code == 200, listed.text
    assert [h["id"] for h in listed.json()] == [hearing["id"]]


def test_scheduling_a_hearing(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    when = datetime.now().astimezone().replace(microsecond=0) + timedelta(days=30)
    scheduled = api.post(
        f"/v1/hearings/{hearing['id']}/schedule",
        json={"scheduled_for": when.isoformat()},
        headers=worker,
    )
    assert scheduled.status_code == 201, scheduled.text
    assert scheduled.json()["adjustment_conference"] is False


def test_a_worker_cannot_decide_a_hearing(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    """42 CFR 431.10(b): deciding is the hearing officer's authority, not the worker's."""
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    response = api.post(
        f"/v1/hearings/{hearing['id']}/decide",
        json={"outcome": "upheld", "decided_on": _today().isoformat()},
        headers=worker,
    )
    assert response.status_code == 403, response.text


def test_a_hearing_officer_decides_a_hearing(
    api: TestClient,
    worker: dict[str, str],
    officer: dict[str, str],
    reviewed: None,
    db_session: Any,
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    response = api.post(
        f"/v1/hearings/{hearing['id']}/decide",
        json={"outcome": "upheld", "decided_on": _today().isoformat()},
        headers=officer,
    )
    assert response.status_code == 201, response.text
    assert response.json()["outcome"] == "upheld"


def test_a_reversal_needs_the_month_to_redecide(
    api: TestClient,
    worker: dict[str, str],
    officer: dict[str, str],
    reviewed: None,
    db_session: Any,
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    missing = api.post(
        f"/v1/hearings/{hearing['id']}/decide",
        json={"outcome": "reversed", "decided_on": _today().isoformat()},
        headers=officer,
    )
    assert missing.status_code == 422, missing.text
    assert missing.json()["detail"][0]["type"] == "redecide_month_required"

    given = api.post(
        f"/v1/hearings/{hearing['id']}/decide",
        json={
            "outcome": "reversed",
            "decided_on": _today().isoformat(),
            "redecide_month": "2026-11-01",
        },
        headers=officer,
    )
    assert given.status_code == 201, given.text
    assert given.json()["redecide_application_id"] == decided["application_id"]


def test_a_hearing_cannot_be_decided_twice(
    api: TestClient,
    worker: dict[str, str],
    officer: dict[str, str],
    reviewed: None,
    db_session: Any,
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    first = api.post(
        f"/v1/hearings/{hearing['id']}/decide",
        json={"outcome": "upheld", "decided_on": _today().isoformat()},
        headers=officer,
    )
    assert first.status_code == 201, first.text
    again = api.post(
        f"/v1/hearings/{hearing['id']}/decide",
        json={"outcome": "upheld", "decided_on": _today().isoformat()},
        headers=officer,
    )
    assert again.status_code == 409, again.text


def test_the_hearing_officer_view_shows_the_replay(
    api: TestClient,
    worker: dict[str, str],
    officer: dict[str, str],
    reviewed: None,
    db_session: Any,
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    shown = api.get(f"/v1/hearings/{hearing['id']}/officer-view", headers=officer)
    assert shown.status_code == 200, shown.text
    out = shown.json()
    assert out["view"]["request"]["id"] == hearing["id"]
    assert out["replay"]["determination_id"] == decided["determination_id"]
    assert out["replay"]["identical"] is True


def test_a_worker_cannot_see_the_hearing_officer_view(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Any
) -> None:
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    response = api.get(f"/v1/hearings/{hearing['id']}/officer-view", headers=worker)
    assert response.status_code == 403, response.text


def test_a_no_show_is_an_outcome_of_its_own(
    api: TestClient,
    worker: dict[str, str],
    officer: dict[str, str],
    reviewed: None,
    db_session: Any,
) -> None:
    """42 CFR 431.223(b); 7 CFR 273.15(j)(1)(ii) (#367)."""
    decided = _decided(api, worker, db_session)
    hearing = _hearing(api, worker, decided["determination_id"])
    said = {"outcome": "no_show", "decided_on": _today().isoformat()}
    response = api.post(f"/v1/hearings/{hearing['id']}/decide", json=said, headers=officer)
    assert response.status_code == 201, response.text
    read = api.get(f"/v1/hearings/{hearing['id']}", headers=worker).json()
    assert read["decision"]["outcome"] == "no_show"
