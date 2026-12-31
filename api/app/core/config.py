"""Application settings.

Settings are read from environment variables (or a local ``.env`` file in development).
Required settings have no defaults so the app fails closed when they are missing.
"""

import base64
from enum import StrEnum
from functools import lru_cache
from typing import Self

from pydantic import Field, PostgresDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The authentication methods of RFC 8176 that are a factor beyond a password: a one-time code
# (otp), a hardware or software key such as a passkey (hwk, swk), a smart card such as PIV (sc),
# or the provider's own "more than one factor" (mfa). IA-2(1)(2).
SECOND_FACTORS = frozenset({"hwk", "mfa", "otp", "sc", "swk"})

KEY_BYTES = 32


def decode_key(encoded: str) -> bytes:
    """Decode a base64 key and check it is exactly 256 bits."""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("key must be base64") from exc
    if len(raw) != KEY_BYTES:
        raise ValueError(f"key must be {KEY_BYTES} bytes, got {len(raw)}")
    return raw


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Environment = Environment.DEVELOPMENT
    # The API connects as a least-privilege role (app.db.privileges). Migrations and deploy steps
    # (fact registry sync, login role setup) connect as the schema owner. In production they must
    # be different roles; elsewhere MIGRATION_DATABASE_URL defaults to DATABASE_URL.
    database_url: PostgresDsn
    migration_database_url: PostgresDsn | None = None
    # Connections each API process may hold (docs/architecture/database-roles.md#connections):
    # for requests, at most db_pool_size + db_max_overflow at once, and for the audit log its own
    # audit_pool_size. A request waits db_pool_timeout_seconds for one, then fails.
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout_seconds: float = Field(default=30, gt=0)
    audit_pool_size: int = Field(default=5, ge=1)
    secret_key: SecretStr = Field(min_length=32)
    cors_origins: list[str] = Field(default_factory=list)
    # The git commit this build runs, recorded with every determination (deploy sets it).
    release_ref: str | None = Field(default=None, max_length=64)
    log_level: str = "INFO"
    log_json: bool = True

    # Field-level encryption for high-risk identifiers (see app.core.crypto).
    # PII_KEYS is a JSON object of key id -> base64 256-bit key; PII_ACTIVE_KEY_ID encrypts new
    # values; older ids stay for decryption until rotated out. BLIND_INDEX_KEY is separate.
    pii_keys: dict[str, SecretStr]
    pii_active_key_id: str
    blind_index_key: SecretStr

    # Synthetic identifiers (e.g. 9xx-01..49 SSNs) are only accepted outside production, so
    # synthetic test data can never be loaded into a real deployment.
    allow_synthetic_identifiers: bool = False

    # DEMO MODE (#136): decide with policy figures that no person has reviewed. Every decision and
    # notice made with one is labeled, and none of them makes anyone eligible. See
    # docs/architecture/demo-mode.md.
    demo_mode: bool = False

    # The PolicyEngine-US oracle (#26, docs/architecture/policyengine-oracle.md): a second
    # calculator, run unmodified in its own container, that the golden cases are compared with.
    # Off unless turned on, and never in production: ADR 0006 waits on a legal opinion (#58).
    policyengine_oracle: bool = False
    policyengine_url: str = "http://policyengine:8080"

    # A code that links a sign-in to a person (#20, docs/architecture/account-links.md): how many
    # days it can be used, and how many wrong codes one sign-in may try in a day. Security
    # settings, not policy; a deployment sets its own.
    account_link_code_days: int = 14
    account_link_tries_per_day: int = 5
    # How many applications one sign-in may file online in a day (apply-online.md): enough for
    # anyone applying, and a limit on learning from many filings whose numbers are on record. A
    # security setting, not policy.
    online_filings_per_day: int = Field(default=3, ge=1)

    # A Social Security number given as an answer is compared with every record, and a refusal
    # shows that it is on someone's (docs/architecture/snap-answers.md#how-many-numbers). So one
    # user may give at most this many in any window of this many minutes (AC-7, SI-10).
    ssn_answer_limit: int = Field(default=20, ge=1)
    ssn_answer_window_minutes: int = Field(default=60, ge=1)

    # OpenID Connect (see app.core.auth). The issuer must match tokens' ``iss`` exactly; the
    # JWKS URL may be an internal address for the same provider (e.g. inside Docker).
    oidc_issuer: str
    oidc_jwks_url: str
    oidc_audience: str = "ri-eligibility-api"
    # Which ``amr`` values in a token show a second factor (RFC 8176). Every request needs one
    # (IA-2(1)(2)); a provider that names them differently is configured here, never switched
    # off: an empty list is refused.
    oidc_second_factor_methods: list[str] = Field(
        default_factory=lambda: sorted(SECOND_FACTORS), min_length=1
    )

    # Whom a notice says to call (see app.services.notices). These are made up, so that a notice
    # from a test system never sends anyone to a real office. Production has to name the real ones.
    notice_office_phone: str = Field(default="401-555-0100", min_length=1)
    notice_legal_aid_name: str = Field(default="Example Legal Aid (fictional)", min_length=1)
    notice_legal_aid_phone: str = Field(default="401-555-0101", min_length=1)
    # Where applications are taken, for the notice of expiration (7 CFR 273.14(b)(1)(ii)(F)).
    notice_office_address: str = Field(
        default="1 Example Way, Providence, RI 02900 (fictional)", min_length=1
    )
    # Whom to tell if one can't come to a hearing (7 CFR 273.15(l)(1)), and where to ask for the
    # case file or for a withdrawn hearing back.
    notice_hearing_office_name: str = Field(
        default="Example Hearing Office (fictional)", min_length=1
    )
    notice_hearing_office_phone: str = Field(default="401-555-0102", min_length=1)
    notice_hearing_office_address: str = Field(
        default="2 Example Way, Providence, RI 02900 (fictional)", min_length=1
    )

    @field_validator("pii_keys")
    @classmethod
    def _keys_are_256_bit(cls, v: dict[str, SecretStr]) -> dict[str, SecretStr]:
        if not v:
            raise ValueError("at least one PII key is required")
        for key_id, key in v.items():
            if not key_id or ":" in key_id:
                raise ValueError("key ids must be non-empty and contain no ':'")
            decode_key(key.get_secret_value())
        return v

    @field_validator("cors_origins")
    @classmethod
    def _origins_are_named(cls, v: list[str]) -> list[str]:
        # Each origin allowed to call the API is named: a wildcard would let any site do so.
        if any("*" in origin for origin in v):
            raise ValueError("CORS_ORIGINS must name each origin; a wildcard is not allowed")
        return v

    @field_validator("blind_index_key")
    @classmethod
    def _index_key_is_256_bit(cls, v: SecretStr) -> SecretStr:
        decode_key(v.get_secret_value())
        return v

    @model_validator(mode="after")
    def _check_key_ring_and_environment(self) -> Self:
        if self.pii_active_key_id not in self.pii_keys:
            raise ValueError("PII_ACTIVE_KEY_ID must name a key in PII_KEYS")
        if self.is_production and self.allow_synthetic_identifiers:
            raise ValueError("ALLOW_SYNTHETIC_IDENTIFIERS must be false in production")
        if self.is_production and self.policyengine_oracle:
            raise ValueError("POLICYENGINE_ORACLE must be false in production: it is a test tool")
        if self.is_production and self.demo_mode:
            raise ValueError(
                "DEMO_MODE must be false in production: it decides with figures nobody has reviewed"
            )
        for name in ("oidc_issuer", "oidc_jwks_url"):
            url = getattr(self, name)
            if not url.startswith(("https://", "http://")):
                raise ValueError(f"{name.upper()} must be an http(s) URL")
            if self.is_production and not url.startswith("https://"):
                raise ValueError(f"{name.upper()} must use https in production")
        contacts = {
            "notice_office_phone",
            "notice_office_address",
            "notice_legal_aid_name",
            "notice_legal_aid_phone",
            "notice_hearing_office_name",
            "notice_hearing_office_phone",
            "notice_hearing_office_address",
        }
        if self.is_production and not contacts <= self.model_fields_set:
            missing = ", ".join(sorted(contacts - self.model_fields_set)).upper()
            raise ValueError(f"{missing} must be set in production: the ones built in are made up")
        if self.is_production and (
            self.migration_database_url is None
            or self.migration_database_url.hosts()[0]["username"]
            == self.database_url.hosts()[0]["username"]
        ):
            raise ValueError(
                "in production the API must not connect as the schema owner: set "
                "MIGRATION_DATABASE_URL to the owner and DATABASE_URL to the API's role"
            )
        return self

    @property
    def owner_database_url(self) -> PostgresDsn:
        return self.migration_database_url or self.database_url

    @property
    def db_connections_per_process(self) -> int:
        """The most connections one API process holds: requests, audit log, and one for
        ``/readyz`` (docs/architecture/scaling.md#connections)."""
        return self.db_pool_size + self.db_max_overflow + self.audit_pool_size + 1

    @property
    def is_production(self) -> bool:
        return self.environment is Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
