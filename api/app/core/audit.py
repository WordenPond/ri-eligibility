"""Who is acting, and why: the context every audited read and write needs (#19).

Audited operations fail closed: without an ``AuditContext`` they raise rather than proceed
unrecorded. Authentication (#18) will set the context per request from the signed-in user;
batch jobs and CLIs set a service or system actor explicitly with ``acting_as``.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum

from app.core.config import get_settings


class AuditAction(StrEnum):
    CREATE = "create"
    READ = "read"  # data disclosed in a response
    UPDATE = "update"
    DELETE = "delete"  # retraction: the row is kept, belief in it ends
    SEARCH = "search"
    REVEAL = "reveal"  # decryption of an encrypted field
    EXPORT = "export"
    PRINT = "print"
    LOGIN = "login"
    DISCLOSE = "disclose"  # sent outside the system (e.g. to a federal hub)


class ActorType(StrEnum):
    USER = "user"
    SERVICE = "service"  # another system, authenticated as a client
    SYSTEM = "system"  # this system's own jobs (key rotation, renewals batch)


class Purpose(StrEnum):
    """Purpose of use (after HL7 PurposeOfUse, narrowed to E&E work)."""

    ELIGIBILITY_DETERMINATION = "eligibility_determination"
    CASE_MANAGEMENT = "case_management"
    CLIENT_REQUEST = "client_request"  # the person themself, or their representative
    QUALITY_CONTROL = "quality_control"
    APPEAL = "appeal"
    PROGRAM_INTEGRITY = "program_integrity"
    AUDIT_REVIEW = "audit_review"
    SYSTEM_MAINTENANCE = "system_maintenance"
    BREAK_THE_GLASS = "break_the_glass"  # access outside assignment; reason required
    TESTING = "testing"  # refused in production


class Outcome(StrEnum):
    SUCCESS = "success"
    DENIED = "denied"
    ERROR = "error"


class AuditContextError(RuntimeError):
    """An audited operation ran without a valid audit context."""


@dataclass(frozen=True)
class AuditContext:
    actor_id: str
    actor_type: ActorType
    purpose: Purpose
    reason: str | None = None
    on_behalf_of: str | None = None

    def __post_init__(self) -> None:
        if not self.actor_id.strip():
            raise AuditContextError("an audit context needs an actor")
        if self.purpose is Purpose.BREAK_THE_GLASS and not (self.reason or "").strip():
            raise AuditContextError("break-the-glass access needs a reason")
        if self.purpose is Purpose.TESTING and get_settings().is_production:
            raise AuditContextError("the testing purpose is not allowed in production")


@dataclass(frozen=True)
class RequestInfo:
    request_id: str | None = None
    client_ip: str | None = None


_context: ContextVar[AuditContext | None] = ContextVar("audit_context", default=None)
_request: ContextVar[RequestInfo] = ContextVar("audit_request", default=RequestInfo())  # noqa: B039


def current_context() -> AuditContext:
    ctx = _context.get()
    if ctx is None:
        raise AuditContextError("no audit context: set one with acting_as() before this call")
    return ctx


def current_request() -> RequestInfo:
    return _request.get()


@contextmanager
def acting_as(ctx: AuditContext) -> Iterator[AuditContext]:
    """Run a block as ``ctx``; the previous context is restored afterwards."""
    token = _context.set(ctx)
    try:
        yield ctx
    finally:
        _context.reset(token)


def bind_context(ctx: AuditContext) -> None:
    """Set the context for the rest of the current request (called by authorization)."""
    _context.set(ctx)


def set_request(info: RequestInfo) -> None:
    """Bind request metadata (called by the request middleware)."""
    _request.set(info)
