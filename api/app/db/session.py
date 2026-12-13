"""Database engine and session management."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db import context as _context  # noqa: F401  (installs the RLS context hook)


def _psycopg(url: object) -> str:
    return str(url).replace("postgresql://", "postgresql+psycopg://", 1)


def _engine(url: object) -> Engine:
    # hide_parameters keeps bound values (names, amounts) out of database error messages.
    return create_engine(_psycopg(url), pool_pre_ping=True, hide_parameters=True)


@lru_cache
def get_engine() -> Engine:
    """The API's engine: the least-privilege role (see app.db.privileges)."""
    return _engine(get_settings().database_url)


@lru_cache
def get_owner_engine() -> Engine:
    """The schema owner's engine, for migrations and deploy steps only; never for requests."""
    return _engine(get_settings().owner_database_url)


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
