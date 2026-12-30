"""Electronic income data and reasonable explanations on a MAGI application (#43), through the
API as its own role. The comparison itself is tested in api/golden/magi/compatibility.yaml.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.facts import PersonFact
from app.models.financial import Income
from app.models.person import IdentifierType, PersonIdentifier
from app.notices.snap import RHODE_ISLAND
from app.services import magi_verification
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, current_attributes, sync_registry
from app.services.income_data import (
    IncomeDataRefusedError,
    IncomeFound,
    SyntheticIncomeData,
    get_income_data_client,
)
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
from tests.figures import reviewed_figures
from tests.test_magi_applications import FILED, URL, alone, body

pytestmark = pytest.mark.db

Mint = Callable[..., str]
SSN = "900-12-3456"  # synthetic: area 9xx, group 01-49
DIGITS = "900123456"


@pytest.fixture
def reviewed(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    owner_session.commit()
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


@pytest.fixture
def sources() -> Iterator[SyntheticIncomeData]:
    """The synthetic income data the API asks, emptied after each test."""
    client = get_income_data_client()
    assert isinstance(client, SyntheticIncomeData)
    yield client
    client.records.clear()
    client.asked = 0


def filed(api: TestClient, worker: dict[str, str], **person: Any) -> dict[str, Any]:
    """The father alone, earning $1,330 a month (100% of the 2026 guideline for one), as he
    says it: not proved."""
    said = alone(**person)
    response = api.post(URL, json=said, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def check(api: TestClient, worker: dict[str, str], application: str) -> dict[str, Any]:
    response = api.post(f"{URL}/{application}/income-check", headers=worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def decide(api: TestClient, worker: dict[str, str], application: str) -> dict[str, Any]:
    response = api.post(f"{URL}/{application}/determine", headers=worker)
    assert response.status_code == 201, response.text
    [decided] = response.json()["determinations"]
    return decided  # type: ignore[no-any-return]


def test_a_social_security_number_is_kept_only_encrypted(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = filed(api, worker, ssn=SSN)
    dad = uuid.UUID(created["people"][0]["person_id"])
    [number] = db_session.scalars(
        select(PersonIdentifier).where(
            PersonIdentifier.person_id == dad, PersonIdentifier.id_type == IdentifierType.SSN
        )
    ).all()
    assert DIGITS not in str(number.__dict__)
    shown = api.get(f"{URL}/{created['application_id']}", headers=worker).text
    assert DIGITS not in shown and SSN not in shown


def test_a_number_that_isnt_one_is_refused_without_being_repeated(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    response = api.post(URL, json=alone(ssn="000-00-0000"), headers=worker)
    assert response.status_code == 422
    [problem] = response.json()["detail"]
    assert problem["type"] == "ssn_invalid"
    assert "000-00-0000" not in response.text


def test_income_found_compatible_with_what_was_said_decides_the_application(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticIncomeData,
    db_session: Session,
) -> None:
    created = filed(api, worker, ssn=SSN)
    application = created["application_id"]
    assert decide(api, worker, application)["outcome"] == "pending_verification"
    sources.records[DIGITS] = IncomeFound(Decimal("1500.00"), "work_number")
    assert check(api, worker, application) == {"asked": 1, "found": 1, "without_ssn": 0}
    assert sources.asked == 1
    dad = uuid.UUID(created["people"][0]["person_id"])
    [data] = db_session.scalars(
        select(PersonFact).where(
            PersonFact.person_id == dad, PersonFact.fact_type_code == "income_data"
        )
    ).all()
    assert current_attributes(data)["monthly_amount"] == "1500.00"
    assert data.source is EvidenceSource.WORK_NUMBER
    assert data.verification_status is VerificationStatus.VERIFIED
    decided = decide(api, worker, application)
    # Both under the adult group's $1,835.40: what he said is accepted.
    assert decided["outcome"] == "pass"
    assert decided["values"]["coverage_group"] == "expansion_adult"


def test_no_record_found_is_no_income(
    api: TestClient, worker: dict[str, str], reviewed: None, sources: SyntheticIncomeData
) -> None:
    application = filed(api, worker, ssn=SSN)["application_id"]
    assert check(api, worker, application) == {"asked": 1, "found": 0, "without_ssn": 0}
    assert decide(api, worker, application)["outcome"] == "pass"


def test_a_difference_waits_for_proof_until_explained(
    api: TestClient, worker: dict[str, str], reviewed: None, sources: SyntheticIncomeData
) -> None:
    created = filed(api, worker, ssn=SSN)
    application, dad = created["application_id"], created["people"][0]["person_id"]
    sources.records[DIGITS] = IncomeFound(Decimal("2200.00"), "swica")
    check(api, worker, application)
    waiting = decide(api, worker, application)
    assert waiting["outcome"] == "pending_verification"
    assert waiting["reason_codes"] == []
    said = {"person_id": dad, "explanation": "decrease_in_hours"}
    explained = api.post(f"{URL}/{application}/income-explanation", json=said, headers=worker)
    assert explained.status_code == 204, explained.text
    assert decide(api, worker, application)["outcome"] == "pass"


def test_asked_again_the_newer_answer_counts(
    api: TestClient, worker: dict[str, str], reviewed: None, sources: SyntheticIncomeData
) -> None:
    application = filed(api, worker, ssn=SSN)["application_id"]
    sources.records[DIGITS] = IncomeFound(Decimal("2200.00"), "swica")
    check(api, worker, application)
    sources.records[DIGITS] = IncomeFound(Decimal("1400.00"), "swica")
    check(api, worker, application)
    assert decide(api, worker, application)["outcome"] == "pass"


def test_without_a_number_nobody_is_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, sources: SyntheticIncomeData
) -> None:
    application = filed(api, worker)["application_id"]
    assert check(api, worker, application) == {"asked": 0, "found": 0, "without_ssn": 1}
    assert sources.asked == 0
    assert decide(api, worker, application)["outcome"] == "pending_verification"


def test_only_someone_on_the_application_and_a_known_one(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    application = filed(api, worker)["application_id"]
    missing = uuid.uuid4()
    assert api.post(f"{URL}/{missing}/income-check", headers=worker).status_code == 404
    said = {"person_id": str(uuid.uuid4()), "explanation": "lost_job"}
    stranger = api.post(f"{URL}/{application}/income-explanation", json=said, headers=worker)
    assert stranger.status_code == 404
    unknown = api.post(f"{URL}/{missing}/income-explanation", json=said, headers=worker)
    assert unknown.status_code == 404
    said["explanation"] = "felt_like_it"
    assert (
        api.post(f"{URL}/{application}/income-explanation", json=said, headers=worker).status_code
        == 422
    )


def test_an_auditor_may_not_ask_or_record(
    api: TestClient, worker: dict[str, str], reviewed: None, mint: Mint
) -> None:
    application = filed(api, worker, ssn=SSN)["application_id"]
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    assert api.post(f"{URL}/{application}/income-check", headers=auditor).status_code == 403
    said = {"person_id": str(uuid.uuid4()), "explanation": "lost_job"}
    response = api.post(f"{URL}/{application}/income-explanation", json=said, headers=auditor)
    assert response.status_code == 403


def test_production_never_asks_the_synthetic_data(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticIncomeData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = filed(api, worker, ssn=SSN)["application_id"]
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    response = api.post(f"{URL}/{application}/income-check", headers=worker)
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "refused"
    assert sources.asked == 0


def test_the_synthetic_data_takes_no_real_number() -> None:
    data = SyntheticIncomeData()
    with pytest.raises(IncomeDataRefusedError, match="only synthetic") as refused:
        data.income("123456789")  # outside the synthetic ranges, as a real one would be
    assert "123" not in str(refused.value)
    assert data.asked == 0


def test_logs_name_nobody(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticIncomeData,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    created = filed(api, worker, ssn=SSN)
    application, dad = created["application_id"], created["people"][0]["person_id"]
    sources.records[DIGITS] = IncomeFound(Decimal("2200.00"), "swica")
    check(api, worker, application)
    said = {"person_id": dad, "explanation": "lost_job"}
    api.post(f"{URL}/{application}/income-explanation", json=said, headers=worker)
    written = caplog.text
    for secret in (DIGITS, SSN, "2200", "lost_job", "swica"):
        assert secret not in written


def test_unproved_income_waits_30_days_for_documents_that_prove_it(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticIncomeData,
    db_session: Session,
) -> None:
    created = filed(api, worker, ssn=SSN)
    application, dad = created["application_id"], created["people"][0]["person_id"]
    sources.records[DIGITS] = IncomeFound(Decimal("2200.00"), "swica")
    check(api, worker, application)
    waiting = decide(api, worker, application)
    assert waiting["outcome"] == "pending_verification"
    due = datetime.now(RHODE_ISLAND).date() + timedelta(days=30)
    assert waiting["values"]["documents_due"] == due.isoformat()
    proof = f"{URL}/{application}/income-proof"
    assert api.post(proof, json={"person_id": dad}, headers=worker).status_code == 204
    [wages] = db_session.scalars(
        select(Income).where(
            Income.person_id == uuid.UUID(dad), func.upper_inf(Income.recorded_period)
        )
    ).all()
    assert wages.source is EvidenceSource.DOCUMENT
    assert wages.verification_status is VerificationStatus.VERIFIED
    assert wages.amount == Decimal("1330.00")
    decided = decide(api, worker, application)
    assert decided["outcome"] == "pass"
    assert "documents_due" not in decided["values"]
    again = api.post(proof, json={"person_id": dad}, headers=worker)
    assert again.status_code == 409
    assert again.json()["detail"][0]["type"] == "nothing_to_prove"


def test_after_30_days_income_never_proved_denies(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticIncomeData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = filed(api, worker, ssn=SSN)["application_id"]
    sources.records[DIGITS] = IncomeFound(Decimal("2200.00"), "swica")
    # Noon on a day in Rhode Island: 31 times 24 hours ago is only 30 days there late in the evening
    # when the clocks changed in between.
    checked_day = datetime.now(RHODE_ISLAND).date() - timedelta(days=31)
    asked = datetime.combine(checked_day, time(12), RHODE_ISLAND)

    class Then(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Then":
            return cls.fromtimestamp(asked.timestamp(), tz)

    monkeypatch.setattr(magi_verification, "datetime", Then)
    check(api, worker, application)
    monkeypatch.undo()
    denied = decide(api, worker, application)
    assert denied["outcome"] == "fail"
    assert denied["reason_codes"] == ["MAGI-INCOME-NOT-VERIFIED"]


def test_proof_only_for_someone_on_the_application_with_income(
    api: TestClient, worker: dict[str, str], reviewed: None, mint: Mint
) -> None:
    application = filed(api, worker)["application_id"]
    proof = f"{URL}/{application}/income-proof"
    stranger = {"person_id": str(uuid.uuid4())}
    assert api.post(proof, json=stranger, headers=worker).status_code == 404
    missing = f"{URL}/{uuid.uuid4()}/income-proof"
    assert api.post(missing, json=stranger, headers=worker).status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    assert api.post(proof, json=stranger, headers=auditor).status_code == 403


def test_the_latest_asking_in_the_household_counts_the_days(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """The father was asked about 31 days ago, the rest of the family today: what was found is
    new, so the days to prove the household's income start again today."""
    response = api.post(URL, json=body(), headers=worker)
    assert response.status_code == 201, response.text
    created = response.json()
    application = created["application_id"]
    today = datetime.now(RHODE_ISLAND).date()
    found = Provenance(EvidenceSource.SWICA, VerificationStatus.VERIFIED, reported_on=today)
    facts = PersonFactService(db_session)
    for n, person in enumerate(created["people"]):
        asked = today - timedelta(days=31) if n == 0 else today
        amount = "9000.00" if n == 0 else "0"
        facts.record(
            uuid.UUID(person["person_id"]),
            "income_data",
            {"monthly_amount": amount, "asked_on": asked.isoformat()},
            found,
            FILED,
        )
    db_session.commit()
    decided = api.post(f"{URL}/{application}/determine", headers=worker)
    assert decided.status_code == 201, decided.text
    for each in decided.json()["determinations"]:
        assert each["outcome"] == "pending_verification"
        assert each["values"]["documents_due"] == (today + timedelta(days=30)).isoformat()


def test_data_asked_for_in_the_evening_is_dated_in_rhode_island(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticIncomeData,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At 8 p.m. in Providence it is already tomorrow in UTC; a decision is dated in Rhode
    Island, so the asking that starts the days to prove income is too."""
    application = filed(api, worker, ssn=SSN)["application_id"]
    sources.records[DIGITS] = IncomeFound(Decimal("1500.00"), "work_number")
    evening = datetime(2026, 12, 19, 1, 0, tzinfo=UTC)

    class Then(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Then":
            return cls.fromtimestamp(evening.timestamp(), tz)

    monkeypatch.setattr(magi_verification, "datetime", Then)
    check(api, worker, application)
    [data] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "income_data")
    ).all()
    assert current_attributes(data)["asked_on"] == "2026-12-18"
