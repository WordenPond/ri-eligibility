import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "postgresql://rie:rie_local_dev@localhost:5432/rie_test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-used-anywhere-real-0123456789")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("LOG_JSON", "true")

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture
def client() -> TestClient:
    get_settings.cache_clear()
    return TestClient(create_app())
