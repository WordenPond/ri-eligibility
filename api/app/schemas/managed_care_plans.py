"""The managed care plan list (#51): docs/architecture/x12-834.md."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

PlanNumber = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{1,12}$")]
Fein = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}-[0-9]{7}$")]
PartnerId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{1,15}$")]


class PlanFields(BaseModel):
    """``fein``: the plan's federal employer identification number, 99-9999999.
    ``trading_partner_id``: who the plan is in the 834's envelope, as the State assigned it."""

    model_config = ConfigDict(extra="forbid")

    # Plain letters, digits and punctuation the 834 can carry (none of its separators).
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[A-Za-z0-9 .,&'()/-]+$"
        ),
    ]
    fein: Fein
    trading_partner_id: PartnerId


class PlanIn(PlanFields):
    """``plan_id``: the State's number for the plan, as a managed care enrollment names it."""

    plan_id: PlanNumber


class PlanOut(PlanIn):
    pass


class PlansOut(BaseModel):
    plans: list[PlanOut]
