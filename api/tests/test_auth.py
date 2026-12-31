"""Authentication and authorization: token checks, roles, purposes, denials, route coverage."""

import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Annotated, Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, Purpose, current_context
from app.core.auth import (
    ROLE_PERMISSIONS,
    AuthError,
    AuthUnavailableError,
    Permission,
    Principal,
    Role,
    SecondFactorRequiredError,
    TokenVerifier,
    jwks_resolver,
)
from app.core.config import SECOND_FACTORS, Settings, get_settings
from app.main import create_app
from app.models.audit import AuditEvent
from app.routes.security import api_routes, authorize, permission_of
from app.services.audit import default_audit_log
from tests.auth_helpers import AUDIENCE, ISSUER
from tests.test_config import CONTACTS

PUBLIC_ROUTES = {"/healthz", "/readyz"}
PERSON = uuid.UUID("00000000-0000-4000-8000-000000000001")


from tests.auth_helpers import bearer as _bearer  # noqa: E402


def _last_event(db: Session) -> AuditEvent:
    db.expire_all()
    return db.scalars(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).one()


# -- token verification --------------------------------------------------------------------


def test_valid_token_gives_a_principal(verifier: TokenVerifier, mint: Callable[..., str]) -> None:
    p = verifier.verify(mint(roles=("supervisor", "auditor", "not-a-role")))
    assert p == Principal("user-0001", "synthetic-user", frozenset({Role.SUPERVISOR, Role.AUDITOR}))


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": int(time.time()) - 120},
        {"iss": "https://evil.test.invalid/realms/ri-eligibility"},
        {"aud": "some-other-api"},
        {"sub": None},
        {"exp": None},
        {"roles": "eligibility_worker"},  # must be a list
    ],
)
def test_invalid_tokens_are_rejected(
    verifier: TokenVerifier, mint: Callable[..., str], claims: dict[str, Any]
) -> None:
    roles = claims.pop("roles", ("eligibility_worker",))
    with pytest.raises(AuthError):
        verifier.verify(mint(roles=roles, **claims))


def test_wrong_key_none_and_symmetric_algorithms_are_rejected(verifier: TokenVerifier) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "x",
        "iat": int(time.time()),
        "exp": int(time.time()) + 60,
    }
    for token in (
        jwt.encode(claims, other, algorithm="RS256"),
        jwt.encode(claims, None, algorithm="none"),
        jwt.encode(claims, "a-shared-secret-long-enough-for-hs256!!", algorithm="HS256"),
        "not-a-jwt",
    ):
        with pytest.raises(AuthError):
            verifier.verify(token)


def test_es256_tokens_are_accepted() -> None:
    ec_key = ec.generate_private_key(ec.SECP256R1())
    v = TokenVerifier(ISSUER, AUDIENCE, lambda _t: ec_key.public_key())
    now = int(time.time())
    token = jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "iat": now, "exp": now + 60, "amr": ["otp"]},
        ec_key,
        algorithm="ES256",
    )
    assert v.verify(token).roles == frozenset()


