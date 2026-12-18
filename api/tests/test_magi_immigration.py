"""Citizenship and immigration status on a MAGI application (#43), through the API. The rule is
tested in api/golden/magi/immigration.yaml.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.facts import REGISTRY as FACT_TYPES
from app.models.status import ImmigrationStatus, ImmigrationStatusFact
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
from tests.figures import reviewed_figures
from tests.test_magi_applications import URL, alone, body

pytestmark = pytest.mark.db

Mint = Callable[..., str]


@pytest.fixture
def reviewed(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    owner_session.commit()
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


def decide(api: TestClient, worker: dict[str, str], said: dict[str, Any]) -> list[dict[str, Any]]:
    filed = api.post(URL, json=said, headers=worker)
    assert filed.status_code == 201, filed.text
    decided = api.post(f"{URL}/{filed.json()['application_id']}/determine", headers=worker)
    assert decided.status_code == 201, decided.text
    return decided.json()["determinations"]  # type: ignore[no-any-return]


def test_a_citizen_is_covered_while_the_status_is_verified(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    """What waits is only the income he reported: the status counts while it is verified."""
    [decided] = decide(api, worker, alone())
    assert decided["outcome"] == "pending_verification"
    assert decided["values"]["reasonable_opportunity"] is True
    assert decided["values"]["coverage_group"] == "expansion_adult"


def test_an_undocumented_adult_is_denied_and_the_children_covered(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body()
    for person in said["people"]:
        person["citizenship_status"] = "undocumented"
    decided = decide(api, worker, said)
    by_outcome = sorted((d["outcome"], tuple(d["reason_codes"])) for d in decided)
    # The children wait only for proof of the income, as citizens would.
    assert by_outcome == [
        ("fail", ("MAGI-IMMIGRATION-STATUS",)),
        ("fail", ("MAGI-IMMIGRATION-STATUS",)),
        ("pending_verification", ()),
        ("pending_verification", ()),
    ]
    assert all("reasonable_opportunity" not in d["values"] for d in decided)


def test_a_recent_permanent_resident_waits_unless_spared(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    lpr = {"citizenship_status": "lawful_permanent_resident", "status_since": "2024-03-01"}
    [waiting] = decide(api, worker, alone(**lpr))
    assert waiting["outcome"] == "fail"
    assert waiting["reason_codes"] == ["MAGI-FIVE-YEAR-WAIT"]
    [spared] = decide(api, worker, alone(**lpr, prior_status="refugee"))
    assert spared["outcome"] == "pending_verification"  # only the income
    assert spared["values"]["reasonable_opportunity"] is True
    [veteran] = decide(api, worker, alone(**lpr, military_connection=True))
    assert veteran["outcome"] == "pending_verification"
    assert veteran["values"]["reasonable_opportunity"] is True
    recorded = db_session.scalars(
        select(ImmigrationStatusFact).where(
            ImmigrationStatusFact.status == ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT
        )
    ).all()
    assert {r.status_granted_on for r in recorded} == {date(2024, 3, 1)}
    assert {(r.prior_status, r.military_connection) for r in recorded} == {
        (None, False),
        (ImmigrationStatus.REFUGEE, False),
        (None, True),
    }


@pytest.mark.parametrize(
    ("answers", "loc"),
    [
        ({"prior_status": "refugee"}, "citizenship_status"),
        ({"status_since": "2020-01-01"}, "citizenship_status"),
        ({"military_connection": True}, "citizenship_status"),
        (
            {"citizenship_status": "lawful_permanent_resident", "status_since": "2099-01-01"},
            "status_since",
        ),
        (
            {"citizenship_status": "lawful_permanent_resident", "prior_status": "us_citizen"},
            "prior_status",
        ),
    ],
)
def test_status_answers_that_cannot_be_are_refused(
    api: TestClient, worker: dict[str, str], reviewed: None, answers: dict[str, Any], loc: str
) -> None:
    response = api.post(URL, json=alone(**answers), headers=worker)
    assert response.status_code == 422, response.text
    [problem] = response.json()["detail"]
    assert problem["loc"][-1] == loc
    assert problem["type"] in {"answers_conflict", "date_after_application"}


def test_nothing_is_recorded_for_a_status_refused(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    response = api.post(URL, json=alone(prior_status="refugee"), headers=worker)
    assert response.status_code == 422
    assert db_session.scalars(select(ImmigrationStatusFact)).all() == []
