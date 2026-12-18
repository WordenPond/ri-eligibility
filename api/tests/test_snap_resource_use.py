"""What a resource is used for, and whether a vehicle is licensed (#183): recorded on the
application or afterwards, read by the decision, and refused where it can't be so."""

from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.facts.types import SnapResourceUseV1
from app.models.application import Application
from app.models.financial import ResourceType
from app.rules.programs.snap.reported import ResourceUse
from tests.snap_answers_helpers import PROOF, Worker
from tests.test_snap_determinations import URL, Body, Mint, registered, reviewed

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

PARAMS = Path(__file__).resolve().parents[1] / "params/snap/resource_use.yaml"
LAND = {"owner": "ana", "type": "other_real_property", "value": "4000.00"}


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Worker:
    return Worker(api, db_session, mint)


def _resource(records: list[Body]) -> Body:
    (found,) = [r for r in records if r["kind"] == "resources"]
    return found


def _open(shown: Body) -> list[Body]:
    return [f for f in shown["facts_needed"] + shown["facts_to_verify"]]


def test_what_land_is_used_for_is_asked_and_settles_it(worker: Worker) -> None:
    """Every household has the TANF-funded service, which lifts the resource limit (C19), unless it
    is barred. Ben's intentional program violation, proved, bars it (RICR 1.4(G)(1)(a)), so what
    the land is used for matters, with Ana's 2,000 within 130% for the three who are left."""
    wages = {"person": "ana", "type": "wages", "amount": "2000.00", "frequency": "monthly"}
    worker.file(resources=[LAND], income=[wages]).complete()
    ipv = {"disqualifications": ["intentional_program_violation"]}
    version = worker.record("disqualifications", "ben")["version"]
    (found,) = worker.say(
        "disqualifications", "ben", ipv, PROOF | {"verified": False}, version=version
    )
    worker.act(found, "verify")
    land = worker.record("resources")
    asked = [f for f in _open(worker.determine()) if f["fact"] == "resource_use"]
    assert [(f["answer_with"], f["not_recordable_yet"]) for f in asked] == [
        ([{"request": "resources", "person_id": None, "record_id": land["record_id"]}], False)
    ]

    sent = {"use": "produces_income"}
    record = _resource(worker.say("resources", land["record_id"], sent, version=land["version"]))
    assert (record["answers"]["use"], record["answers"]["licensed"]) == ("produces_income", None)
    assert record["version"] != land["version"]
    assert "resource_use" not in {f["fact"] for f in _open(worker.determine())}
    (said,) = worker.read().resources
    assert (said.use, said.licensed) == (ResourceUse.PRODUCES_INCOME, None)


def test_a_vehicle_is_licensed_and_a_use_that_no_longer_fits_is_left_out(worker: Worker) -> None:
    worker.file()
    savings = worker.record("resources")
    sent = {"type": "vehicle", "use": "work_travel", "licensed": True}
    car = _resource(worker.say("resources", savings["record_id"], sent, version=savings["version"]))
    assert {k: car["answers"][k] for k in ("type", "use", "licensed")} == sent
    # Nothing new when nothing changed.
    again = worker.say("resources", savings["record_id"], sent, version=car["version"])
    assert _resource(again)["version"] == car["version"]
    # Land is never used for travel for work, nor licensed.
    land = {"type": "other_real_property"}
    after = _resource(worker.say("resources", savings["record_id"], land, version=car["version"]))
    assert (after["answers"]["use"], after["answers"]["licensed"]) == (None, None)


def test_a_use_that_fits_is_kept_when_the_kind_changes(worker: Worker) -> None:
    worker.file(resources=[LAND | {"use": "produces_income"}])
    land = worker.record("resources")
    other = {"type": "other"}  # anything else can bring in what it is worth too
    after = _resource(worker.say("resources", land["record_id"], other, version=land["version"]))
    assert after["answers"]["use"] == "produces_income"


def test_the_application_can_say_what_a_resource_is_used_for(worker: Worker) -> None:
    car = {"owner": "ben", "type": "vehicle", "value": "9000.00", "use": "none", "licensed": True}
    worker.file(resources=[LAND | {"use": "for_sale"}, car])
    found = worker.api.get(f"{URL}/{worker.application}", headers=worker.worker)
    assert found.status_code == 200, found.text
    shown = {r["type"]: r for r in found.json()["resources"]}
    assert (shown["other_real_property"]["use"], shown["other_real_property"].get("licensed")) == (
        "for_sale",
        None,
    )
    assert (shown["vehicle"]["use"], shown["vehicle"]["licensed"]) == ("none", True)
    uses = {r.type: (r.use, r.licensed) for r in worker.read().resources}
    assert uses == {
        ResourceType.OTHER_REAL_PROPERTY: (ResourceUse.FOR_SALE, None),
        ResourceType.VEHICLE: (ResourceUse.NONE, True),
    }


@pytest.mark.parametrize(
    ("item", "field"),
    [
        ({"owner": "ana", "type": "savings", "value": "10.00", "use": "home"}, "use"),
        ({"owner": "ana", "type": "trust", "value": "10.00", "licensed": False}, "licensed"),
    ],
)
def test_an_application_with_a_use_that_cannot_be_so_saves_nothing(
    worker: Worker, item: Body, field: str
) -> None:
    before = worker.session.scalar(select(func.count()).select_from(Application))
    body: dict[str, Any] = worker.body() | {"resources": [LAND, item]}
    response = worker.api.post(URL, json=body, headers=worker.worker)
    assert response.status_code == 422, response.text
    (problem,) = response.json()["detail"]
    where = ["body", "resources", 1, field]
    assert (problem["type"], problem["loc"]) == ("answers_conflict", where)
    assert worker.session.scalar(select(func.count()).select_from(Application)) == before


def test_the_fact_type_and_the_parameter_name_the_same_uses() -> None:
    """A registered version must not change with the rules, so it spells the uses out."""
    (literal, _none) = get_args(SnapResourceUseV1.model_fields["use"].annotation)
    assert set(get_args(literal)) == {u.value for u in ResourceUse}
    (entry,) = yaml.safe_load(PARAMS.read_text())["values"]
    pairs = [key.split("__") for key in entry["value"]]
    assert {use for _, use in pairs} == {u.value for u in ResourceUse}
    assert {kind for kind, _ in pairs} <= {t.value for t in ResourceType}
    # Every kind that depends on its use can be said to have none of them.
    assert {kind for kind, use in pairs if use == "none"} == {kind for kind, _ in pairs}
