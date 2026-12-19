"""Asking an asset verification system about the people on an MSP, EAD or LTSS application, and
comparing what it found with the resources reported (#43):
docs/architecture/msp-application.md#electronic-asset-checks. The rule is tested in
api/golden/abd/resource_compatibility.yaml and api/golden/msp/application.yaml. EAD is tested in
full, the other programs for having the endpoint.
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
from app.models.person import IdentifierType
from app.services import ssi_assets
from app.services.asset_data import (
    AccountFound,
    AssetDataRefusedError,
    SyntheticAssetData,
    get_asset_data_client,
)
from app.services.facts import current_attributes
from app.services.person import PersonService
from tests.auth_helpers import bearer
from tests.test_ead_applications import (
    FILED,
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

pytestmark = pytest.mark.db

__all__ = ["reviewed", "worker"]  # fixtures, used by name

ANN = "900-12-3456"  # synthetic: area 9xx, group 01-49
ANN_DIGITS = "900123456"
BOB = "900-12-3457"
OTHER_ANN = "900-12-3458"  # another couple: a number has one owner
OTHER_ANN_DIGITS = "900123458"
BOB_DIGITS = "900123457"


@pytest.fixture
def avs() -> Iterator[SyntheticAssetData]:
    """The synthetic asset data the API asks, emptied after each test."""
    client = get_asset_data_client()
    assert isinstance(client, SyntheticAssetData)
    yield client
    client.records.clear()
    client.asked = 0


def ann(**more: Any) -> Body:
    """Ann, over 65, applies alone: Social Security of $1,100 and $2,400 in savings, as she
    says (the EAD limit is $4,000)."""
    return body(people=[_person("ann", ssn=ANN)], **more)


def check(api: TestClient, worker: dict[str, str], application: str, url: str = URL) -> Any:
    response = api.post(f"{url}/{application}/asset-check", headers=worker)
    assert response.status_code == 200, response.text
    return response.json()


def income_proved(api: TestClient, worker: dict[str, str], created: dict[str, Any]) -> None:
    for person in created["people"]:
        proof = {"person_id": person["person_id"]}
        api.post(f"{URL}/{created['application_id']}/income-proof", json=proof, headers=worker)


def found(balance: str, account: str = "a1") -> AccountFound:
    return AccountFound(account=account, balance=Decimal(balance))


def rules(decided: dict[str, Any]) -> set[str]:
    """Every rule applied in a decision."""
    seen: set[str] = set()

    def walk(node: dict[str, Any]) -> None:
        if node.get("rule"):
            seen.add(node["rule"]["id"])
        for child in node.get("children", []):
            walk(child)

    walk(decided["trace"])
    return seen


def test_savings_close_to_what_was_found_are_accepted(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    avs: SyntheticAssetData,
    db_session: Session,
) -> None:
    created = file(api, worker, ann())
    application = created["application_id"]
    income_proved(api, worker, created)
    [before] = decide(api, worker, application)
    assert before["outcome"] == "pending_verification"  # the savings, as she says
    avs.records[ANN_DIGITS] = [found("2500.00")]
    assert check(api, worker, application) == {"asked": 1, "without_ssn": 0}
    assert avs.asked == 1
    [data] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "asset_data")
    ).all()
    assert current_attributes(data)["balances"] == {"a1": "2500.00"}
    assert data.source is EvidenceSource.AVS
    assert data.verification_status is VerificationStatus.VERIFIED
    [after] = decide(api, worker, application)
    # Both under $4,000: what she said is accepted as reasonably compatible.
    assert after["outcome"] == "pass"
    assert "abd.resource_compatibility" in rules(after)
    assert after["values"]["countable_income"] == "1080.00"  # lifted from the decision again


def test_accounts_found_over_the_limit_wait_for_documents(
    api: TestClient, worker: dict[str, str], reviewed: None, avs: SyntheticAssetData
) -> None:
    created = file(api, worker, ann())
    application = created["application_id"]
    income_proved(api, worker, created)
    avs.records[ANN_DIGITS] = [found("2500.00"), found("3000.00", "a2")]
    check(api, worker, application)
    [waiting] = decide(api, worker, application)
    assert waiting["outcome"] == "pending_verification"
    assert waiting["reason_codes"] == []
    proof = {"person_id": created["people"][0]["person_id"]}
    assert (
        api.post(f"{URL}/{application}/resource-proof", json=proof, headers=worker).status_code
        == 204
    )
    [proved] = decide(api, worker, application)
    # Documents prove the $2,400 she reported; the accounts found aren't compared again.
    assert proved["outcome"] == "pass"


def test_asked_again_the_latest_answer_counts(
    api: TestClient, worker: dict[str, str], reviewed: None, avs: SyntheticAssetData
) -> None:
    created = file(api, worker, ann())
    application = created["application_id"]
    income_proved(api, worker, created)
    avs.records[ANN_DIGITS] = [found("9000.00")]
    check(api, worker, application)
    assert decide(api, worker, application)[0]["outcome"] == "pending_verification"
    avs.records[ANN_DIGITS] = [found("2000.00")]
    check(api, worker, application)
    assert decide(api, worker, application)[0]["outcome"] == "pass"


def _couple(ann_ssn: str, spouse_ssn: str | None) -> Body:
    """Ann applies; Bob, her husband at home, doesn't. Their savings are together."""
    more = {"ssn": spouse_ssn} if spouse_ssn else {}
    return body(
        people=[_person("ann", ssn=ann_ssn), _person("bob", n=1, applying=False, **more)],
        spouse="bob",
        income=[_income("ann", "1100.00")],
        resources=[{"owners": ["ann", "bob"], "type": "savings", "value": "2400.00"}],
    )


