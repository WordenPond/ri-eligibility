"""The signed-in user's own identity, roles and what they may do."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.audit import Purpose
from app.core.auth import Permission, Principal, Role
from app.db.session import get_db
from app.routes.security import authorize
from app.services.worker_activity import seen

router = APIRouter(prefix="/v1", tags=["identity"])


class MeOut(BaseModel):
    subject: str
    username: str | None
    roles: list[Role]
    permissions: list[Permission]
    purposes: list[Purpose]


@router.get("/me")
async def me(
    principal: Annotated[Principal, Depends(authorize(Permission.PROFILE_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> MeOut:
    # Staff are named on the supervisor's dashboard by their latest sign-in (ADR 0011).
    await run_in_threadpool(seen, session, principal)
    return MeOut(
        subject=principal.subject,
        username=principal.username,
        roles=sorted(principal.roles),
        permissions=sorted(principal.permissions),
        purposes=list(principal.purposes),
    )
