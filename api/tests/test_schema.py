"""The migrated schema matches the ORM models (catches migrations drifting from models)."""

import re
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.config import get_settings
from app.db.base import Base

pytestmark = pytest.mark.db


AUDIT_PARTITION = re.compile(r"^audit_event_y\d{4}m\d{2}$")


def _include(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    if type_ == "table" and name is not None and name.startswith("zz_test_"):
        return False  # test-only tables
    # Monthly audit partitions (and their copies of the parent's indexes) are made at runtime.
    if type_ == "table" and name is not None and AUDIT_PARTITION.match(name):
        return False
    if type_ == "index" and AUDIT_PARTITION.match(obj.table.name):
        return False
    # GiST indexes on valid_period come from bitemporal_ddl(), not the models.
    return not (type_ == "index" and name is not None and name.endswith("_valid_period"))


def test_models_match_migrations() -> None:
    url = str(get_settings().database_url).replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(
                conn, opts={"compare_type": True, "include_object": _include}
            )
            diff = compare_metadata(ctx, Base.metadata)
    finally:
        engine.dispose()
    assert diff == []
