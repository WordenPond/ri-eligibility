"""Citizenship and immigration status on a MAGI application (#43), through the API. The rule is
tested in api/golden/magi/immigration.yaml.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.facts import PersonFact
from app.models.status import ImmigrationStatus, ImmigrationStatusFact
from app.notices.snap import RHODE_ISLAND
from app.services import magi_status
from app.services.facts import current_attributes, sync_registry
from app.services.parameters import load_parameters
from app.services.status_data import (
    StatusDataRefusedError,
    StatusFound,
    SyntheticStatusData,
    get_status_data_client,
)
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


def open_inputs(node: dict[str, Any]) -> set[str]:
    """The inputs nobody gave in the steps of ``node`` still undecided."""
    if node["outcome"] != "unknown":
        return set()
    found = {i["name"] for i in node["inputs"] if i["value"] is None and not i["derived_from"]}
    return found.union(*(open_inputs(c) for c in node.get("children", [])))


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
    [waiting] = decide(api, worker, alone(**lpr, military_connection=False))
    assert waiting["outcome"] == "fail"
    assert waiting["reason_codes"] == ["MAGI-FIVE-YEAR-WAIT"]
    # Not said: it would spare the wait, so it is asked, never taken as a no.
    [unsaid] = decide(api, worker, alone(**lpr))
    assert (unsaid["outcome"], unsaid["reason_codes"]) == ("unknown", [])
    assert open_inputs(unsaid["trace"]) == {"military_connection"}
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
        (None, None),
        (ImmigrationStatus.REFUGEE, None),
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


SSN = "900-23-4567"  # synthetic: area 9xx, group 01-49
DIGITS = "900234567"
LPR = {
    "citizenship_status": "lawful_permanent_resident",
    "status_since": "2015-06-01",
    "ssn": SSN,
}


@pytest.fixture
def sources() -> Iterator[SyntheticStatusData]:
    """The synthetic status data the API asks, emptied after each test."""
    client = get_status_data_client()
    assert isinstance(client, SyntheticStatusData)
    yield client
    client.records.clear()
    client.asked = 0


def filed(api: TestClient, worker: dict[str, str], **answers: Any) -> dict[str, Any]:
    response = api.post(URL, json=alone(**answers), headers=worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def check(api: TestClient, worker: dict[str, str], application: str) -> dict[str, Any]:
    response = api.post(f"{URL}/{application}/status-check", headers=worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def determine(api: TestClient, worker: dict[str, str], application: str) -> dict[str, Any]:
    response = api.post(f"{URL}/{application}/determine", headers=worker)
    assert response.status_code == 201, response.text
    [decided] = response.json()["determinations"]
    return decided  # type: ignore[no-any-return]


def test_a_status_the_sources_confirm_is_verified(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    db_session: Session,
) -> None:
    created = filed(api, worker, **LPR)
    application = created["application_id"]
    sources.records[DIGITS] = StatusFound(
        ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT, date(2015, 5, 20)
    )
    assert check(api, worker, application) == {"asked": 1, "confirmed": 1, "without_ssn": 0}
    [status] = db_session.scalars(
        select(ImmigrationStatusFact).where(
            ImmigrationStatusFact.person_id == uuid.UUID(created["people"][0]["person_id"]),
            func.upper_inf(ImmigrationStatusFact.recorded_period),
        )
    ).all()
    assert status.verification_status is VerificationStatus.VERIFIED
    assert status.source is EvidenceSource.FDSH_VLP
    assert status.status_granted_on == date(2015, 5, 20)
    decided = determine(api, worker, application)
    assert "reasonable_opportunity" not in decided["values"]
    # Verified, it isn't asked about again.
    assert check(api, worker, application) == {"asked": 0, "confirmed": 0, "without_ssn": 0}
    assert sources.asked == 1


def test_a_citizen_is_confirmed_by_ssa(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    db_session: Session,
) -> None:
    created = filed(api, worker, ssn=SSN)
    sources.records[DIGITS] = StatusFound(ImmigrationStatus.US_CITIZEN)
    check(api, worker, created["application_id"])
    [status] = db_session.scalars(
        select(ImmigrationStatusFact).where(func.upper_inf(ImmigrationStatusFact.recorded_period))
    ).all()
    assert status.source is EvidenceSource.FDSH_SSA
    assert status.verification_status is VerificationStatus.VERIFIED
    assert status.status_granted_on is None


@pytest.mark.parametrize(
    ("found", "result"),
    [(None, "no_record"), (StatusFound(ImmigrationStatus.PAROLEE), "not_confirmed")],
)
def test_a_status_not_confirmed_counts_during_its_period(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    db_session: Session,
    found: StatusFound | None,
    result: str,
) -> None:
    created = filed(api, worker, **LPR)
    application = created["application_id"]
    if found is not None:
        sources.records[DIGITS] = found
    assert check(api, worker, application) == {"asked": 1, "confirmed": 0, "without_ssn": 0}
    [checked] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "status_check")
    ).all()
    today = datetime.now(RHODE_ISLAND).date()
    assert current_attributes(checked) == {"asked_on": today.isoformat(), "found": result}
    [status] = db_session.scalars(
        select(ImmigrationStatusFact).where(func.upper_inf(ImmigrationStatusFact.recorded_period))
    ).all()
    assert status.status is ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT  # never replaced
    assert status.verification_status is VerificationStatus.UNVERIFIED
    decided = determine(api, worker, application)
    assert decided["values"]["reasonable_opportunity"] is True
    ends = today + timedelta(days=95)
    assert decided["values"]["reasonable_opportunity_ends"] == ends.isoformat()


def test_after_the_period_a_status_never_proved_is_not_enough_until_documents_prove_it(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = filed(api, worker, **LPR)
    application, dad = created["application_id"], created["people"][0]["person_id"]
    asked = datetime.now(UTC) - timedelta(days=96)

    class Then(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Then":
            return cls.fromtimestamp(asked.timestamp(), tz)

    monkeypatch.setattr(magi_status, "datetime", Then)
    check(api, worker, application)
    monkeypatch.undo()
    late = determine(api, worker, application)
    assert late["outcome"] == "fail"
    assert late["reason_codes"] == ["MAGI-STATUS-NOT-VERIFIED"]
    proof = f"{URL}/{application}/status-proof"
    assert api.post(proof, json={"person_id": dad}, headers=worker).status_code == 204
    proved = determine(api, worker, application)
    assert proved["outcome"] == "pending_verification"  # only the income he reported now
    assert proved["reason_codes"] == []
    again = api.post(proof, json={"person_id": dad}, headers=worker)
    assert again.status_code == 409
    assert again.json()["detail"][0]["type"] == "nothing_to_prove"


def test_without_a_number_nobody_is_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, sources: SyntheticStatusData
) -> None:
    application = filed(api, worker)["application_id"]
    assert check(api, worker, application) == {"asked": 0, "confirmed": 0, "without_ssn": 1}
    assert sources.asked == 0


def test_only_a_known_application_and_someone_on_it(
    api: TestClient, worker: dict[str, str], reviewed: None, mint: Mint
) -> None:
    application = filed(api, worker)["application_id"]
    missing = uuid.uuid4()
    assert api.post(f"{URL}/{missing}/status-check", headers=worker).status_code == 404
    stranger = {"person_id": str(uuid.uuid4())}
    for where in (application, missing):
        response = api.post(f"{URL}/{where}/status-proof", json=stranger, headers=worker)
        assert response.status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    assert api.post(f"{URL}/{application}/status-check", headers=auditor).status_code == 403
    response = api.post(f"{URL}/{application}/status-proof", json=stranger, headers=auditor)
    assert response.status_code == 403


def test_production_never_asks_the_synthetic_data(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = filed(api, worker, ssn=SSN)["application_id"]
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    response = api.post(f"{URL}/{application}/status-check", headers=worker)
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "refused"
    assert sources.asked == 0


def test_the_synthetic_data_takes_no_real_number() -> None:
    data = SyntheticStatusData()
    with pytest.raises(StatusDataRefusedError, match="only synthetic") as refused:
        data.status("123456789")  # outside the synthetic ranges, as a real one would be
    assert "123" not in str(refused.value)
    assert data.asked == 0


def test_logs_name_nobody(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    created = filed(api, worker, **LPR)
    application, dad = created["application_id"], created["people"][0]["person_id"]
    check(api, worker, application)
    api.post(f"{URL}/{application}/status-proof", json={"person_id": dad}, headers=worker)
    written = caplog.text
    for secret in (DIGITS, SSN, "lawful_permanent_resident", "no_record", "2015-06-01"):
        assert secret not in written


def test_a_check_in_the_evening_is_dated_in_rhode_island(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """At 8 p.m. in Providence it is already tomorrow in UTC; a decision is dated in Rhode
    Island, so the check that starts its period is too."""
    application = filed(api, worker, **LPR)["application_id"]
    evening = datetime(2026, 12, 19, 1, 0, tzinfo=UTC)

    class Then(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Then":
            return cls.fromtimestamp(evening.timestamp(), tz)

    monkeypatch.setattr(magi_status, "datetime", Then)
    check(api, worker, application)
    [checked] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "status_check")
    ).all()
    assert current_attributes(checked)["asked_on"] == "2026-12-18"
