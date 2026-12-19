"""Asking state wage data and SSA about the people on an MSP, EAD or LTSS application, and
comparing what they found with the income reported (#43):
docs/architecture/msp-application.md#electronic-income-checks. The rule is tested in
api/golden/abd/income_compatibility.yaml, api/golden/msp/application.yaml and
api/golden/ltss/application.yaml. EAD is tested in full, the other programs for having the
endpoint.
"""

import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.facts import PersonFact
from app.services import ssi_income
from app.services.benefit_data import (
    BenefitDataRefusedError,
    BenefitsFound,
    SyntheticBenefitData,
    get_benefit_data_client,
)
from app.services.facts import current_attributes
from app.services.income_data import IncomeFound, SyntheticIncomeData, get_income_data_client
from tests.auth_helpers import bearer
from tests.test_ead_applications import (
    URL,
    Body,
    Mint,
    _income,
    _person,
    body,
    decide,
    file,
    reviewed,
    worker,
)
from tests.test_ltss_applications import body as ltss_body
from tests.test_msp_applications import body as msp_body
from tests.test_ssi_assets import ANN, ANN_DIGITS, Recorder, rules

pytestmark = pytest.mark.db

__all__ = ["reviewed", "worker"]  # fixtures, used by name


@pytest.fixture
def ssa() -> Iterator[SyntheticBenefitData]:
    """The synthetic benefit data the API asks, emptied after each test."""
    client = get_benefit_data_client()
    assert isinstance(client, SyntheticBenefitData)
    yield client
    client.records.clear()
    client.asked = 0


@pytest.fixture
def wages() -> Iterator[SyntheticIncomeData]:
    client = get_income_data_client()
    assert isinstance(client, SyntheticIncomeData)
    yield client
    client.records.clear()
    client.asked = 0


def ann(**more: Any) -> Body:
    """Ann, over 65, applies alone with Social Security of $1,100, as she says, and no
    resources."""
    return body(people=[_person("ann", ssn=ANN)], resources=[], **more)


def check(api: TestClient, worker: dict[str, str], application: str, url: str = URL) -> Any:
    response = api.post(f"{url}/{application}/income-check", headers=worker)
    assert response.status_code == 200, response.text
    return response.json()


def facts(db_session: Session, code: str) -> list[PersonFact]:
    return list(
        db_session.scalars(select(PersonFact).where(PersonFact.fact_type_code == code)).all()
    )


def test_social_security_close_to_what_ssa_pays_is_accepted(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    ssa: SyntheticBenefitData,
    wages: SyntheticIncomeData,
    db_session: Session,
) -> None:
    application = file(api, worker, ann())["application_id"]
    assert decide(api, worker, application)[0]["outcome"] == "pending_verification"
    ssa.records[ANN_DIGITS] = BenefitsFound(social_security=Decimal("1120.00"))
    assert check(api, worker, application) == {"asked": 1, "without_ssn": 0}
    assert (ssa.asked, wages.asked) == (1, 1)
    [paid] = facts(db_session, "benefit_data")
    assert current_attributes(paid) | {"asked_on": None} == {
        "social_security": "1120.00",
        "ssi": "0",
        "asked_on": None,
    }
    assert paid.source is EvidenceSource.SSA_SVES
    assert paid.verification_status is VerificationStatus.VERIFIED
    [earned] = facts(db_session, "income_data")
    # The wage data found nothing: none, from the State's own records.
    assert current_attributes(earned)["monthly_amount"] == "0"
    assert earned.source is EvidenceSource.SWICA
    [decided] = decide(api, worker, application)
    assert decided["outcome"] == "pass"
    assert "abd.income_compatibility" in rules(decided)


