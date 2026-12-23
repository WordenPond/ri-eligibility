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
    # Totals for running the programs and for federal reports (ADR 0012): 42 CFR 431.302;
    # 7 CFR 272.1(c)(1). Never with federal tax information.
    REPORTING = "reporting"
    SYSTEM_MAINTENANCE = "system_maintenance"
    BREAK_THE_GLASS = "break_the_glass"  # access outside assignment; reason required
    TESTING = "testing"  # refused in production


# Purposes for which federal tax information may be used. IRC 6103(l)(7) and (l)(21) disclose
# return information to state agencies to determine eligibility for, or the correct amount of,
# benefits; an appeal re-determines eligibility. [design choice; confirm against IRS Pub 1075 and
# the State's safeguard agreement, which may allow others such as quality control]
FTI_PURPOSES = frozenset({Purpose.ELIGIBILITY_DETERMINATION, Purpose.APPEAL})


class RecordScope(StrEnum):
    """Whose records an actor may see, enforced by row-level security (#20,
    docs/architecture/record-scope.md). An actor may hold several; none means nobody's."""

    ALL = "all"  # every record: staff, auditors, this system's own jobs
    FILED = "filed"  # the people on applications the actor filed, and what they created
    OWN = "own"  # the person their sign-in is linked to, or acts for (account_link)


EVERYONE = frozenset({RecordScope.ALL})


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
    # May this actor read federal tax information (the fti schema)? Granted by authorization
    # for permitted roles and purposes; enforced by row-level security in the database.
    fti_access: bool = False
    # Whose records it may see. Users get theirs from their roles (app.core.auth.ROLE_SCOPES).
    scope: frozenset[RecordScope] = EVERYONE

    def __post_init__(self) -> None:
        if not self.actor_id.strip():
            raise AuditContextError("an audit context needs an actor")
        if self.purpose is Purpose.BREAK_THE_GLASS and not (self.reason or "").strip():
            raise AuditContextError("break-the-glass access needs a reason")
        if self.purpose is Purpose.TESTING and get_settings().is_production:
            raise AuditContextError("the testing purpose is not allowed in production")
        # TESTING is refused in production (above), so tests may exercise FTI paths.
        allowed = FTI_PURPOSES | {Purpose.TESTING}
        if self.fti_access and self.purpose not in allowed:
            raise AuditContextError("federal tax information is not available for this purpose")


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


def context_or_none() -> AuditContext | None:
    """The current context, or None (for the database session hook, which must not raise)."""
    return _context.get()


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
