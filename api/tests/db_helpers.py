"""Types shared by database fixtures (see conftest.py)."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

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


def verify_all(session: "Session") -> None:
    """Record every fact on record as verified, as a worker would with the proof, and commit.
    For tests whose people are only theirs."""
    from sqlalchemy import func, select

    from app.db.temporal import EvidenceBase, VerificationStatus
    from app.services.evidence import EvidenceRepository, Provenance

    def models(base: type) -> list["Any"]:
        found: list[Any] = []
        subclasses: list[type] = base.__subclasses__()
        for sub in subclasses:
            # The app's own tables, not scratch ones other tests define.
            if getattr(sub, "__table__", None) is not None and sub.__module__.startswith("app."):
                found.append(sub)
            found.extend(models(sub))
        return found

    for model in models(EvidenceBase):
        rows = session.scalars(
            select(model).where(
                func.upper_inf(model.recorded_period),
                model.verification_status != VerificationStatus.VERIFIED,
            )
        ).all()
        for row in rows:
            proof = Provenance(source=row.source, verification_status=VerificationStatus.VERIFIED)
            EvidenceRepository(session, model).correct(row.fact_id, proof)
    session.commit()
