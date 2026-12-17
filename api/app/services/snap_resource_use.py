"""What a resource is used for, and whether a vehicle is licensed (#183).

Stored as typed attributes of the resource's valuation, so they change with it. Which uses go with
which kind of resource is the parameter ``snap.resource_use``.
"""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.facts import REGISTRY
from app.models.financial import ResourceType, ResourceValuation
from app.services.parameters import parameter_set

RESOURCE_USE = "snap_resource_use"


def resource_use(worth: ResourceValuation) -> dict[str, Any]:
    """What it is used for, and whether a vehicle is licensed: None until someone says."""
    said: dict[str, Any] = {}
    if worth.attributes_type == RESOURCE_USE:
        said = REGISTRY.current(RESOURCE_USE, worth.attributes_version or 1, worth.attributes)
    return {"use": said.get("use"), "licensed": said.get("licensed")}


def use_fits(session: Session, kind: ResourceType, name: str, value: object, on: date) -> bool:
    """Whether a resource of ``kind`` can have this ``use``, or be ``licensed``. Only which uses
    go with which kind is read, so a draft figure decides nothing here."""
    if name == "licensed":
        return kind is ResourceType.VEHICLE
    table = parameter_set(session, allow_drafts=True).get("snap.resource_use", on).value
    return isinstance(table, dict) and f"{kind.value}__{value}" in table
