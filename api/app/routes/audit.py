"""Accounting of access: who touched a person's record, and why (never the data itself)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.core.audit import ActorType, AuditAction, Outcome, Purpose
from app.core.auth import Permission, Principal
from app.routes.security import authorize
from app.services.audit import default_audit_log

router = APIRouter(prefix="/v1/audit", tags=["audit"])


class AccessEventOut(BaseModel):
    seq: int
    occurred_at: datetime
    actor_id: str
    actor_type: ActorType
    action: AuditAction
    purpose: Purpose
    resource_type: str
    resource_ids: list[uuid.UUID]
    data_classes: list[str]
    fields: list[str]
    outcome: Outcome


@router.get("/people/{person_id}/access-history")
async def access_history(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.AUDIT_READ))],
) -> list[AccessEventOut]:
    def load() -> list[AccessEventOut]:
        log = default_audit_log()
        events = [
            AccessEventOut.model_validate(e, from_attributes=True)
            for e in log.access_history(person_id)
        ]
        # Reading someone's access history is itself recorded against them.
        log.record(AuditAction.READ, "audit_event", [], subject_person_ids=[person_id])
        return events

    return await run_in_threadpool(load)
