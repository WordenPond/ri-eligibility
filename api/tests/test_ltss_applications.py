"""Recording an application for Medicaid long-term services and supports and deciding it from the
evidence (#231), through the API as its own role. The rules are tested in api/golden/ltss/. What
this application shares with the others decided by the SSI method (retries, merged people,
figures nobody reviewed, the rules in force) is tested in test_msp_applications.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import json
import logging
import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.household import LivingGroupMember
from app.rules import Program
from app.rules.programs.ltss.eligibility import LevelOfCare
from app.rules.programs.ltss.transfers import CareSetting, TransferExemption
from app.services.determinations import DeterminationService
from app.services.facts import current_attributes, sync_registry
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
from tests.figures import reviewed_figures

pytestmark = pytest.mark.db

URL = "/v1/ltss/applications"
FILED = date(2026, 11, 4)
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]


def _people(household: str) -> list[dict[str, Any]]:
    """People of the generated synthetic households (python -m app.synthetic): ``hh006`` an
    older couple, ``hh011`` an adult under 65 living alone."""
    households = json.loads(FIXTURES.read_text())["households"]
    found = next(h for h in households if h["household_ref"] == household)
    return found["people"]  # type: ignore[no-any-return]


def _person(ref: str, household: str = "hh006", n: int = 0, *, applying: bool = True) -> Body:
    p = _people(household)[n]
    return {
        "ref": ref,
        "given_name": p["given_name"],
        "family_name": p["family_name"],
        "birth_date": p["date_of_birth"],
        "citizenship_status": "us_citizen",
        "disabled": False,
        "applying": applying,
    }


def _income(person: str, amount: str, kind: str = "social_security") -> Body:
    return {"person": person, "type": kind, "amount": amount, "frequency": "monthly"}


def body(**changes: Any) -> Body:
    """Ann, over 65, applies alone for nursing facility care, at the highest level."""
    return {
        "application_date": FILED.isoformat(),
        "applicant": "ann",
        "people": [_person("ann")],
        "spouse": None,
        "income": [_income("ann", "1500.00")],
        "resources": [{"owners": ["ann"], "type": "savings", "value": "3000.00"}],
        "setting": "nursing_facility",
        "level_of_care": {"level": "highest", "assessed_by": "eohhs", "assessed_on": "2026-10-20"},
        "medicare": {"part_a": "premium_free", "part_b": True},
        "medical_expenses": "0",
        "transfers": [],
    } | changes


def with_spouse(**changes: Any) -> Body:
    """Bo, Ann's husband, stays at home."""
    return body(
        people=[_person("ann"), _person("bo", n=1, applying=False)],
        spouse="bo",
        income=[_income("ann", "1500.00"), _income("bo", "2500.00", "pension")],
        resources=[{"owners": ["ann", "bo"], "type": "savings", "value": "60000.00"}],
        **changes,
    )


def gift(by: str = "ann", value: str = "30000.00", **more: Any) -> Body:
    return {"by": by, "transferred_on": "2025-03-10", "equity_value": value} | more


