import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_settings_fail_closed_without_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_secret_key_minimum_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "too-short")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def _valid_env(monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    monkeypatch.setenv("PII_KEYS", '{"a":"' + base64.b64encode(b"a" * 32).decode() + '"}')
    monkeypatch.setenv("PII_ACTIVE_KEY_ID", "a")
    monkeypatch.setenv("BLIND_INDEX_KEY", base64.b64encode(b"b" * 32).decode())


def test_valid_key_settings_load(monkeypatch: pytest.MonkeyPatch) -> None:
    _valid_env(monkeypatch)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.pii_active_key_id == "a"
    assert s.pii_keys["a"].get_secret_value().startswith("YWFh")
    assert "YWFh" not in repr(s)  # secrets never appear in reprs or logs


@pytest.mark.parametrize(
    ("var", "value", "message"),
    [
        ("PII_KEYS", "{}", "at least one PII key"),
        ("PII_KEYS", '{"a":"not base64!"}', "base64"),
        ("PII_KEYS", '{"a":"YWJj"}', "32 bytes"),
        ("PII_KEYS", '{"a:b":"' + "YQ" * 21 + 'YQ=="}', "contain no ':'"),
        ("PII_ACTIVE_KEY_ID", "missing", "must name a key"),
        ("BLIND_INDEX_KEY", "YWJj", "32 bytes"),
    ],
)
def test_bad_key_settings_fail_closed(
    monkeypatch: pytest.MonkeyPatch, var: str, value: str, message: str
) -> None:
    _valid_env(monkeypatch)
    monkeypatch.setenv(var, value)
    with pytest.raises(ValidationError, match=message):
        Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize("var", ["PII_KEYS", "PII_ACTIVE_KEY_ID", "BLIND_INDEX_KEY"])
def test_key_settings_are_required(monkeypatch: pytest.MonkeyPatch, var: str) -> None:
    _valid_env(monkeypatch)
    monkeypatch.delenv(var)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_production_refuses_synthetic_identifiers(monkeypatch: pytest.MonkeyPatch) -> None:
    _valid_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "true")
    with pytest.raises(ValidationError, match="must be false in production"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "false")
    assert Settings(_env_file=None).is_production  # type: ignore[call-arg]
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "true")
    assert Settings(_env_file=None).allow_synthetic_identifiers  # type: ignore[call-arg]
