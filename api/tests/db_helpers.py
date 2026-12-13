"""Types shared by database fixtures (see conftest.py)."""

from collections.abc import Callable
from contextlib import AbstractContextManager

from app.core.audit import AuditContext
from app.facts.registry import FactTypeRegistry
from app.services.facts import SyncResult

# conftest's register_facts fixture: registers fact types as the owner, committed.
RegisterFacts = Callable[[FactTypeRegistry], SyncResult]
# conftest's demo_mode fixture: switches DEMO MODE on or off.
DemoMode = Callable[[bool], None]


def owner_url() -> str:
    """SQLAlchemy URL of the schema owner (for tests that create scratch tables)."""
    from app.core.config import get_settings

    return str(get_settings().owner_database_url).replace(
        "postgresql://", "postgresql+psycopg://", 1
    )


def fti_access() -> AbstractContextManager[AuditContext]:
    """Act as the test actor with federal tax information access (for IRS-sourced evidence)."""
    from app.core.audit import ActorType, Purpose, acting_as

    return acting_as(AuditContext("test-suite", ActorType.SYSTEM, Purpose.TESTING, fti_access=True))
