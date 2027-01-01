"""Liveness and readiness endpoints (no authentication, no data).

Requests that wait for a database connection hold the worker threads too. Neither check may wait
for either, or whatever runs the containers takes a busy copy for a dead one and stops it (#411,
docs/architecture/scaling.md)."""

from typing import Annotated

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_readiness_engine

router = APIRouter(tags=["health"])
log = get_logger(__name__)


# Its own thread, for its own connection: one check at a time in each process.
_checking = anyio.CapacityLimiter(1)


async def readiness_engine() -> Engine:
    """Async, so that finding it takes no worker thread."""
    return get_readiness_engine()


def _ask(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@router.get("/healthz")
async def healthz() -> dict[str, str | bool]:
    """Whether the process answers; never asks the database. ``demo_mode``: every page has to say
    so while this is true."""
    return {"status": "ok", "demo_mode": get_settings().demo_mode}


@router.get("/readyz")
async def readyz(engine: Annotated[Engine, Depends(readiness_engine)]) -> JSONResponse:
    """Whether the database answers. A copy that is only busy is still ready."""
    try:
        await anyio.to_thread.run_sync(_ask, engine, limiter=_checking)
    except SQLAlchemyError:
        log.warning("readiness_db_unavailable", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "database": "down"},
        )
    return JSONResponse(content={"status": "ok", "database": "up"})
