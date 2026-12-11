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
    }
)

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture
def client() -> TestClient:
    get_settings.cache_clear()
    return TestClient(create_app())
