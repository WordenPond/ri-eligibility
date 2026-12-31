"""HTTP middleware: request IDs and security headers."""

import ipaddress
import uuid
from collections.abc import Awaitable, Callable

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.audit import RequestInfo, set_request
from app.core.logging import get_logger

log = get_logger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

# Swagger UI (served only outside production) loads assets from jsDelivr and boots from an
# inline script, so its pages get a narrowly widened policy. Every other response keeps
# the locked-down default above.
DOCS_CSP = (
    "default-src 'none'; "
    "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "connect-src 'self'; "
    "frame-ancestors 'none'"
)
DOCS_PATH_SUFFIXES = ("/docs", "/docs/oauth2-redirect")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request ID, logs request metadata (never bodies), adds security headers."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _is_uuid(incoming) else str(uuid.uuid4())
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        set_request(RequestInfo(request_id=request_id, client_ip=_client_ip(request)))
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if request.url.path.endswith(DOCS_PATH_SUFFIXES):
            response.headers.setdefault("Content-Security-Policy", DOCS_CSP)
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        log.info(
            "http_request",
            method=request.method,
            path=_route_of(request),
            status_code=response.status_code,
        )
        return response


def _route_of(request: Request) -> str:
    """The matched route's template, never the concrete path: a path can carry a capability, such
    as the random key of an application draft, which anyone who reads the log could then use."""
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    return template if isinstance(template, str) else "unmatched"


def _client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None  # e.g. the test client's "testclient"


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True