def test_wages_found_over_the_limit_wait_for_pay_stubs(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    ssa: SyntheticBenefitData,
    wages: SyntheticIncomeData,
    db_session: Session,
) -> None:
    said = ann(
        income=[_income("ann", "300.00", "wages"), _income("ann", "500.00")],
    )
    created = file(api, worker, said)
    application = created["application_id"]
    ssa.records[ANN_DIGITS] = BenefitsFound(social_security=Decimal("500.00"))
    wages.records[ANN_DIGITS] = IncomeFound(Decimal("3000.00"), "work_number")
    check(api, worker, application)
    [earned] = facts(db_session, "income_data")
    assert earned.source is EvidenceSource.WORK_NUMBER
    [waiting] = decide(api, worker, application)
    assert waiting["outcome"] == "pending_verification"
    proof = {"person_id": created["people"][0]["person_id"]}
    assert (
        api.post(f"{URL}/{application}/income-proof", json=proof, headers=worker).status_code == 204
    )
    # Pay stubs prove the $300 she reported; what was found isn't compared again.
    assert decide(api, worker, application)[0]["outcome"] == "pass"


def test_a_spouse_whose_income_counts_must_be_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, ssa: SyntheticBenefitData
) -> None:
    said = body(
        people=[_person("ann", ssn="900-12-3466"), _person("bob", n=1, applying=False)],
        spouse="bob",
        income=[_income("ann", "900.00"), _income("bob", "200.00")],
        resources=[],
    )
    created = file(api, worker, said)
    ssa.records["900123466"] = BenefitsFound(social_security=Decimal("900.00"))
    assert check(api, worker, created["application_id"]) == {"asked": 1, "without_ssn": 1}
    # Bob's income is deemed and nobody asked about it: nothing is compared.
    [decided] = decide(api, worker, created["application_id"])
    assert decided["outcome"] == "pending_verification"
    assert "abd.income_compatibility" not in rules(decided)


def test_production_never_asks_the_synthetic_data(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    ssa: SyntheticBenefitData,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = file(api, worker, ann())["application_id"]
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    response = api.post(f"{URL}/{application}/income-check", headers=worker)
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "refused"
    assert ssa.asked == 0
    assert not facts(db_session, "benefit_data") and not facts(db_session, "income_data")


def test_the_synthetic_benefit_data_takes_no_real_number() -> None:
    data = SyntheticBenefitData()
    with pytest.raises(BenefitDataRefusedError, match="only synthetic") as refused:
        data.benefits("123456789")  # outside the synthetic ranges, as a real one would be
    assert "123" not in str(refused.value)
    assert data.asked == 0


def test_each_program_asks_only_about_its_own_applications(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    ssa: SyntheticBenefitData,
    mint: Mint,
) -> None:
    for url, said in (("/v1/msp/applications", msp_body()), ("/v1/ltss/applications", ltss_body())):
        created = api.post(url, json=said, headers=worker).json()
        application = created["application_id"]
        assert api.post(f"{URL}/{application}/income-check", headers=worker).status_code == 404
        nobody = {"asked": 0, "without_ssn": len(created["people"])}
        assert check(api, worker, application, url) == nobody
    assert api.post(f"{URL}/{uuid.uuid4()}/income-check", headers=worker).status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    application = file(api, worker, ann())["application_id"]
    assert api.post(f"{URL}/{application}/income-check", headers=auditor).status_code == 403


def test_logs_name_nobody(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    ssa: SyntheticBenefitData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = file(api, worker, ann())["application_id"]
    ssa.records[ANN_DIGITS] = BenefitsFound(social_security=Decimal("1120.00"))
    logged = Recorder()
    monkeypatch.setattr(ssi_income, "log", logged)
    check(api, worker, application)
    assert logged.events == [("ssi_income_checked", {"application_id": application})]


@pytest.mark.parametrize(
    ("paid", "why"),
    [
        (BenefitsFound(social_security=Decimal("3000.00")), "over the income limit"),
        (BenefitsFound(social_security=Decimal("1100.00"), ssi=Decimal("50.00")), "on SSI"),
    ],
)
def test_what_ssa_pays_decides_on_data(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    ssa: SyntheticBenefitData,
    paid: BenefitsFound,
    why: str,
) -> None:
    """Eligible on the $1,100 she reported, but not on what SSA pays: $3,000 a month is over
    the limit, and SSI brings Medicaid on its own. Her award letter is needed."""
    application = file(api, worker, ann())["application_id"]
    ssa.records[ANN_DIGITS] = paid
    check(api, worker, application)
    [decided] = decide(api, worker, application)
    assert decided["outcome"] == "pending_verification", why
    assert "abd.income_compatibility" in rules(decided)
