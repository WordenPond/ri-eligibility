import uuid
from typing import cast

import anyio
import anyio.to_thread
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.db.session import get_engine, get_readiness_engine
from app.routes.health import readiness_engine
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
    async def nothing_there() -> Engine:
        return create_engine("postgresql+psycopg://rie_api:x@127.0.0.1:1/rie")

    client.app.dependency_overrides[readiness_engine] = nothing_there  # type: ignore[attr-defined]
    resp = client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {"status": "unavailable", "database": "down"}


@pytest.mark.db
def test_a_database_that_does_not_answer_is_given_up_on() -> None:
    with get_readiness_engine().connect() as connection:
        assert connection.scalar(text("SHOW statement_timeout")) == "2s"
        with pytest.raises(OperationalError, match="statement timeout"):
            connection.execute(text("SELECT pg_sleep(30)"))


def test_connections_a_process_may_hold() -> None:
    settings = get_settings().model_copy(
        update={"db_pool_size": 3, "db_max_overflow": 4, "audit_pool_size": 2}
    )
    assert settings.db_connections_per_process == 10  # and one for /readyz


async def _ask(app: FastAPI, path: str) -> int:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as asking:
        with anyio.fail_after(10):
            return (await asking.get(path)).status_code


@pytest.mark.db
@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_a_busy_copy_still_answers_its_health_checks(client: TestClient, path: str) -> None:
    """#411: requests waiting for a connection hold every worker thread and every connection.
    An orchestrator that got no answer would stop the busy copy, or send it no more requests."""
    settings = get_settings()

    async def busy() -> int:
        threads = anyio.to_thread.current_default_thread_limiter()
        for _ in range(int(threads.total_tokens)):
            threads.acquire_on_behalf_of_nowait(object())
        return await _ask(cast(FastAPI, client.app), path)

    engine = get_engine()
    held = [engine.connect() for _ in range(settings.db_pool_size + settings.db_max_overflow)]
    try:
        assert anyio.run(busy) == 200
    finally:
        for connection in held:
            connection.close()
