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


# Whom a notice names. Production has to say it.
CONTACTS = dict.fromkeys(
    (
        "notice_office_phone",
        "notice_office_address",
        "notice_legal_aid_name",
        "notice_legal_aid_phone",
        "notice_hearing_office_name",
        "notice_hearing_office_phone",
        "notice_hearing_office_address",
    ),
    "from the deployment",
)


def _production(monkeypatch: pytest.MonkeyPatch) -> None:
    _valid_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "false")
    for name, value in CONTACTS.items():
        monkeypatch.setenv(name.upper(), value)


@pytest.mark.parametrize("var", ["PII_KEYS", "PII_ACTIVE_KEY_ID", "BLIND_INDEX_KEY"])
def test_key_settings_are_required(monkeypatch: pytest.MonkeyPatch, var: str) -> None:
    _valid_env(monkeypatch)
    monkeypatch.delenv(var)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_production_refuses_synthetic_identifiers(monkeypatch: pytest.MonkeyPatch) -> None:
    _production(monkeypatch)
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "true")
    with pytest.raises(ValidationError, match="must be false in production"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "false")
    assert Settings(_env_file=None).is_production  # type: ignore[call-arg]
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("ALLOW_SYNTHETIC_IDENTIFIERS", "true")
    assert Settings(_env_file=None).allow_synthetic_identifiers  # type: ignore[call-arg]


def test_demo_mode_has_to_be_turned_on_and_never_runs_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _production(monkeypatch)
    monkeypatch.delenv("DEMO_MODE")
    assert Settings(_env_file=None).demo_mode is False  # type: ignore[call-arg]
    monkeypatch.setenv("DEMO_MODE", "true")
    with pytest.raises(ValidationError, match="DEMO_MODE must be false in production"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("ENVIRONMENT", "staging")
    assert Settings(_env_file=None).demo_mode  # type: ignore[call-arg]


def test_the_policyengine_oracle_has_to_be_turned_on_and_never_runs_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _production(monkeypatch)
    assert Settings(_env_file=None).policyengine_oracle is False  # type: ignore[call-arg]
    monkeypatch.setenv("POLICYENGINE_ORACLE", "true")
    with pytest.raises(ValidationError, match="POLICYENGINE_ORACLE must be false in production"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("ENVIRONMENT", "staging")
    assert Settings(_env_file=None).policyengine_oracle  # type: ignore[call-arg]


def test_production_api_must_not_connect_as_the_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    _production(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://rie_api:a@db:5432/rie")
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="must not connect as the schema owner"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("MIGRATION_DATABASE_URL", "postgresql://rie_api:b@db:5432/rie")
    with pytest.raises(ValidationError, match="must not connect as the schema owner"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("MIGRATION_DATABASE_URL", "postgresql://rie:b@db:5432/rie")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.owner_database_url.hosts()[0]["username"] == "rie"
    assert s.database_url.hosts()[0]["username"] == "rie_api"


@pytest.mark.parametrize("name", CONTACTS)
def test_production_has_to_say_whom_a_notice_names(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Elsewhere a notice names an office and a legal aid that do not exist."""
    var = name.upper()
    _production(monkeypatch)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert getattr(s, name) == "from the deployment"
    monkeypatch.setenv(var, "")
    with pytest.raises(ValidationError, match="at least 1 character"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.delenv(var)
    with pytest.raises(ValidationError, match=f"{var}.* must be set in production"):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("ENVIRONMENT", "development")
    made_up = getattr(Settings(_env_file=None), name)  # type: ignore[call-arg]
    assert "fictional" in made_up or made_up.startswith("401-555-01")


def test_owner_url_defaults_to_the_api_url_outside_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _valid_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("DATABASE_URL", "postgresql://rie:a@db:5432/rie")
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.owner_database_url == s.database_url
