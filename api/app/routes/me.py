"""The signed-in user's own identity, roles and what they may do."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.audit import Purpose
from app.core.auth import Permission, Principal, Role
from app.routes.security import authorize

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
) -> MeOut:
    return MeOut(
        subject=principal.subject,
        username=principal.username,
        roles=sorted(principal.roles),
        permissions=sorted(principal.permissions),
        purposes=list(principal.purposes),
    )
