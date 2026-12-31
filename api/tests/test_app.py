"""App factory behaviour: environment-dependent docs, CORS and request logging."""

import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.main import create_app
from tests.test_config import CONTACTS

SECRET = "test-secret-key-not-used-anywhere-real-0123456789"
DB = "postgresql://rie:x@localhost:5432/rie_test"


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {"database_url": DB, "secret_key": SECRET}
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg,arg-type]


def test_docs_and_openapi_available_outside_production() -> None:
    client = TestClient(create_app(_settings(environment=Environment.DEVELOPMENT)))
    assert client.get("/docs").status_code == 200
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    assert "/healthz" in spec.json()["paths"]


@pytest.mark.parametrize("on", [True, False])
def test_the_api_description_and_the_log_say_whether_it_is_in_demo_mode(
    on: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    client = TestClient(create_app(_settings(demo_mode=on)))
    assert json.loads(capsys.readouterr().out)["demo_mode"] is on
    description = client.get("/openapi.json").json()["info"]["description"]
    assert ("DEMO MODE" in description) is on
    assert "Not an official State of Rhode Island product." in description


def test_docs_and_openapi_disabled_in_production() -> None:
    settings = _settings(
        environment=Environment.PRODUCTION,
        allow_synthetic_identifiers=False,
        migration_database_url="postgresql://owner:x@localhost:5432/rie_test",
        **CONTACTS,
    )
    assert settings.is_production is True
    client = TestClient(create_app(settings))
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/healthz").status_code == 200


def test_cors_allows_only_configured_origins() -> None:
    client = TestClient(create_app(_settings(cors_origins=["http://localhost:5173"])))
    preflight = {"Access-Control-Request-Method": "GET"}
    allowed = client.options("/healthz", headers={"Origin": "http://localhost:5173", **preflight})
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    denied = client.options("/healthz", headers={"Origin": "https://evil.example", **preflight})
    assert "access-control-allow-origin" not in denied.headers


def test_no_cors_headers_when_no_origins_configured() -> None:
    client = TestClient(create_app(_settings(cors_origins=[])))
    resp = client.get("/healthz", headers={"Origin": "http://localhost:5173"})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers


def test_request_log_has_metadata_but_never_bodies_or_query_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = TestClient(create_app(_settings(log_json=True)))
    capsys.readouterr()
    client.get("/healthz?ssn=900-12-3456", headers={"X-Request-ID": "not-a-uuid"})
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    req = next(e for e in lines if e["event"] == "http_request")
    assert req["method"] == "GET"
    assert req["path"] == "/healthz"
    assert req["status_code"] == 200
    assert len(req["request_id"]) == 36
    assert "900-12-3456" not in json.dumps(lines)


def test_request_log_names_the_route_never_the_path(capsys: pytest.CaptureFixture[str]) -> None:
    # A draft's key is a capability: whoever reads the log must not be able to open the draft.
    client = TestClient(create_app(_settings(log_json=True)), raise_server_exceptions=False)
    capsys.readouterr()
    key = "Zk3secret-draft-key-Q9"
    client.get(f"/v1/application-drafts/{key}")
    client.get("/no/such/route")
    out = capsys.readouterr().out
    paths = [e["path"] for e in map(json.loads, out.splitlines()) if e["event"] == "http_request"]
    assert paths == ["/v1/application-drafts/{submission_key}", "unmatched"]
    assert key not in out


def test_a_wildcard_origin_is_refused() -> None:
    with pytest.raises(ValueError, match="wildcard"):
        _settings(cors_origins=["*"])


def test_cors_never_allows_credentials() -> None:
    client = TestClient(create_app(_settings(cors_origins=["http://localhost:5173"])))
    preflight = {"Access-Control-Request-Method": "GET"}
    resp = client.options("/healthz", headers={"Origin": "http://localhost:5173", **preflight})
    assert "access-control-allow-credentials" not in resp.headers


def test_docs_page_gets_swagger_csp_while_api_keeps_strict_csp() -> None:
    client = TestClient(create_app(_settings(environment=Environment.STAGING)))
    docs = client.get("/docs")
    assert docs.status_code == 200
    csp = docs.headers["Content-Security-Policy"]
    assert "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'" in csp
    assert "frame-ancestors 'none'" in csp
    # Every asset the Swagger page references must be allowed by its CSP.
    assert "https://cdn.jsdelivr.net/npm/swagger-ui-dist" in docs.text
    assert "https://fastapi.tiangolo.com/img/favicon.png" in docs.text
    api = client.get("/healthz")
    assert api.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
