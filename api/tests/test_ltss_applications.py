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
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.financial import ExpenseType, Frequency, Income
from app.models.household import LivingGroupMember
from app.models.status import FacilityType, InstitutionalStay
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.rules.programs.ltss.eligibility import LevelOfCare
from app.rules.programs.ltss.transfers import CareSetting, TransferExemption
from app.services import medicaid_changes
from app.services.determinations import DeterminationService
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import PersonFactService, current_attributes, sync_registry
from app.services.financial import FinancialEvidence
from app.services.parameters import load_parameters
from app.services.person import PersonService
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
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


MAGI = "/v1/magi/applications"


def magi_decided(
    api: TestClient,
    worker: dict[str, str],
    ltss: dict[str, Any],
    wages: str,
    *proved: Session,
    **answers: Any,
) -> dict[str, Any]:
    """File a MAGI application for the same person as the LTSS applicant on ``ltss``, alone and
    earning ``wages`` a month, decide it, then merge its record into the LTSS one, as a worker
    would on finding them the same. With a session in ``proved``, its facts are verified first."""
    p = _people("hh002")[0]
    said = {
        "application_date": FILED.isoformat(),
        "applicant": "dad",
        "people": [
            {
                "ref": "dad",
                "given_name": p["given_name"],
                "family_name": p["family_name"],
                "birth_date": p["date_of_birth"],
                "citizenship_status": "us_citizen",
                "disabled": False,
                "applying": True,
                "medicare": {"part_a": "none", "part_b": False},
                "taxes": "single",
            }
            | answers
        ],
        "relationships": [],
        "living_together": [],
        "income": [{"person": "dad", "type": "wages", "amount": wages, "frequency": "monthly"}],
    }
    created = api.post(MAGI, json=said, headers=worker)
    assert created.status_code == 201, created.text
    application = created.json()
    for session in proved:
        verify_all(session)
    response = api.post(f"{MAGI}/{application['application_id']}/determine", headers=worker)
    assert response.status_code == 201, response.text
    [decided] = response.json()["determinations"]
    return decided | {"person_id": application["people"][0]["person_id"]}  # type: ignore[no-any-return]


def merge_into(session: Session, decided: dict[str, Any], ltss: dict[str, Any]) -> None:
    PersonService(session).merge(
        uuid.UUID(decided["person_id"]),
        uuid.UUID(ltss["people"][0]["person_id"]),
        "the same person",
    )
    session.commit()


def under_65(**changes: Any) -> Body:
    """The father of hh002, under 65 without Medicare, over the LTSS income limit, in a nursing
    facility, with the share's answers."""
    return body(
        people=[_person("dad", "hh002")],
        applicant="dad",
        income=[_income("dad", "4000.00", "pension")],
        resources=[],
        medicare={"part_a": "none", "part_b": False},
        **({"share": share(expenses=[])} | changes),
    )


def magi_input(session: Session, decided: dict[str, Any]) -> list[dict[str, Any]]:
    """The MAGI decisions an LTSS determination took, as its input snapshot holds them."""
    row = session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    return row.input_snapshot["magi"]  # type: ignore[no-any-return]


