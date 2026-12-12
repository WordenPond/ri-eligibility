import json
import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "postgresql://rie:rie_local_dev@localhost:5432/rie_test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-anywhere-real-0123456789")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("LOG_JSON", "true")
# Test-only, deliberately non-secret keys (base64 of readable 32-byte strings). Two keys so
# rotation can be tested: "t-old" still decrypts, "t2" encrypts.
os.environ.update(
    {
        "PII_KEYS": json.dumps(
            {
                "t-old": "dGVzdC1vbmx5LW9sZC1rZXktbm90LXNlY3JldC0wMDE=",  # gitleaks:allow
                "t2": "dGVzdC1vbmx5LXBpaS1rZXktbm90LXNlY3JldC0wMDI=",  # gitleaks:allow
            }
        ),
        "PII_ACTIVE_KEY_ID": "t2",
        "BLIND_INDEX_KEY": "dGVzdC1vbmx5LWJsaW5kLWluZGV4LW5vdC1zZWNyZXQ=",  # gitleaks:allow
        "ALLOW_SYNTHETIC_IDENTIFIERS": "true",
        # Tests verify tokens with their own key (tests/auth_helpers.py); these URLs are never
        # fetched.
        "OIDC_ISSUER": "https://idp.test.invalid/realms/ri-eligibility",
        "OIDC_JWKS_URL": "https://idp.test.invalid/realms/ri-eligibility/certs",
    }
)

from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (register every model for db_session cleanup)
from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.db.base import Base
from app.main import create_app


@pytest.fixture(autouse=True)
def audit_actor() -> Iterator[AuditContext]:
    """Audited operations fail closed, so tests act as a clearly-labeled test actor."""
    with acting_as(AuditContext("test-suite", ActorType.SYSTEM, Purpose.TESTING)) as ctx:
        yield ctx


@pytest.fixture
def client() -> TestClient:
    get_settings.cache_clear()
    return TestClient(create_app())


@pytest.fixture
def db_session() -> Iterator[Session]:
    """A session on the migrated test database. Tests commit freely (evidence needs distinct
    transaction times); afterwards every model table is purged."""
    url = str(get_settings().database_url).replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    tables = ", ".join(
        t.name for t in Base.metadata.sorted_tables if not t.name.startswith("zz_test_")
    )
    try:
        with Session(engine, expire_on_commit=False) as s:
            yield s
            s.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL rie.allow_purge = 'on'"))
            conn.execute(text(f"TRUNCATE {tables}"))
        engine.dispose()
