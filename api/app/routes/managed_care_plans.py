"""The managed care plans the State contracts with (#51): docs/architecture/x12-834.md.

Anyone signed in may read the list: it names plans the State publishes, never a person. Only a
policy administrator adds or changes one, and each change is audited."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.models.x12 import ManagedCarePlan
from app.routes.security import authorize
from app.schemas.managed_care_plans import PlanFields, PlanIn, PlanNumber, PlanOut, PlansOut
from app.services.managed_care_plans import (
    ManagedCarePlans,
    PlanNotFoundError,
    PlanNumberTakenError,
)

router = APIRouter(prefix="/v1/managed-care-plans", tags=["managed care"])
Db = Annotated[Session, Depends(get_db)]
Manager = Annotated[Principal, Depends(authorize(Permission.POLICY_MANAGE))]


def _out(plan: ManagedCarePlan) -> PlanOut:
    return PlanOut(
        plan_id=plan.plan_id,
        name=plan.name,
        fein=plan.fein,
        trading_partner_id=plan.trading_partner_id,
    )


@router.get("")
async def list_plans(
    _: Annotated[Principal, Depends(authorize(Permission.PROFILE_READ))], session: Db
) -> PlansOut:
    """Every plan, by number."""
    return await run_in_threadpool(
        lambda: PlansOut(plans=[_out(p) for p in ManagedCarePlans(session).listed()])
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_plan(body: PlanIn, _: Manager, session: Db) -> PlanOut:
    """Add a plan. 409 ``plan_number_taken`` when another plan has the number."""

    def run() -> PlanOut:
        try:
            plan = ManagedCarePlans(session).create(
                body.plan_id, body.name, body.fein, body.trading_partner_id
            )
        except PlanNumberTakenError:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={"type": "plan_number_taken", "msg": "another plan has this number"},
            ) from None
        session.commit()
        return _out(plan)

    return await run_in_threadpool(run)


@router.put("/{plan_id}")
async def change_plan(plan_id: PlanNumber, body: PlanFields, _: Manager, session: Db) -> PlanOut:
    """Change a plan's name, FEIN or trading partner ID. 404 for an unknown number."""

    def run() -> PlanOut:
        try:
            plan = ManagedCarePlans(session).change(
                plan_id, body.name, body.fein, body.trading_partner_id
            )
        except PlanNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="plan not found") from None
        session.commit()
        return _out(plan)

    return await run_in_threadpool(run)
