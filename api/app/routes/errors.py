"""Error responses and logs that never carry a submitted or stored value.

FastAPI's default 422 body repeats the rejected input (for a missing field, the whole object
around it), and a database error's message can quote stored values. Both may be personal data,
so clients get only where and what is wrong, and logs get only the kind of failure.
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from app.core.logging import get_logger

log = get_logger(__name__)


async def invalid_request(_: Request, exc: Exception) -> JSONResponse:
    """The standard ``{"detail": [{"type", "loc", "msg"}]}``, without ``input`` and ``ctx``."""
    assert isinstance(exc, RequestValidationError)  # noqa: S101 (registered for it only)
    detail = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


async def database_error(_: Request, exc: Exception) -> JSONResponse:
    original = exc.orig if isinstance(exc, DBAPIError) else None
    log.error(
        "database_error",
        error=type(exc).__name__,
        sqlstate=getattr(original, "sqlstate", None),
        constraint=getattr(getattr(original, "diag", None), "constraint_name", None),
    )
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(SQLAlchemyError, database_error)
