"""Types shared by database fixtures (see conftest.py)."""

from collections.abc import Callable

from app.facts.registry import FactTypeRegistry
from app.services.facts import SyncResult

# conftest's register_facts fixture: registers fact types as the owner, committed.
RegisterFacts = Callable[[FactTypeRegistry], SyncResult]


def owner_url() -> str:
    """SQLAlchemy URL of the schema owner (for tests that create scratch tables)."""
    from app.core.config import get_settings

    return str(get_settings().owner_database_url).replace(
        "postgresql://", "postgresql+psycopg://", 1
    )