def test_a_joint_account_is_one_account_and_the_spouse_must_be_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, avs: SyntheticAssetData
) -> None:
    alone = file(api, worker, _couple(ANN, None))
    income_proved(api, worker, alone)
    avs.records[ANN_DIGITS] = [found("2500.00", "joint")]
    assert check(api, worker, alone["application_id"]) == {"asked": 1, "without_ssn": 1}
    # Bob's resources count and the AVS wasn't asked about him: nothing is compared.
    assert decide(api, worker, alone["application_id"])[0]["outcome"] == "pending_verification"

    both = file(api, worker, _couple(OTHER_ANN, BOB))
    income_proved(api, worker, both)
    # Found under both numbers, the account counts once: $3,500, under the couple's $6,000
    # (twice, $7,000, would be over).
    avs.records[OTHER_ANN_DIGITS] = [found("3500.00", "joint")]
    avs.records[BOB_DIGITS] = [found("3500.00", "joint")]
    assert check(api, worker, both["application_id"]) == {"asked": 2, "without_ssn": 0}
    [decided] = decide(api, worker, both["application_id"])
    assert decided["outcome"] == "pass"


def test_without_a_number_nobody_is_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, avs: SyntheticAssetData
) -> None:
    created = file(api, worker, body())
    assert check(api, worker, created["application_id"]) == {"asked": 0, "without_ssn": 1}
    assert avs.asked == 0


def test_the_number_given_is_kept_as_an_identifier_and_a_wrong_one_refused(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, ann())
    person = uuid.UUID(created["people"][0]["person_id"])
    people = PersonService(db_session)
    [number] = people.identifiers.as_of(FILED, person_id=person, id_type=IdentifierType.SSN)
    assert people.reveal_identifier(number) == ANN_DIGITS
    refused = api.post(URL, json=body(people=[_person("ann", ssn="12-34")]), headers=worker)
    assert refused.status_code == 422
    [problem] = refused.json()["detail"]
    assert problem["type"] == "ssn_invalid"
    assert "12-34" not in refused.text


def test_production_never_asks_the_synthetic_data(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    avs: SyntheticAssetData,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = file(api, worker, ann())["application_id"]
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    response = api.post(f"{URL}/{application}/asset-check", headers=worker)
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "refused"
    assert avs.asked == 0
    assert not db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "asset_data")
    ).all()


def test_the_synthetic_data_takes_no_real_number() -> None:
    data = SyntheticAssetData()
    with pytest.raises(AssetDataRefusedError, match="only synthetic") as refused:
        data.accounts("123456789")  # outside the synthetic ranges, as a real one would be
    assert "123" not in str(refused.value)
    assert data.asked == 0


def test_each_program_asks_only_about_its_own_applications(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    avs: SyntheticAssetData,
    mint: Mint,
) -> None:
    for url, said in (("/v1/msp/applications", msp_body()), ("/v1/ltss/applications", ltss_body())):
        created = api.post(url, json=said, headers=worker).json()
        application = created["application_id"]
        assert api.post(f"{URL}/{application}/asset-check", headers=worker).status_code == 404
        assert check(api, worker, application, url) == {
            "asked": 0,
            "without_ssn": len(created["people"]),
        }
    assert api.post(f"{URL}/{uuid.uuid4()}/asset-check", headers=worker).status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    application = file(api, worker, ann())["application_id"]
    assert api.post(f"{URL}/{application}/asset-check", headers=auditor).status_code == 403


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def info(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))


def test_logs_name_nobody(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    avs: SyntheticAssetData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = file(api, worker, ann())["application_id"]
    avs.records[ANN_DIGITS] = [found("2500.00")]
    logged = Recorder()
    monkeypatch.setattr(ssi_assets, "log", logged)
    check(api, worker, application)
    assert logged.events == [("assets_checked", {"application_id": application})]


def test_a_decision_that_fails_anyway_compares_nothing(
    api: TestClient, worker: dict[str, str], reviewed: None, avs: SyntheticAssetData
) -> None:
    created = file(api, worker, ann(income=[_income("ann", "3000.00")]))
    application = created["application_id"]
    income_proved(api, worker, created)
    avs.records[ANN_DIGITS] = [found("2500.00")]
    check(api, worker, application)
    [decided] = decide(api, worker, application)
    assert decided["outcome"] == "fail"  # $3,000 a month is over the income limit
    assert "abd.resource_compatibility" not in rules(decided)
