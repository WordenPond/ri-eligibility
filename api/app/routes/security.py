"""Per-endpoint authorization: ``Depends(authorize(Permission.X))`` on every route (#18).

The dependency:
1. verifies the bearer token (401 if missing or invalid; 503 if the IdP's keys are down);
2. resolves the purpose of use from ``X-Purpose-Of-Use`` (default: the role's usual purpose)
   and, for break-the-glass, the reason from ``X-Access-Reason``;
3. checks the permission. A refusal (403) is itself an audit event;
4. binds the audit context, so everything the endpoint does is recorded as this user, and sees
   only the records of the people in their scope (``Principal.scope``, #20).

It is ``async`` on purpose: the context it binds must reach the endpoint, and a sync dependency
would run in a worker thread whose context is discarded.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.audit import (
    FTI_PURPOSES,
    ActorType,
    AuditAction,
    AuditContext,
    AuditContextError,
    Outcome,
    Purpose,
    acting_as,
    bind_context,
)
from app.core.auth import (
    AuthError,
    AuthUnavailableError,
    Permission,
    Principal,
    SecondFactorRequiredError,
    TokenVerifier,
)
from app.core.logging import get_logger
from app.db.session import get_engine
from app.services.audit import default_audit_log
from app.services.organizations import record_sign_in

log = get_logger(__name__)
bearer = HTTPBearer(auto_error=False)
PERMISSION_MARKER = "__rie_permission__"
PURPOSE_HEADER = "X-Purpose-Of-Use"
REASON_HEADER = "X-Access-Reason"
MAX_REASON_CHARS = 500


def _unauthenticated() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _second_factor_required() -> HTTPException:
    """RFC 9470: the client signs in again, and this time with a second factor."""
    challenge = (
        'Bearer error="insufficient_user_authentication", '
        'error_description="Sign in with a second factor"'
    )
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        detail="Sign in with a second factor",
        headers={"WWW-Authenticate": challenge},
    )


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = route.path if isinstance(route, APIRoute) else "unknown"
    return f"{request.method} {path}"  # the template, never the concrete path's values


async def _deny(ctx: AuditContext, request: Request, permission: Permission) -> HTTPException:
    def record() -> None:
        with acting_as(ctx):
            default_audit_log().record(
                AuditAction.READ,
                "api",
                [],
                fields=[_route_template(request), permission.value],
                outcome=Outcome.DENIED,
            )

    await run_in_threadpool(record)
    log.warning("access_denied", actor_id=ctx.actor_id, permission=permission.value)
    return HTTPException(status.HTTP_403_FORBIDDEN, detail="Forbidden")


def _seen(principal: Principal) -> None:
    with Session(get_engine()) as session:
        record_sign_in(session, principal.subject, principal.username)


def authorize(permission: Permission) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Principal:
        if credentials is None:
            raise _unauthenticated()
        verifier: TokenVerifier = request.app.state.token_verifier
        try:
            principal = await run_in_threadpool(verifier.verify, credentials.credentials)
        except SecondFactorRequiredError as exc:
            log.info("authentication_without_second_factor")
            raise _second_factor_required() from exc
        except AuthError as exc:
            log.info("authentication_failed")
            raise _unauthenticated() from exc
        except AuthUnavailableError as exc:
            log.error("identity_provider_unavailable")
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sign-in is unavailable"
            ) from exc

        if not principal.roles:
            # Signed in, but this system has granted them nothing (e.g. account not set up).
            ctx = AuditContext(
                principal.subject, ActorType.USER, Purpose.CLIENT_REQUEST, scope=frozenset()
            )
            raise await _deny(ctx, request, permission)
        raw_purpose = request.headers.get(PURPOSE_HEADER)
        try:
            purpose = Purpose(raw_purpose) if raw_purpose else principal.purposes[0]
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail="Unknown purpose of use"
            ) from exc
        # Only break-the-glass access states a reason; on any other purpose the header is ignored,
        # so free text never rides along on ordinary audit events.
        reason = request.headers.get(REASON_HEADER) if purpose is Purpose.BREAK_THE_GLASS else None
        if reason is not None and len(reason) > MAX_REASON_CHARS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="The access reason is too long")
        try:
            ctx = AuditContext(
                principal.subject,
                ActorType.USER,
                purpose,
                reason=reason,
                # FTI is visible only to permitted roles, and only for permitted purposes.
                fti_access=principal.can(Permission.FTI_READ) and purpose in FTI_PURPOSES,
                # Whose records it may see, enforced by row-level security (#20).
                scope=principal.scope,
            )
        except AuditContextError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if purpose not in principal.purposes or not principal.can(permission):
            raise await _deny(ctx, request, permission)
        bind_context(ctx)
        # So an account admin can find them to add them to an organization (#20).
        await run_in_threadpool(_seen, principal)
        return principal

    setattr(dependency, PERMISSION_MARKER, permission)
    return dependency


def api_routes(router: Any) -> list[APIRoute]:
    """Every APIRoute under ``router``, including routers FastAPI includes lazily."""
    found: list[APIRoute] = []
    for route in router.routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, "original_router"):
            found.extend(api_routes(route.original_router))
    return found


def permission_of(route: APIRoute) -> Any:
    """The permission a route requires, or None (used by the route-coverage test)."""
    for dep in route.dependant.dependencies:
        marker = getattr(dep.call, PERMISSION_MARKER, None)
        if marker is not None:
            return marker
    return None