@pytest.fixture
def reviewed(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    owner_session.commit()
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


def file(api: TestClient, worker: dict[str, str], said: Body) -> dict[str, Any]:
    response = api.post(URL, json=said, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def decide(api: TestClient, worker: dict[str, str], application: str, **how: Any) -> dict[str, Any]:
    response = api.post(f"{URL}/{application}/determine", json=how or None, headers=worker)
    assert response.status_code == 201, response.text
    [decided] = response.json()["determinations"]
    return decided  # type: ignore[no-any-return]


def inputs(decided: dict[str, Any]) -> dict[str, Any]:
    """Every input in a trace, by name."""
    found: dict[str, Any] = {}

    def walk(node: dict[str, Any]) -> None:
        for used in node.get("inputs", []):
            found[used["name"]] = used["value"]
        for child in node.get("children", []):
            walk(child)

    walk(decided["trace"])
    return found


def test_the_applicant_is_decided_from_what_the_application_says(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    decided = decide(api, worker, created["application_id"])

    assert decided["program"] == Program.NON_MAGI_MEDICAID
    assert decided["rule_id"] == "ltss.application"
    assert decided["dates"]["benefit_month"] == "2026-11-01"
    # What the person said, not proved yet.
    assert decided["outcome"] == "pending_verification"
    assert decided["values"]["countable_income"] == "1480.00"
    used = inputs(decided)
    assert used["level_of_care"] == "highest"
    assert used["medicare"] is True
    assert used["receives_ssi"] is False
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    assert str(row.person_id) == created["people"][0]["person_id"]
    assert DeterminationService(db_session).replay(row.id).identical
    level = db_session.scalar(
        select(PersonFact).where(
            PersonFact.person_id == row.person_id, PersonFact.fact_type_code == "level_of_care"
        )
    )
    assert level is not None
    assert current_attributes(level) == {
        "level": "highest",
        "assessed_by": "eohhs",
        "assessed_on": "2026-10-20",
    }


def test_without_an_assessment_nothing_is_decided(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body(level_of_care=None))
    assert decide(api, worker, created["application_id"])["outcome"] == "unknown"


def test_the_community_spouse_counts_for_resources_not_income(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, with_spouse())
    decided = decide(api, worker, created["application_id"])
    # Only Ann is decided, on her own income; the couple's savings are counted together.
    assert decided["values"]["countable_income"] == "1480.00"
    used = inputs(decided)
    assert "income_2_pension" not in used
    assert used["not_applying"] and used["community_spouse_allowance"]
    people = [uuid.UUID(p["person_id"]) for p in created["people"]]
    groups = db_session.scalars(
        select(LivingGroupMember).where(LivingGroupMember.person_id.in_(people))
    )
    assert list(groups) == []


@pytest.mark.parametrize(
    ("asked", "outcome"),
    [(None, "fail"), ("2026-09-01", "pending_verification")],
)
def test_a_month_before_the_application_only_if_asked_for(
    api: TestClient, worker: dict[str, str], reviewed: None, asked: str | None, outcome: str
) -> None:
    created = file(api, worker, body(retroactive_from=asked))
    decided = decide(api, worker, created["application_id"], month="2026-10-01")
    assert decided["outcome"] == outcome
    if asked is None:
        assert decided["reason_codes"] == ["LTSS-NOT-THIS-MONTH"]
    else:
        assert decided["values"]["months_before_application"] == 1


def test_transfers_are_recorded_and_start_a_penalty(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = with_spouse(transfers=[gift(), gift("bo", "100.00", exemption="to_spouse")])
    created = file(api, worker, said)
    now = decide(api, worker, created["application_id"])
    assert now["outcome"] == "fail"
    assert set(now["reason_codes"]) == {"LTSS-IN-PENALTY", "LTSS-TRANSFER-PENALTY"}
    assert now["values"]["penalty_end"] == "2027-01-15"
    later = decide(api, worker, created["application_id"], month="2027-01-01")
    assert later["outcome"] == "pending_verification"
    recorded = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "asset_transfer")
    ).all()
    assert sorted(str(r.valid_period.lower) for r in recorded) == ["2025-03-10", "2025-03-10"]


def test_a_transfer_by_the_spouse_counts_too(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, with_spouse(transfers=[gift("bo", received="10000.00")]))
    decided = decide(api, worker, created["application_id"])
    assert inputs(decided)["uncompensated_value"] == "20000.00"


def test_medical_expenses_meet_a_spend_down(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    rich = [_income("ann", "15000.00", "pension")]
    created = file(api, worker, body(income=rich, medical_expenses="2500.00"))
    decided = decide(api, worker, created["application_id"])
    assert decided["outcome"] == "pending_verification"
    used = inputs(decided)
    assert used["medical_expenses"] == "2500.00"
    # What is left over after the limit and the cost of care is met by the expenses.
    assert 0 < Decimal(used["spend_down"]) <= Decimal("2500.00")


def test_under_65_without_medicare_is_left_to_the_magi_group(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(
        people=[_person("cy", "hh011")],
        applicant="cy",
        income=[_income("cy", "4000.00", "pension")],
        resources=[],
        setting="home_and_community",
        medicare={"part_a": "none", "part_b": False},
    )
    decided = decide(api, worker, file(api, worker, said)["application_id"])
    assert decided["outcome"] == "unknown"
    assert inputs(decided)["medicare"] is False
    # Medicare not answered: the same.
    said["medicare"] = {}
    decided = decide(api, worker, file(api, worker, said)["application_id"])
    assert inputs(decided)["medicare"] is None


def test_ssi_is_enough_with_the_level_of_care(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(
        income=[_income("ann", "994.00", "ssi")],
        level_of_care={"level": "high", "assessed_by": "eohhs"},
        resources=[{"owners": ["ann"], "type": "savings", "value": "9000.00"}],
    )
    decided = decide(api, worker, file(api, worker, said)["application_id"])
    assert decided["outcome"] == "pending_verification"
    assert "countable_resources" not in inputs(decided)


@pytest.mark.parametrize(
    ("change", "where", "code"),
    [
        (
            {"people": [_person("ann"), _person("bo", n=1)], "spouse": "bo"},
            ["people", 1, "applying"],
            "answers_conflict",
        ),
        (
            {"level_of_care": {"level": "icf_iid", "assessed_by": "eohhs"}},
            ["level_of_care", "assessed_by"],
            "answers_conflict",
        ),
        (
            {
                "level_of_care": {
                    "level": "high",
                    "assessed_by": "eohhs",
                    "assessed_on": "2026-12-01",
                }
            },
            ["level_of_care", "assessed_on"],
            "date_after_application",
        ),
        ({"transfers": [gift("zed")]}, ["transfers", 0, "by"], "unknown_ref"),
        (
            {"transfers": [gift(transferred_on="2026-12-01")]},
            ["transfers", 0, "transferred_on"],
            "date_after_application",
        ),
        (
            {"transfers": [gift(received="20000.00", returned="10001.00")]},
            ["transfers", 0, "returned"],
            "answers_conflict",
        ),
        ({"retroactive_from": "2026-09-02"}, ["retroactive_from"], "first_day"),
        ({"retroactive_from": "2026-11-01"}, ["retroactive_from"], "answers_conflict"),
    ],
)
def test_what_could_not_be_recorded_or_decided_is_refused(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    change: Body,
    where: list[Any],
    code: str,
) -> None:
    response = api.post(URL, json=body(**change), headers=worker)
    assert response.status_code == 422
    problems = response.json()["detail"]
    assert any(p["type"] == code and p["loc"][-len(where) :] == where for p in problems), problems
    assert db_session.scalar(select(Application)) is None


def test_each_endpoint_decides_only_its_own_applications(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body())
    ead = api.post(f"/v1/ead/applications/{created['application_id']}/determine", headers=worker)
    assert ead.status_code == 404
    other = {
        "application_date": FILED.isoformat(),
        "applicant": "ann",
        "people": [_person("ann") | {"findings": []}],
        "spouse": None,
        "income": [],
        "resources": [],
    }
    response = api.post("/v1/ead/applications", json=other, headers=worker)
    assert response.status_code == 201, response.text
    mine = api.post(f"{URL}/{response.json()['application_id']}/determine", headers=worker)
    assert mine.status_code == 404


def test_an_auditor_can_neither_file_nor_decide(
    api: TestClient, mint: Mint, worker: dict[str, str], reviewed: None
) -> None:
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    assert api.post(URL, json=body(), headers=auditor).status_code == 403
    created = file(api, worker, body())
    refused = api.post(f"{URL}/{created['application_id']}/determine", headers=auditor)
    assert refused.status_code == 403


def test_logs_name_nobody(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    created = file(api, worker, with_spouse(transfers=[gift()]))
    decide(api, worker, created["application_id"])
    written = caplog.text
    for p in _people("hh006"):
        for said in (p["given_name"], p["family_name"], p["date_of_birth"]):
            assert said not in written
    for said in ("1500", "30000", "nursing_facility", "highest", "social_security"):
        assert said not in written


def test_the_registered_facts_name_what_the_rules_take() -> None:
    """The answers kept as registered facts use the same words as the rules."""
    schema = FACT_TYPES.get("ltss_answers").model.model_json_schema()
    settings = schema["properties"]["setting"]["anyOf"][0]["enum"]
    assert set(settings) == {s.value for s in CareSetting}
    level = FACT_TYPES.get("level_of_care").model.model_json_schema()
    assert set(level["properties"]["level"]["enum"]) == {v.value for v in LevelOfCare}
    transfer = FACT_TYPES.get("asset_transfer").model.model_json_schema()
    exemptions = transfer["properties"]["exemption"]["anyOf"][0]["enum"]
    assert set(exemptions) == {e.value for e in TransferExemption}
