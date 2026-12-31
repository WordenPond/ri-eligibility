"""Every sign-in to the local realm needs a second factor (QA finding S4, decided 2026-12-22):
a passkey or an authenticator code, for every role; whoever has neither sets one up first.
docs/architecture/authentication.md#local-identity-provider. Also scripts/totp.py, which
the smoke and browser checks sign in with, against RFC 6238's test vectors.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
REALM = json.loads((ROOT / "keycloak" / "ri-eligibility-realm.json").read_text())


def _module(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


totp = _module("totp")


def _flow(alias: str) -> list[dict[str, Any]]:
    (found,) = [f for f in REALM["authenticationFlows"] if f["alias"] == alias]
    return sorted(found["authenticationExecutions"], key=lambda e: e["priority"])


def _steps(alias: str) -> list[tuple[str, str]]:
    return [
        (e.get("flowAlias") or e["authenticator"], e["requirement"])
        for e in _flow(alias)
    ]


def test_signing_in_takes_a_password_and_then_a_second_factor() -> None:
    assert _steps(REALM["browserFlow"]) == [
        ("auth-cookie", "ALTERNATIVE"),
        ("password and second factor", "ALTERNATIVE"),
    ]
    assert _steps("password and second factor") == [
        ("auth-username-password-form", "REQUIRED"),
        ("second factor", "REQUIRED"),
    ]
    assert _steps("second factor") == [
        ("use a second factor", "CONDITIONAL"),
        ("set up a second factor", "CONDITIONAL"),
    ]
    # Someone with a passkey or an authenticator uses one of them.
    assert _steps("use a second factor") == [
        ("conditional-user-configured", "REQUIRED"),
        ("webauthn-authenticator", "ALTERNATIVE"),
        ("auth-otp-form", "ALTERNATIVE"),
    ]
    # Someone with neither can't skip it: a required code makes them set one up first.
    assert _steps("set up a second factor") == [
        ("conditional-sub-flow-executed", "REQUIRED"),
        ("auth-otp-form", "REQUIRED"),
    ]
    alias = _flow("set up a second factor")[0]["authenticatorConfig"]
    (config,) = [
        c["config"] for c in REALM["authenticatorConfig"] if c["alias"] == alias
    ]
    assert config == {
        "flow_to_check": "use a second factor",
        "check_result": "not-executed",
    }


def test_no_way_round_it() -> None:
    """No other flow is in use, and no client may sign in with a password alone."""
    assert REALM.get("directGrantFlow") in (None, "direct grant")
    for client in REALM["clients"]:
        assert client.get("directAccessGrantsEnabled") is False, client["clientId"]
        assert not client.get("authenticationFlowBindingOverrides"), client["clientId"]
    assert {
        e.get("authenticator")
        for f in REALM["authenticationFlows"]
        for e in f["authenticationExecutions"]
    }.isdisjoint({"identity-provider-redirector", "auth-spnego"})


def test_a_code_is_good_once() -> None:
    assert (REALM["otpPolicyType"], REALM["otpPolicyAlgorithm"]) == ("totp", "HmacSHA1")
    assert (REALM["otpPolicyDigits"], REALM["otpPolicyPeriod"]) == (
        totp.DIGITS,
        totp.PERIOD,
    )
    assert REALM["otpPolicyCodeReusable"] is False


def test_every_test_user_has_an_authenticator_and_no_secret_is_in_the_file() -> None:
    for user in REALM["users"]:
        (otp,) = [c for c in user["credentials"] if c["type"] == "otp"]
        assert json.loads(otp["secretData"]) == {"value": "${RIE_TEST_OTP_SECRET}"}
        assert json.loads(otp["credentialData"])["algorithm"] == "HmacSHA1"
        (password,) = [c for c in user["credentials"] if c["type"] == "password"]
        assert password["value"] == "${RIE_TEST_USER_PASSWORD}"


@pytest.mark.parametrize(
    ("at", "expected"),
    # RFC 6238 appendix B, SHA-1, last six of the eight digits it lists.
    [
        (59, "287082"),
        (1111111109, "081804"),
        (1234567890, "005924"),
        (20000000000, "353130"),
    ],
)
def test_codes_are_rfc_6238(at: int, expected: str) -> None:
    assert totp.code("12345678901234567890", totp.step(at)) == expected


def test_an_app_gets_the_secret_in_base32() -> None:
    assert (
        totp.uri("12345678901234567890", "worker1")
        == (
            "otpauth://totp/ri-eligibility:worker1"
            "?secret=GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # gitleaks:allow (RFC 6238's test key)
            "&issuer=ri-eligibility&digits=6&period=30"
        )
    )


def test_the_secret_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RIE_TEST_OTP_SECRET", raising=False)
    monkeypatch.delenv("DEPLOY_TEST_OTP_SECRET", raising=False)
    with pytest.raises(SystemExit, match="set RIE_TEST_OTP_SECRET"):
        totp.secret_from_env()
    monkeypatch.setenv("DEPLOY_TEST_OTP_SECRET", "deploy")
    assert totp.secret_from_env() == "deploy"
    monkeypatch.setenv("RIE_TEST_OTP_SECRET", "dev")
    assert totp.secret_from_env() == "dev"


def test_tokens_say_how_the_user_signed_in() -> None:
    """The API refuses a token whose ``amr`` names no second factor (RFC 9470), so the web
    client's tokens carry it, and each step names its method (RFC 8176)."""
    (client,) = [c for c in REALM["clients"] if c["clientId"] == "ri-eligibility-web"]
    (amr,) = [
        m for m in client["protocolMappers"] if m["protocolMapper"] == "oidc-amr-mapper"
    ]
    assert (
        amr["config"]["access.token.claim"] == amr["config"]["id.token.claim"] == "true"
    )
    configs = {c["alias"]: c["config"] for c in REALM["authenticatorConfig"]}

    def method(flow: str, authenticator: str) -> str:
        (step,) = [e for e in _flow(flow) if e.get("authenticator") == authenticator]
        return str(configs[step["authenticatorConfig"]]["default.reference.value"])

    assert method("password and second factor", "auth-username-password-form") == "pwd"
    assert method("use a second factor", "webauthn-authenticator") == "hwk"
    assert method("use a second factor", "auth-otp-form") == "otp"


def test_the_methods_last_as_long_as_the_session() -> None:
    """Keycloak leaves a method out of a token once it is older than this, and counts from 0
    when it isn't set: a token issued a second after the code, and every refreshed one, then
    names no second factor and the API refuses it (#290)."""
    named = [
        c["config"]
        for c in REALM["authenticatorConfig"]
        if "default.reference.value" in c["config"]
    ]
    assert len(named) == 3
    assert {c["default.reference.maxAge"] for c in named} == {
        str(REALM["ssoSessionMaxLifespan"])
    }
