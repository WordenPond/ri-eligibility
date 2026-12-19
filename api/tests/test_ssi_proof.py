"""Documents that prove the income and resources of an application decided by the SSI method
(#43): docs/architecture/msp-application.md#proof-of-income-and-resources. MSP, EAD and LTSS
share the endpoints; EAD is tested in full, the others for being there and deciding only their
own applications.
"""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.financial import Income, ResourceOwnership, ResourceValuation
from app.services import application_proof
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

pytestmark = pytest.mark.db

__all__ = ["reviewed", "worker"]  # fixtures, used by name

MSP = "/v1/msp/applications"
LTSS = "/v1/ltss/applications"


def prove(
    api: TestClient,
    worker: dict[str, str],
    application: str,
    what: str,
    person: str,
    url: str = URL,
) -> Any:
    return api.post(f"{url}/{application}/{what}-proof", json={"person_id": person}, headers=worker)


def _couple() -> Body:
    """Ann applies; her husband Bob lives with her and doesn't. They own their savings
    together, Ann a checking account of her own; Bob has a pension."""
    return body(
        people=[_person("ann"), _person("bob", n=1, applying=False)],
        spouse="bob",
        income=[_income("ann", "1100.00"), _income("bob", "300.00", "pension")],
        resources=[
            {"owners": ["ann", "bob"], "type": "savings", "value": "2400.00"},
            {"owners": ["ann"], "type": "checking", "value": "300.00"},
        ],
    )


def test_documents_for_income_and_resources_make_a_pending_decision_pass(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    application = created["application_id"]
    ann = created["people"][0]["person_id"]
    [before] = decide(api, worker, application)
    assert before["outcome"] == "pending_verification"

    assert prove(api, worker, application, "income", ann).status_code == 204
    [income_only] = decide(api, worker, application)
    # The savings are still only what she said.
    assert income_only["outcome"] == "pending_verification"

    assert prove(api, worker, application, "resource", ann).status_code == 204
    [after] = decide(api, worker, application)
    assert after["outcome"] == "pass"

    income = db_session.scalars(
        select(Income)
        .where(Income.person_id == uuid.UUID(ann))
        .order_by(func.lower(Income.recorded_period))
    ).all()
    # What she said stays in the history; the correction has the same amount, proved.
    assert [(r.source, r.verification_status, r.amount) for r in income] == [
        (EvidenceSource.SELF_ATTESTED, VerificationStatus.UNVERIFIED, income[0].amount),
        (EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, income[0].amount),
    ]
    assert income[0].recorded_period.upper is not None and income[1].recorded_period.upper is None
    owned = db_session.scalar(
        select(ResourceOwnership.resource_id).where(ResourceOwnership.person_id == uuid.UUID(ann))
    )
    values = db_session.scalars(
        select(ResourceValuation)
        .where(ResourceValuation.resource_id == owned)
        .order_by(func.lower(ResourceValuation.recorded_period))
    ).all()
    assert [(v.source, v.verification_status) for v in values] == [
        (EvidenceSource.SELF_ATTESTED, VerificationStatus.UNVERIFIED),
        (EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED),
    ]
    assert values[1].fair_market_value == values[0].fair_market_value


def test_what_is_proved_already_is_nothing_to_prove(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body(resources=[]))
    application = created["application_id"]
    ann = created["people"][0]["person_id"]
    assert prove(api, worker, application, "income", ann).status_code == 204
    for what in ("income", "resource"):
        again = prove(api, worker, application, what, ann)
        assert again.status_code == 409, what
        assert again.json()["detail"][0]["type"] == "nothing_to_prove"


def test_a_spouses_documents_prove_what_they_own_and_receive(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, _couple())
    application = created["application_id"]
    ann, bob = (p["person_id"] for p in created["people"])
    assert prove(api, worker, application, "income", bob).status_code == 204
    # Only Bob's pension: Ann's Social Security is still hers to prove.
    proved = {
        (str(r.person_id), r.verification_status)
        for r in db_session.scalars(
            select(Income).where(func.upper(Income.recorded_period).is_(None))
        )
    }
    assert proved == {(ann, VerificationStatus.UNVERIFIED), (bob, VerificationStatus.VERIFIED)}
    # The savings they own together are proved by either of them; Ann's own account only by her.
    assert prove(api, worker, application, "resource", bob).status_code == 204
    assert prove(api, worker, application, "resource", bob).status_code == 409
    assert prove(api, worker, application, "resource", ann).status_code == 204
    assert prove(api, worker, application, "resource", ann).status_code == 409


def test_someone_not_on_it_or_an_unknown_application_is_not_found(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    application = file(api, worker, body())["application_id"]
    other = file(api, worker, body(submission_key=str(uuid.uuid4())))["people"][0]["person_id"]
    for what in ("income", "resource"):
        assert prove(api, worker, application, what, other).status_code == 404
        assert prove(api, worker, str(uuid.uuid4()), what, other).status_code == 404


def test_each_program_proves_only_its_own_applications(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    for url, said in ((MSP, msp_body()), (LTSS, ltss_body())):
        created = api.post(url, json=said, headers=worker).json()
        application = created["application_id"]
        person = created["people"][0]["person_id"]
        # Not an EAD application.
        assert prove(api, worker, application, "income", person).status_code == 404
        assert prove(api, worker, application, "income", person, url).status_code == 204
    ead = file(api, worker, body())
    person = ead["people"][0]["person_id"]
    assert prove(api, worker, ead["application_id"], "income", person, MSP).status_code == 404


def test_an_auditor_cannot_record_proof(
    api: TestClient, worker: dict[str, str], reviewed: None, mint: Mint
) -> None:
    created = file(api, worker, body())
    auditor = bearer(mint(sub="auditor-0001", roles=("auditor",)))
    person = created["people"][0]["person_id"]
    for what in ("income", "resource"):
        response = prove(api, auditor, created["application_id"], what, person)
        assert response.status_code == 403


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def info(self, event: str, **fields: Any) -> None:
        self.events.append((event, fields))


def test_logs_name_nobody(
    api: TestClient, worker: dict[str, str], reviewed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = file(api, worker, body())
    person = created["people"][0]["person_id"]
    logged = Recorder()
    monkeypatch.setattr(application_proof, "log", logged)
    prove(api, worker, created["application_id"], "income", person)
    prove(api, worker, created["application_id"], "resource", person)
    only = {"application_id": created["application_id"]}
    assert logged.events == [("income_proved", only), ("resources_proved", only)]