@pytest.fixture
def jwks_server(key: rsa.RSAPrivateKey) -> Iterator[str]:
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    body = json.dumps({"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/certs"
    server.shutdown()


def test_keys_come_from_the_jwks_endpoint(jwks_server: str, key: rsa.RSAPrivateKey) -> None:
    now = int(time.time())
    token = jwt.encode(
        {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "x",
            "iat": now,
            "exp": now + 60,
            "amr": ["pwd", "hwk"],
            "roles": ["auditor"],
        },
        key,
        algorithm="RS256",
        headers={"kid": "k1"},
    )
    v = TokenVerifier(ISSUER, AUDIENCE, jwks_resolver(jwks_server))
    assert v.verify(token).roles == frozenset({Role.AUDITOR})


def test_unreachable_jwks_is_unavailable_not_unauthenticated(mint: Callable[..., str]) -> None:
    v = TokenVerifier(ISSUER, AUDIENCE, jwks_resolver("http://127.0.0.1:9/certs"))
    with pytest.raises(AuthUnavailableError):
        v.verify(jwt.encode({"sub": "x"}, "k" * 32, algorithm="HS256", headers={"kid": "k1"}))


# -- roles and purposes as code ------------------------------------------------------------


def test_least_privilege_policy() -> None:
    people_data = {Permission.PERSON_READ, Permission.PERSON_WRITE, Permission.IDENTIFIER_REVEAL}
    for role in (
        Role.POLICY_ADMIN,
        Role.AUDITOR,
        Role.APPLICANT,
        Role.AUTHORIZED_REPRESENTATIVE,
        Role.ACCOUNT_ADMIN,
    ):
        assert not ROLE_PERMISSIONS[role] & people_data, role
    # Separation of duties: only the account admin manages organizations, and only that.
    managers = {r for r, perms in ROLE_PERMISSIONS.items() if Permission.ACCOUNT_MANAGE in perms}
    assert managers == {Role.ACCOUNT_ADMIN}
    assert ROLE_PERMISSIONS[Role.ACCOUNT_ADMIN] == {
        Permission.PROFILE_READ,
        Permission.ACCOUNT_MANAGE,
    }
    assert Permission.IDENTIFIER_REVEAL not in ROLE_PERMISSIONS[Role.ASSISTER]
    assert Permission.AUDIT_READ not in ROLE_PERMISSIONS[Role.ELIGIBILITY_WORKER]
    assert all(Permission.PROFILE_READ in perms for perms in ROLE_PERMISSIONS.values())
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_only_supervisors_see_workers_activity() -> None:
    """Separation of duties (ADR 0011): workers can't see each other's activity, and auditors'
    audit:read is about people's records, not staff."""
    assert {
        role for role, perms in ROLE_PERMISSIONS.items() if Permission.WORKER_ACTIVITY_READ in perms
    } == {Role.SUPERVISOR}


def test_only_a_hearing_officer_decides_a_hearing() -> None:
    """42 CFR 431.10(b): the hearing officer is never the worker whose decision is appealed
    (#47)."""
    for role in (Role.ELIGIBILITY_WORKER, Role.SUPERVISOR):
        assert Permission.HEARING_DECIDE not in ROLE_PERMISSIONS[role]
    assert Permission.HEARING_DECIDE in ROLE_PERMISSIONS[Role.HEARING_OFFICER]
    assert Permission.HEARING_RECORD not in ROLE_PERMISSIONS[Role.HEARING_OFFICER]
    for role in (Role.ELIGIBILITY_WORKER, Role.SUPERVISOR):
        assert Permission.HEARING_RECORD in ROLE_PERMISSIONS[role]


def test_a_hearing_officer_alone_has_a_default_purpose() -> None:
    """Every role must appear in ROLE_PRIORITY, or holding only that role leaves
    Principal.purposes empty and authorize()'s default-purpose fallback crashes."""
    p = Principal("x", None, frozenset({Role.HEARING_OFFICER}))
    assert p.purposes == (Purpose.APPEAL,)


def test_purposes_union_in_priority_order() -> None:
    p = Principal("x", None, frozenset({Role.AUDITOR, Role.ELIGIBILITY_WORKER}))
    assert p.purposes[0] is Purpose.CASE_MANAGEMENT
    assert Purpose.AUDIT_REVIEW in p.purposes and Purpose.BREAK_THE_GLASS in p.purposes
    assert len(p.purposes) == len(set(p.purposes))
    assert Principal("x", None, frozenset({Role.APPLICANT})).purposes == (Purpose.CLIENT_REQUEST,)


# -- the authorization dependency ----------------------------------------------------------


def test_every_route_requires_a_permission() -> None:
    app = create_app()
    routes = api_routes(app.router)
    # Cross-check the walk against the OpenAPI schema, so no route can escape this test.
    assert {r.path for r in routes} == set(app.openapi()["paths"])
    unprotected = [
        r.path for r in routes if r.path not in PUBLIC_ROUTES and permission_of(r) is None
    ]
    assert unprotected == []
    assert {r.path for r in routes if permission_of(r) is None} == PUBLIC_ROUTES


def test_missing_or_bad_token_is_401(api: TestClient) -> None:
    for headers in ({}, {"Authorization": "Bearer not-a-jwt"}, {"Authorization": "Basic eDp5"}):
        response = api.get("/v1/me", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_idp_outage_is_503(api: TestClient, mint: Callable[..., str]) -> None:
    def down(_token: str) -> Any:
        raise AuthUnavailableError("down")

    api.app.state.token_verifier = TokenVerifier(ISSUER, AUDIENCE, down)  # type: ignore[attr-defined]
    assert api.get("/v1/me", headers=_bearer(mint())).status_code == 503


@pytest.mark.db
def test_me(api: TestClient, mint: Callable[..., str]) -> None:
    body = api.get("/v1/me", headers=_bearer(mint(roles=("auditor",)))).json()
    assert body == {
        "subject": "user-0001",
        "username": "synthetic-user",
        "roles": ["auditor"],
        "permissions": ["audit:read", "determination:replay", "profile:read"],
        "purposes": ["audit_review", "quality_control", "program_integrity"],
    }


@pytest.mark.db
def test_denial_is_audited_without_path_values(
    api: TestClient, mint: Callable[..., str], db_session: Session
) -> None:
    url = f"/v1/audit/people/{PERSON}/access-history"
    response = api.get(url, headers=_bearer(mint(sub="worker-0042")))
    assert response.status_code == 403
    event = _last_event(db_session)
    assert (event.actor_id, event.outcome, event.purpose) == (
        "worker-0042",
        Outcome.DENIED,
        Purpose.CASE_MANAGEMENT,
    )
    assert event.fields == ["GET /v1/audit/people/{person_id}/access-history", "audit:read"]
    assert str(PERSON) not in repr(event.fields) and event.subject_person_ids == []
    assert event.request_id == response.headers["x-request-id"]


@pytest.mark.db
def test_user_without_roles_is_denied_and_audited(
    api: TestClient, mint: Callable[..., str], db_session: Session
) -> None:
    response = api.get("/v1/me", headers=_bearer(mint(sub="nobody-0001", roles=())))
    assert response.status_code == 403
    event = _last_event(db_session)
    assert (event.actor_id, event.outcome, event.purpose) == (
        "nobody-0001",
        Outcome.DENIED,
        Purpose.CLIENT_REQUEST,
    )


@pytest.mark.db
def test_purpose_of_use_header(
    api: TestClient, mint: Callable[..., str], db_session: Session
) -> None:
    worker = mint(roles=("eligibility_worker",))
    assert (
        api.get("/v1/me", headers=_bearer(worker, **{"X-Purpose-Of-Use": "appeal"})).status_code
        == 200
    )
    unknown = api.get("/v1/me", headers=_bearer(worker, **{"X-Purpose-Of-Use": "curiosity"}))
    assert (unknown.status_code, unknown.json()["detail"]) == (400, "Unknown purpose of use")
    # A real purpose this role may not claim is a denial, and audited as one.
    other = api.get("/v1/me", headers=_bearer(worker, **{"X-Purpose-Of-Use": "audit_review"}))
    assert other.status_code == 403
    assert _last_event(db_session).purpose is Purpose.AUDIT_REVIEW
    glass = api.get("/v1/me", headers=_bearer(worker, **{"X-Purpose-Of-Use": "break_the_glass"}))
    assert (glass.status_code, glass.json()["detail"]) == (
        400,
        "break-the-glass access needs a reason",
    )


@pytest.mark.parametrize(
    ("roles", "purpose", "fti"),
    [
        (("eligibility_worker",), "eligibility_determination", True),
        (("eligibility_worker",), "appeal", True),
        (("eligibility_worker",), "case_management", False),
        (("supervisor",), "quality_control", False),
        (("assister",), "case_management", False),
        (("auditor",), "audit_review", False),
    ],
)
def test_fti_access_needs_the_permission_and_an_fti_purpose(
    api: TestClient, mint: Callable[..., str], roles: tuple[str, ...], purpose: str, fti: bool
) -> None:
    """Authorization decides FTI access; row-level security then enforces it."""

    def probe(_: Annotated[Principal, Depends(authorize(Permission.PROFILE_READ))]) -> bool:
        return current_context().fti_access

    api.app.add_api_route("/zz-test/fti", probe)  # type: ignore[attr-defined]
    response = api.get(
        "/zz-test/fti", headers=_bearer(mint(roles=roles), **{"X-Purpose-Of-Use": purpose})
    )
    assert response.status_code == 200
    assert response.json() is fti


@pytest.mark.db
def test_access_history_runs_as_the_signed_in_user(
    api: TestClient, mint: Callable[..., str], db_session: Session
) -> None:
    default_audit_log().record(
        AuditAction.REVEAL,
        "person_identifier",
        [uuid.uuid4()],
        subject_person_ids=[PERSON],
        data_classes=["pii"],
        fields=["value"],
    )
    headers = _bearer(
        mint(sub="supervisor-0007", roles=("supervisor",)),
        **{"X-Purpose-Of-Use": "break_the_glass", "X-Access-Reason": "Hearing tomorrow"},
    )
    response = api.get(f"/v1/audit/people/{PERSON}/access-history", headers=headers)
    assert response.status_code == 200
    (shown,) = response.json()["events"]
    assert (shown["action"], shown["actor_id"], shown["fields"]) == (
        "reveal",
        "test-suite",
        ["value"],
    )
    own = _last_event(db_session)
    assert (own.action, own.resource_type, own.subject_person_ids) == (
        AuditAction.READ,
        "audit_event",
        [PERSON],
    )
    assert (own.actor_id, own.purpose, own.reason) == (
        "supervisor-0007",
        Purpose.BREAK_THE_GLASS,
        "Hearing tomorrow",
    )


@pytest.mark.db
def test_an_access_reason_is_kept_only_for_break_the_glass(
    api: TestClient, mint: Callable[..., str], db_session: Session
) -> None:
    token = mint(sub="supervisor-0007", roles=("supervisor",))
    url = f"/v1/audit/people/{PERSON}/access-history"
    ordinary = api.get(url, headers=_bearer(token, **{"X-Access-Reason": "free text"}))
    assert ordinary.status_code == 200
    assert _last_event(db_session).reason is None
    too_long = {"X-Purpose-Of-Use": "break_the_glass", "X-Access-Reason": "x" * 501}
    assert api.get(url, headers=_bearer(token, **too_long)).status_code == 400


# -- settings ------------------------------------------------------------------------------


def _settings(**overrides: Any) -> Settings:
    return Settings(**overrides)  # type: ignore[arg-type]


def test_oidc_settings_fail_closed() -> None:
    with pytest.raises(ValidationError, match="OIDC_ISSUER must be an http"):
        _settings(oidc_issuer="idp.example")
    with pytest.raises(ValidationError, match="OIDC_JWKS_URL must use https in production"):
        _settings(
            environment="production",
            allow_synthetic_identifiers=False,
            oidc_jwks_url="http://keycloak:8080/certs",
        )
    ok = _settings(environment="production", allow_synthetic_identifiers=False, **CONTACTS)
    assert ok.oidc_issuer.startswith("https://") and ok.oidc_audience == AUDIENCE


# -- a second factor, every time (IA-2(1)(2); QA finding S4) -----------------------------------


@pytest.mark.parametrize(
    "amr",
    [None, [], ["pwd"], ["pwd", "kba"], "otp", {"otp": True}, ["OTP"]],
    ids=["none", "empty", "password", "password-and-questions", "not-a-list", "object", "case"],
)
def test_a_token_without_a_second_factor_is_refused(
    verifier: TokenVerifier, mint: Callable[..., str], amr: Any
) -> None:
    with pytest.raises(SecondFactorRequiredError):
        verifier.verify(mint(amr=amr))


@pytest.mark.parametrize("method", sorted(SECOND_FACTORS))
def test_each_second_factor_of_rfc_8176_counts(
    verifier: TokenVerifier, mint: Callable[..., str], method: str
) -> None:
    assert verifier.verify(mint(amr=["pwd", method])).subject == "user-0001"


def test_a_provider_that_names_its_factors_differently(
    key: rsa.RSAPrivateKey, mint: Callable[..., str]
) -> None:
    named = "https://idp.test.invalid/methods/piv"
    v = TokenVerifier(ISSUER, AUDIENCE, lambda _t: key.public_key(), [named])
    assert v.verify(mint(amr=[named])).subject == "user-0001"
    with pytest.raises(SecondFactorRequiredError):
        v.verify(mint(amr=["otp"]))


def test_the_check_cannot_be_switched_off(key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(ValueError, match="second factor"):
        TokenVerifier(ISSUER, AUDIENCE, lambda _t: key.public_key(), [])
    with pytest.raises(ValidationError):
        _settings(oidc_second_factor_methods=[])
    assert set(get_settings().oidc_second_factor_methods) == SECOND_FACTORS


def test_the_api_asks_for_a_second_factor_by_rfc_9470(
    api: TestClient, mint: Callable[..., str]
) -> None:
    refused = api.get("/v1/me", headers=_bearer(mint(amr=["pwd"])))
    assert refused.status_code == 401
    challenge = refused.headers["WWW-Authenticate"]
    assert challenge.startswith('Bearer error="insufficient_user_authentication"')
    assert api.get("/v1/me", headers=_bearer(mint())).status_code == 200
    # Any other bad token is still plain "not authenticated".
    assert api.get("/v1/me", headers=_bearer("x.y.z")).headers["WWW-Authenticate"] == "Bearer"
