"""A retried SNAP submission is safe (#127): the same key returns the one already recorded, the
same key with other content is refused, and the database keeps two attempts from both landing."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.snap_applications import SnapApplicationService
from tests.test_snap_applications import URL, Body, _written, body, worker

__all__ = ["body", "worker"]  # the imported fixtures

pytestmark = pytest.mark.db


def _keyed(body: Body) -> Body:
    return {**body, "submission_key": str(uuid.uuid4())}


def test_a_retry_with_the_same_key_returns_the_same_application(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    keyed = _keyed(body)
    first = api.post(URL, json=keyed, headers=worker)
    assert first.status_code == 201, first.text
    recorded = _written(db_session)

    again = api.post(URL, json=keyed, headers=worker)
    assert again.status_code == 200, again.text  # not 201: nothing new was created
    assert again.json() == first.json()  # the same application and the same person ids
    assert _written(db_session) == recorded  # no second application, no second set of people


def test_the_same_key_with_other_content_is_refused_and_records_nothing(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    keyed = _keyed(body)
    assert api.post(URL, json=keyed, headers=worker).status_code == 201
    recorded = _written(db_session)

    changed = {**keyed, "income": []}  # same key, different answers
    refused = api.post(URL, json=changed, headers=worker)
    assert refused.status_code == 409, refused.text
    (problem,) = refused.json()["detail"]
    assert problem["type"] == "submission_changed"
    assert problem["loc"] == ["body", "submission_key"]
    assert _written(db_session) == recorded  # the conflicting attempt wrote nothing


def test_without_a_key_each_submission_is_its_own_application(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    first = api.post(URL, json=body, headers=worker)
    second = api.post(URL, json=body, headers=worker)
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["application_id"] != second.json()["application_id"]
    assert _written(db_session)["application"] == 2


def test_two_attempts_at_once_cannot_both_be_recorded(
    api: TestClient,
    db_session: Session,
    body: Body,
    worker: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second attempt's up-front check misses (as a true race would), so it writes a full set
    of people and only the unique index stops it; it then returns the first one, unchanged."""
    keyed = _keyed(body)
    first = api.post(URL, json=keyed, headers=worker)
    assert first.status_code == 201, first.text
    recorded = _written(db_session)

    real = SnapApplicationService._by_submission_key
    calls = {"n": 0}

    def blind_once(self: SnapApplicationService, key: uuid.UUID) -> Any:
        calls["n"] += 1
        return None if calls["n"] == 1 else real(self, key)

    monkeypatch.setattr(SnapApplicationService, "_by_submission_key", blind_once)
    again = api.post(URL, json=keyed, headers=worker)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()  # the first application, returned unchanged
    assert calls["n"] >= 2  # the up-front miss, then the recovery lookup
    assert _written(db_session) == recorded  # the losing attempt left nothing behind


def test_the_key_is_not_logged(
    api: TestClient, body: Body, worker: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    keyed = _keyed(body)
    capsys.readouterr()
    assert api.post(URL, json=keyed, headers=worker).status_code == 201
    logged = capsys.readouterr()
    assert keyed["submission_key"] not in (logged.out + logged.err)
    assert body["people"][0]["given_name"] not in (logged.out + logged.err)
