"""Liveness and readiness endpoints (no authentication, no data)."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import get_db

router = APIRouter(tags=["health"])
log = get_logger(__name__)


@router.get("/healthz")
def healthz() -> dict[str, str | bool]:
    """``demo_mode``: every page has to say so while this is true."""
    return {"status": "ok", "demo_mode": get_settings().demo_mode}


@router.get("/readyz")
def readyz(db: Annotated[Session, Depends(get_db)]) -> JSONResponse:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        log.warning("readiness_db_unavailable", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "database": "down"},
        )
    return JSONResponse(content={"status": "ok", "database": "up"})
