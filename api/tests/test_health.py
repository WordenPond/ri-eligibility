import uuid

import pytest
from fastapi.testclient import TestClient

from tests.db_helpers import DemoMode


def test_healthz(client: TestClient) -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "demo_mode": False}


def test_anyone_can_see_that_it_runs_in_demo_mode(demo_mode: DemoMode, client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok", "demo_mode": True}
    demo_mode(False)
    assert client.get("/healthz").json()["demo_mode"] is False


def test_security_headers_and_request_id(client: TestClient) -> None:
    resp = client.get("/healthz")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]
    assert resp.headers["Strict-Transport-Security"].startswith("max-age=")
    assert uuid.UUID(resp.headers["X-Request-ID"]).version == 4


def test_request_id_propagates_only_when_valid_uuid(client: TestClient) -> None:
    rid = str(uuid.uuid4())
    assert client.get("/healthz", headers={"X-Request-ID": rid}).headers["X-Request-ID"] == rid
    bogus = client.get("/healthz", headers={"X-Request-ID": "<script>"}).headers["X-Request-ID"]
    assert bogus != "<script>"
    assert uuid.UUID(bogus).version == 4


@pytest.mark.db
def test_readyz_with_database(client: TestClient) -> None:
    resp = client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "up"}


def test_readyz_reports_unavailable_when_database_down(client: TestClient) -> None:
    from collections.abc import Iterator

    from sqlalchemy.exc import OperationalError

    from app.db.session import get_db

    class BrokenSession:
        def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("down"))

    def broken_db() -> Iterator[BrokenSession]:
        yield BrokenSession()

    client.app.dependency_overrides[get_db] = broken_db  # type: ignore[attr-defined]
    resp = client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {"status": "unavailable", "database": "down"}