def test_in_the_magi_adult_group_ltss_has_no_patient_share(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    ltss = file(api, worker, under_65())
    magi = magi_decided(api, worker, ltss, "1330.00", db_session)
    assert magi["outcome"] == "pass"
    assert magi["values"]["coverage_group"] == "expansion_adult"
    merge_into(db_session, magi, ltss)
    decided = decide(api, worker, ltss["application_id"])
    # Over the SSI method's limit, but in the adult group: covered, with nothing to pay.
    assert decided["outcome"] == "pass"
    assert inputs(decided)["magi_adult_group"] is True
    assert decided["values"]["patient_share"] == "0"
    assert magi_input(db_session, decided) == [
        {
            "month": "2026-11-01",
            "adult_group": True,
            "proved": True,
            "determination_id": magi["determination_id"],
        }
    ]
    assert DeterminationService(db_session).replay(uuid.UUID(decided["determination_id"])).identical


def test_outside_the_magi_adult_group_failing_the_ssi_method_is_a_denial(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    # At home, over 300% of the SSI rate: no medically needy spend-down to the cost of a facility.
    ltss = file(api, worker, under_65(setting="home_and_community", share=None))
    magi = magi_decided(api, worker, ltss, "4000.00", db_session)
    assert magi["outcome"] == "fail"
    merge_into(db_session, magi, ltss)
    decided = decide(api, worker, ltss["application_id"])
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["LTSS-INCOME-OVER"]
    assert inputs(decided)["magi_adult_group"] is False
    # A MAGI decision for November says nothing about December.
    december = decide(api, worker, ltss["application_id"], month="2026-12-01")
    assert december["outcome"] == "unknown"
    assert inputs(december)["magi_adult_group"] is None


def test_a_magi_decision_pending_its_proof_keeps_the_month_pending(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    ltss = file(api, worker, under_65())
    magi = magi_decided(api, worker, ltss, "1330.00")
    assert magi["outcome"] == "pending_verification"
    merge_into(db_session, magi, ltss)
    decided = decide(api, worker, ltss["application_id"])
    assert decided["outcome"] == "pending_verification"
    assert [m["proved"] for m in magi_input(db_session, decided)] == [False]
    assert decided["values"]["patient_share"] == "0"


def test_a_pending_magi_decision_outside_the_adult_group_decides_nothing(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    ltss = file(api, worker, under_65(setting="home_and_community", share=None))
    # Pregnant, so in the pregnancy group, not the adult group, until her income is proved.
    pregnant = {"pregnancy": {"due_date": "2027-03-01"}}
    magi = magi_decided(api, worker, ltss, "1330.00", **pregnant)
    assert magi["outcome"] == "pending_verification"
    assert magi["values"]["eligible_groups"] == ["pregnant"]
    merge_into(db_session, magi, ltss)
    decided = decide(api, worker, ltss["application_id"])
    assert magi_input(db_session, decided) == []
    assert decided["outcome"] == "unknown"


def test_the_latest_magi_decision_of_the_month_counts(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    ltss = file(api, worker, under_65())
    first = magi_decided(api, worker, ltss, "4000.00", db_session)
    merge_into(db_session, first, ltss)
    later = magi_decided(api, worker, ltss, "1330.00", db_session)
    merge_into(db_session, later, ltss)
    decided = decide(api, worker, ltss["application_id"])
    assert [m["determination_id"] for m in magi_input(db_session, decided)] == [
        later["determination_id"]
    ]
    assert inputs(decided)["magi_adult_group"] is True


def test_a_demo_magi_decision_counts_only_in_demo_mode(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ltss = file(api, worker, under_65())
    magi = magi_decided(api, worker, ltss, "4000.00", db_session)
    merge_into(db_session, magi, ltss)
    row = db_session.get(Determination, uuid.UUID(magi["determination_id"]))
    assert row is not None
    monkeypatch.setattr(type(row), "demo", property(lambda _: True))
    assert magi_input(db_session, decide(api, worker, ltss["application_id"])) == []
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    assert [
        m["adult_group"]
        for m in magi_input(db_session, decide(api, worker, ltss["application_id"]))
    ] == [False]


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
            {"people": [_person("ann", applying=False)]},
            ["applicant"],
            "not_applying",
        ),
        (
            {
                "people": [_person("ann"), _person("bo", n=1)],
                "spouse": "bo",
                "share": {
                    "ssi_1619b": False,
                    "dependent_family": False,
                    "expenses": [{"person": "bo", "type": "rent", "amount": "1.00"}],
                    "spousal_allowance_ordered": "5.00",
                },
            },
            ["share", "spousal_allowance_ordered"],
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


# -- the patient share --------------------------------------------------------------------


def share(**changes: Any) -> Body:
    """In a nursing facility since 1 October, paying $200 a month for health insurance."""
    return {
        "ssi_1619b": False,
        "dependent_family": False,
        "facility": {"name": "Synthetic Care Center", "admitted_on": "2026-10-01"},
        "expenses": [{"person": "ann", "type": "health_insurance_premium", "amount": "200.00"}],
    } | changes


def test_the_patient_share_is_shown_beside_the_decision(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body(share=share()))
    decided = decide(api, worker, created["application_id"])
    assert decided["outcome"] == "pending_verification"
    # 1,500 - 75 - 200.
    assert decided["values"]["patient_share"] == "1225.00"
    ann = uuid.UUID(created["people"][0]["person_id"])
    stay = db_session.scalar(select(InstitutionalStay).where(InstitutionalStay.person_id == ann))
    assert stay is not None and stay.facility_type is FacilityType.NURSING_FACILITY
    assert str(stay.valid_period.lower) == "2026-10-01"


def test_without_the_share_answers_there_is_no_share(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    decided = decide(api, worker, file(api, worker, body())["application_id"])
    assert "patient_share" not in decided["values"]


def test_the_community_spouse_keeps_an_allowance_for_their_home(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    costs = [
        {"person": "bo", "type": "rent", "amount": "1500.00"},
        {"person": "bo", "type": "electric", "amount": "100.00"},
    ]
    said = with_spouse(share=share(expenses=costs, spousal_allowance_ordered="10.00"))
    decided = decide(api, worker, file(api, worker, said)["application_id"])
    used = inputs(decided)
    assert used["spouse_shelter_costs"] == "1500.00"
    assert used["spouse_gross_income"] == "2500.00"
    # 1,500 + 874 - 811.50 = 1,562.50; 2,705 + 1,562.50 at most 4,066.50; less 2,500.
    assert used["spousal_allowance"] == "1566.50"
    assert decided["values"]["patient_share"] == "0.00"


def test_special_needs_and_a_home_kept_for_a_return(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(
        share=share(
            expenses=[
                {"person": "ann", "type": "rent", "amount": "900.00"},
                {"person": "ann", "type": "electric", "amount": "50.00"},
            ],
            special={"guardianship": "100.00", "ordered": "25.00"},
            home={"return_certified": True, "someone_at_home": False},
        )
    )
    decided = decide(api, worker, file(api, worker, said)["application_id"])
    used = inputs(decided)
    assert used["home_costs"] == "950.00"
    # 1,500 - 75 - (100 + 25) - 950 = 350.
    assert decided["values"]["patient_share"] == "350.00"


def test_care_at_home_owes_from_the_month_after_the_decision(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(
        setting="home_and_community",
        share=share(facility=None, living="assisted_living", double_room=False, expenses=[]),
    )
    created = file(api, worker, said)
    decided = decide(api, worker, created["application_id"], month="2027-06-01")
    assert inputs(decided)["timing"]["determined_on"] == date.today().isoformat()
    # 1,500 - (1,029 + 332).
    assert decided["values"]["patient_share"] == "139.00"


def test_with_dependent_family_the_share_stays_open(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(share=share(dependent_family=True))
    decided = decide(api, worker, file(api, worker, said)["application_id"])
    assert decided["outcome"] == "pending_verification"
    assert "patient_share" not in decided["values"]
    assert inputs(decided)["patient_share"] is None


@pytest.mark.parametrize(
    ("change", "where", "code"),
    [
        (
            {"setting": "home_and_community", "share": share(facility=None)},
            ["share", "living"],
            "answers_conflict",
        ),
        ({"share": share(living="own")}, ["share", "living"], "answers_conflict"),
        ({"share": share(double_room=True)}, ["share", "double_room"], "answers_conflict"),
        (
            {"setting": "home_and_community", "share": share(living="own")},
            ["share", "facility"],
            "answers_conflict",
        ),
        (
            {
                "share": share(
                    facility={"name": "Synthetic Care Center", "admitted_on": "2026-12-01"}
                )
            },
            ["share", "facility", "admitted_on"],
            "date_after_application",
        ),
        (
            {
                "setting": "home_and_community",
                "share": share(
                    facility=None,
                    living="own",
                    home={"return_certified": True, "someone_at_home": False},
                ),
            },
            ["share", "home"],
            "answers_conflict",
        ),
        (
            {"share": share(spousal_allowance_ordered="10.00")},
            ["share", "spousal_allowance_ordered"],
            "answers_conflict",
        ),
        (
            {"share": share(expenses=[{"person": "zed", "type": "rent", "amount": "1.00"}])},
            ["share", "expenses", 0, "person"],
            "unknown_ref",
        ),
        (
            {
                "share": share(
                    expenses=[{"person": "ann", "type": "dependent_care", "amount": "1.00"}]
                )
            },
            ["share", "expenses", 0, "type"],
            "answers_conflict",
        ),
    ],
)
def test_share_answers_that_cannot_be_recorded_are_refused(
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


def test_a_spouses_health_insurance_is_not_the_applicants(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    costs = [{"person": "bo", "type": "health_insurance_premium", "amount": "1.00"}]
    response = api.post(URL, json=with_spouse(share=share(expenses=costs)), headers=worker)
    assert response.status_code == 422


def test_a_cost_that_isnt_monthly_is_not_guessed_at(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body(share=share()))
    ann = uuid.UUID(created["people"][0]["person_id"])
    said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=FILED)
    FinancialEvidence(db_session).record_expense(
        ann, ExpenseType.MEDICAL, Decimal("50.00"), Frequency.WEEKLY, said, FILED
    )
    db_session.commit()
    response = api.post(f"{URL}/{created['application_id']}/determine", headers=worker)
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "expense_not_monthly"


# -- eligibility (#231) -------------------------------------------------------------------


def test_once_proved_a_pass_grants_ltss_until_the_renewal(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    application = file(api, worker, body())["application_id"]
    pending = api.post(f"{URL}/{application}/determine", headers=worker).json()
    assert pending["granted"] == []
    verify_all(db_session)
    november = api.post(f"{URL}/{application}/determine", headers=worker).json()
    assert november["determinations"][0]["outcome"] == "pass"
    assert [(g["eligibility_group"], g["start"], g["end"]) for g in november["granted"]] == [
        ("ltss", "2026-11-01", "2027-11-01")
    ]
    assert november["determinations"][0]["values"]["period_end"] == "2027-11-01"


def test_a_renewal_that_cannot_be_decided_asks_for_the_renewal_form(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """42 CFR 435.916(a)(3)(i). It needs the day of the decision, which LTSS decisions left out,
    so the renewal could not be decided at all."""
    application = file(api, worker, body())["application_id"]
    verify_all(db_session)
    decide(api, worker, application)
    income = db_session.scalars(select(Income).where(func.upper_inf(Income.recorded_period))).one()
    said = Provenance(
        source=EvidenceSource.SELF_ATTESTED, verification_status=VerificationStatus.UNVERIFIED
    )
    EvidenceRepository(db_session, Income).correct(income.fact_id, said, amount=Decimal("1600.00"))
    db_session.commit()
    asked = decide(api, worker, application, month="2027-11-01")
    assert asked["outcome"] == "pending_verification"
    assert asked["values"]["renewal_form_asked"] is True


def test_a_denial_has_a_notice_with_its_reason(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    """A month before the application is out of reach (#44, medicaid-notice.md)."""
    created = file(api, worker, body())
    decided = decide(api, worker, created["application_id"], month="2026-10-01")
    assert decided["reason_codes"] == ["LTSS-NOT-THIS-MONTH"]
    url = f"/v1/determinations/{decided['determination_id']}/notice"
    shown = api.get(url, params={"language": "en"}, headers=worker)
    assert shown.status_code == 200, shown.text
    [reason] = next(s for s in shown.json()["sections"] if s["id"] == "reasons")["passages"]
    assert reason["reason_code"] == "LTSS-NOT-THIS-MONTH"
    assert any("210-RICR-50-00-1" in s["source"] for s in reason["sources"])


# -- the notice of adverse action (#44) ----------------------------------------------------


def test_losing_the_level_of_care_takes_effect_only_once_the_notice_is_given_in_time(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 431.210(e), 431.211: a later assessment that finds a lower level of care fails a
    month LTSS already covers. That is no longer refused outright (``would_end_coverage``); it
    gets the notice of adverse action, and coverage stands until the household is told, at least
    15 days ahead (#44, ``medicaid.adverse_action_days``)."""
    created = file(api, worker, body())
    application = created["application_id"]
    ann = uuid.UUID(created["people"][0]["person_id"])
    verify_all(db_session)
    approved = decide(api, worker, application)
    assert approved["outcome"] == "pass"
    level = db_session.scalar(
        select(PersonFact).where(
            PersonFact.person_id == ann, PersonFact.fact_type_code == "level_of_care"
        )
    )
    assert level is not None
    said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=FILED)
    PersonFactService(db_session).correct(
        level.fact_id,
        {"level": "preventive", "assessed_by": "eohhs", "assessed_on": "2026-11-10"},
        said,
    )
    db_session.commit()
    verify_all(db_session)
    failed = decide(api, worker, application)
    assert failed["outcome"] == "fail"
    assert failed["reason_codes"] == ["LTSS-NO-LEVEL-OF-CARE"]
    url = f"/v1/determinations/{failed['determination_id']}/notice"
    shown = api.get(f"{url}?language=en", headers=worker)
    assert shown.status_code == 200, shown.text
    out = shown.json()
    assert out["kind"] == "termination"
    assert out["waits"] is True
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    effective = date.fromisoformat(out["effective_on"])
    assert effective >= today + timedelta(days=15)
    # Giving it before the household has its full notice period is refused.
    soon = today + timedelta(days=10)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, soon=soon: soon)
    too_late = api.post(
        f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker
    )
    assert too_late.status_code == 422, too_late.text
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert {s.eligibility_group for s in segments} == {"ltss"}  # still nothing taken away
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)
    in_time = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert in_time.status_code == 201, in_time.text
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert len(segments) == 1
    assert segments[0].eligibility_group == "ltss"
    assert segments[0].period.upper == far
    assert segments[0].ended_by_determination_id == uuid.UUID(failed["determination_id"])
