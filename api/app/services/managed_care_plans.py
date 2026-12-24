"""The managed care plans the State contracts with (#51): docs/architecture/x12-834.md. Kept by
policy administrators; each write is audited. A plan names nobody."""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.models.x12 import ManagedCarePlan
from app.services.audit import audit_rows

FIELDS = ("plan_id", "name", "fein", "trading_partner_id")


class PlanNumberTakenError(Exception):
    """Another plan already has this number."""


class PlanNotFoundError(Exception):
    """No plan has this number."""


class ManagedCarePlans:
    def __init__(self, session: Session) -> None:
        self.session = session

    def listed(self) -> list[ManagedCarePlan]:
        return list(self.session.scalars(select(ManagedCarePlan).order_by(ManagedCarePlan.plan_id)))

    def create(
        self, plan_id: str, name: str, fein: str, trading_partner_id: str
    ) -> ManagedCarePlan:
        plan = ManagedCarePlan(
            plan_id=plan_id, name=name, fein=fein, trading_partner_id=trading_partner_id
        )
        try:
            with self.session.begin_nested():
                self.session.add(plan)
                self.session.flush()
        except IntegrityError:
            raise PlanNumberTakenError from None
        audit_rows(self.session, AuditAction.CREATE, [plan], fields=FIELDS)
        return plan

    def change(
        self, plan_id: str, name: str, fein: str, trading_partner_id: str
    ) -> ManagedCarePlan:
        """A plan's name, FEIN or trading partner ID. Its number stays: enrollments name it."""
        plan = self.session.scalars(
            select(ManagedCarePlan).where(ManagedCarePlan.plan_id == plan_id)
        ).one_or_none()
        if plan is None:
            raise PlanNotFoundError
        changed = [
            f
            for f, v in (("name", name), ("fein", fein), ("trading_partner_id", trading_partner_id))
            if getattr(plan, f) != v
        ]
        if not changed:
            return plan
        plan.name, plan.fein, plan.trading_partner_id = name, fein, trading_partner_id
        plan.updated_at = self.session.scalar(select(func.now()))  # type: ignore[assignment]
        self.session.flush()
        audit_rows(self.session, AuditAction.UPDATE, [plan], fields=tuple(changed))
        return plan
