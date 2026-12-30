"""Database engine and session management."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db import context as _context  # noqa: F401  (installs the RLS context hook)


def _psycopg(url: object) -> str:
    return str(url).replace("postgresql://", "postgresql+psycopg://", 1)


def _engine(url: object, *, pool_size: int, max_overflow: int) -> Engine:
    # hide_parameters keeps bound values (names, amounts) out of database error messages.
    return create_engine(
        _psycopg(url),
        pool_pre_ping=True,
        hide_parameters=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=get_settings().db_pool_timeout_seconds,
    )


@lru_cache
def get_engine() -> Engine:
    """The API's engine: the least-privilege role (see app.db.privileges)."""
    s = get_settings()
    return _engine(s.database_url, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow)


@lru_cache
def get_audit_engine() -> Engine:
    """The audit log's own connections, as the same role. An event is written while its request
    still holds a connection. From one pool, enough requests at once would hold every connection
    while each waited for a second, and all would fail. Whoever holds one of these never waits
    for another connection, so they always come free."""
    s = get_settings()
    return _engine(s.database_url, pool_size=s.audit_pool_size, max_overflow=0)


@lru_cache
def get_owner_engine() -> Engine:
    """The schema owner's engine, for migrations and deploy steps only; never for requests."""
    s = get_settings()
    return _engine(s.owner_database_url, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow)


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a session that is always closed."""
    session = _session_factory()()
    try:
        yield session
    finally:
        session.close()
