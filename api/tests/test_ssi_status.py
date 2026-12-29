"""Citizenship and immigration status on MSP, EAD and LTSS applications (#43): the rule of
``app.rules.programs.medicaid.status``, and the check, proof and answers after filing. All people
are synthetic."""

import uuid
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.determinations import Determination
from app.models.status import ImmigrationStatus, ImmigrationStatusFact
from app.notices.snap import RHODE_ISLAND
from app.services.determinations import DeterminationService
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.status_data import StatusFound, SyntheticStatusData, get_status_data_client
from tests import test_ead_applications as ead
from tests import test_ltss_applications as ltss
from tests import test_msp_applications as msp
from tests.auth_helpers import bearer

pytestmark = pytest.mark.db

reviewed = msp.reviewed
registered = msp.registered
Body = dict[str, Any]
SSN, DIGITS = "900-23-4567", "900234567"  # synthetic: area 9xx, group 01-49
SPOUSE_SSN = "900-23-4568"
KINDS: dict[str, Callable[..., Body]] = {"msp": msp.body, "ead": ead.body, "ltss": ltss.body}


@pytest.fixture
def worker(mint: Callable[..., str]) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


@pytest.fixture
def sources() -> Iterator[SyntheticStatusData]:
    client = get_status_data_client()
    assert isinstance(client, SyntheticStatusData)
    client.records.clear()
    client.asked = 0
    yield client
    client.records.clear()
    client.asked = 0


def said(kind: str, **about: Any) -> Body:
    """The program's usual application, with more said about the applicant."""
    body = KINDS[kind]()
    body["people"][0] |= about
    return body


def file(api: TestClient, worker: dict[str, str], kind: str, body: Body) -> tuple[str, str]:
    response = api.post(f"/v1/{kind}/applications", json=body, headers=worker)
    assert response.status_code == 201, response.text
    created = response.json()
    who = next(p["person_id"] for p in created["people"] if p["ref"] == body["applicant"])
    return created["application_id"], who


def decide(api: TestClient, worker: dict[str, str], kind: str, application: str) -> Body:
    url = f"/v1/{kind}/applications/{application}/determine"
    response = api.post(url, json={"month": "2026-12-01"}, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()["determinations"][0]  # type: ignore[no-any-return]


def current(session: Session, who: str) -> ImmigrationStatusFact:
    return session.scalars(
        select(ImmigrationStatusFact).where(
            ImmigrationStatusFact.person_id == uuid.UUID(who),
            func.upper_inf(ImmigrationStatusFact.recorded_period),
        )
    ).one()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("about", "code"),
    [
        ({"citizenship_status": "undocumented"}, "MAGI-IMMIGRATION-STATUS"),
        ({"citizenship_status": "refugee"}, "MAGI-IMMIGRATION-STATUS"),
        (
            {"citizenship_status": "lawful_permanent_resident", "status_since": "2024-05-20"},
            "MAGI-FIVE-YEAR-WAIT",
        ),
    ],
)
def test_a_status_that_is_not_eligible_is_refused_in_every_program(
    api: TestClient, worker: dict[str, str], reviewed: None, kind: str, about: Body, code: str
) -> None:
    application, _ = file(api, worker, kind, said(kind, **about))
    decided = decide(api, worker, kind, application)
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == [code]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "about",
    [
        {"citizenship_status": "lawful_permanent_resident", "status_since": "2015-05-20"},
        {
            "citizenship_status": "lawful_permanent_resident",
            "status_since": "2024-05-20",
            "prior_status": "refugee",
        },
        {
            "citizenship_status": "lawful_permanent_resident",
            "status_since": "2024-05-20",
            "military_connection": True,
        },
        {"citizenship_status": "cofa_migrant"},
    ],
)
def test_an_eligible_status_counts_while_it_is_being_proved(
    api: TestClient, worker: dict[str, str], reviewed: None, kind: str, about: Body
) -> None:
    application, _ = file(api, worker, kind, said(kind, **about))
    decided = decide(api, worker, kind, application)
    assert decided["outcome"] != "fail"
    assert decided["reason_codes"] == []
    assert decided["values"]["reasonable_opportunity"] is True


@pytest.mark.parametrize("kind", ["msp", "ltss"])
def test_a_citizen_on_medicare_is_never_asked_for_papers(
    api: TestClient, worker: dict[str, str], reviewed: None, kind: str
) -> None:
    """42 CFR 435.406(a)(1)(iii)(B)."""
    application, _ = file(api, worker, kind, said(kind))
    decided = decide(api, worker, kind, application)
    assert "reasonable_opportunity" not in decided["values"]


def test_a_citizen_without_medicare_proves_it_and_a_noncitizen_on_medicare_does_too(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    application, _ = file(api, worker, "ead", said("ead"))
    assert decide(api, worker, "ead", application)["values"]["reasonable_opportunity"] is True
    resident = {"citizenship_status": "lawful_permanent_resident", "status_since": "2015-05-20"}
    application, _ = file(api, worker, "msp", said("msp", **resident))
    assert decide(api, worker, "msp", application)["values"]["reasonable_opportunity"] is True


def test_a_citizen_on_ssi_is_never_asked_for_papers(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    body = said("ead") | {"income": [ead._income("ann", "500.00", "ssi")]}
    application, _ = file(api, worker, "ead", body)
    assert "reasonable_opportunity" not in decide(api, worker, "ead", application)["values"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_permanent_resident_who_gave_no_date_is_asked_for_it_never_denied(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    kind: str,
) -> None:
    resident = {"citizenship_status": "lawful_permanent_resident"}
    application, who = file(api, worker, kind, said(kind, **resident))
    decided = decide(api, worker, kind, application)
    assert decided["outcome"] == "unknown"
    assert decided["reason_codes"] == []
    answer = f"/v1/{kind}/applications/{application}/status-answer"
    told = {"person_id": who, **resident, "status_since": "2015-05-20"}
    assert api.post(answer, json=told, headers=worker).status_code == 204
    assert current(db_session, who).status_granted_on == date(2015, 5, 20)
    assert decide(api, worker, kind, application)["outcome"] != "unknown"


@pytest.mark.parametrize("kind", KINDS)
def test_the_sources_confirm_a_status_or_its_days_to_prove_it_begin(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    sources: SyntheticStatusData,
    db_session: Session,
    kind: str,
) -> None:
    about = {
        "ssn": SSN,
        "citizenship_status": "lawful_permanent_resident",
        "status_since": "2015-05-20",
    }
    application, who = file(api, worker, kind, said(kind, **about))
    check = f"/v1/{kind}/applications/{application}/status-check"
    counts = {"asked": 1, "confirmed": 0, "without_ssn": 0}
    assert api.post(check, headers=worker).json() == counts
    ends = datetime.now(RHODE_ISLAND).date() + timedelta(days=95)
    decided = decide(api, worker, kind, application)
    assert decided["values"]["reasonable_opportunity_ends"] == ends.isoformat()
    sources.records[DIGITS] = StatusFound(
        ImmigrationStatus.LAWFUL_PERMANENT_RESIDENT, date(2015, 5, 20)
    )
    assert api.post(check, headers=worker).json() == counts | {"confirmed": 1}
    assert current(db_session, who).source is EvidenceSource.FDSH_VLP
    assert "reasonable_opportunity" not in decide(api, worker, kind, application)["values"]
    # Proved: an answer never writes over it.
    told = {"person_id": who, "citizenship_status": "us_citizen"}
    url = f"/v1/{kind}/applications/{application}"
    refused = api.post(f"{url}/status-answer", json=told, headers=worker)
    assert refused.status_code == 409
    assert refused.json()["detail"][0]["type"] == "already_proved"
    proof = api.post(f"{url}/status-proof", json={"person_id": who}, headers=worker)
    assert proof.status_code == 409


@pytest.mark.parametrize("kind", KINDS)
def test_documents_prove_a_status(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, kind: str
) -> None:
    application, who = file(api, worker, kind, said(kind))
    url = f"/v1/{kind}/applications/{application}/status-proof"
    assert api.post(url, json={"person_id": who}, headers=worker).status_code == 204
    assert current(db_session, who).verification_status is VerificationStatus.VERIFIED


def test_nobody_asks_about_a_spouse_who_is_not_applying(
    api: TestClient, worker: dict[str, str], reviewed: None, sources: SyntheticStatusData
) -> None:
    """42 CFR 435.907(e): their status is not needed, whatever it is, and decides nothing."""
    body = msp.couple(spouse_applying=False)
    body["people"][0]["ssn"] = SSN
    body["people"][1] |= {"ssn": SPOUSE_SSN, "citizenship_status": "undocumented"}
    application, _ = file(api, worker, "msp", body)
    check = f"/v1/msp/applications/{application}/status-check"
    assert api.post(check, headers=worker).json()["asked"] == 1
    assert sources.asked == 1
    decided = decide(api, worker, "msp", application)
    assert "MAGI-IMMIGRATION-STATUS" not in decided["reason_codes"]
    assert "undocumented" not in str(decided["trace"])
    spouse = next(
        p["person_id"]
        for p in api.get(f"/v1/msp/applications/{application}", headers=worker).json()["people"]
        if p["ref"] == "bo"
    )
    told = {"person_id": spouse, "citizenship_status": "us_citizen"}
    url = f"/v1/msp/applications/{application}/status-answer"
    assert api.post(url, json=told, headers=worker).status_code == 404


def test_a_spouse_who_is_not_applying_need_not_say_but_whoever_applies_does(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    body = msp.couple(spouse_applying=False)
    del body["people"][1]["citizenship_status"]
    application, _ = file(api, worker, "msp", body)
    # Only the applicant's status is on record.
    assert db_session.scalar(select(func.count()).select_from(ImmigrationStatusFact)) == 1
    assert decide(api, worker, "msp", application)["outcome"] != "unknown"
    for body in (msp.couple(), msp.body()):
        del body["people"][-1]["citizenship_status"]
        response = api.post("/v1/msp/applications", json=body, headers=worker)
        assert response.status_code == 422
        [problem] = response.json()["detail"]
        assert problem["type"] == "answer_needed"
        assert problem["loc"][-1] == "citizenship_status"


def test_someone_expecting_a_baby_is_covered_whatever_their_status(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """210-RICR-10-00-3 section 3.7(C), (D)."""
    application, who = file(
        api,
        worker,
        "ltss",
        said("ltss", citizenship_status="undocumented", birth_date="1996-04-02"),
    )
    code = "MAGI-IMMIGRATION-STATUS"
    assert code in decide(api, worker, "ltss", application)["reason_codes"]
    PersonFactService(db_session).record(
        uuid.UUID(who),
        "pregnancy",
        {"expected_due_date": "2027-03-01", "number_expected": 1},
        Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=ltss.FILED),
        ltss.FILED,
    )
    db_session.commit()
    assert code not in decide(api, worker, "ltss", application)["reason_codes"]


def test_each_spouse_is_decided_on_their_own_status(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    body = msp.couple()
    body["people"][1]["citizenship_status"] = "undocumented"
    application, _ = file(api, worker, "msp", body)
    url = f"/v1/msp/applications/{application}/determine"
    response = api.post(url, json={"month": "2026-12-01"}, headers=worker)
    ann, bo = response.json()["determinations"]
    assert ann["outcome"] == "pending_verification"
    assert bo["reason_codes"] == ["MAGI-IMMIGRATION-STATUS"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_decision_with_a_status_replays_the_same(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, kind: str
) -> None:
    application, _ = file(api, worker, kind, said(kind))
    decided = decide(api, worker, kind, application)
    row = db_session.scalars(select(Determination)).one()
    assert "immigration" in row.input_snapshot
    assert decided["outcome"] == row.outcome
    assert DeterminationService(db_session).replay(row.id).identical


@pytest.mark.parametrize("kind", KINDS)
def test_what_contradicts_itself_is_refused(
    api: TestClient, worker: dict[str, str], reviewed: None, kind: str
) -> None:
    for about in (
        {"status_since": "2015-05-20"},  # of a citizen
        {"citizenship_status": "lawful_permanent_resident", "status_since": "2030-01-01"},
        {"citizenship_status": "parolee", "prior_status": "refugee"},
    ):
        response = api.post(f"/v1/{kind}/applications", json=said(kind, **about), headers=worker)
        assert response.status_code == 422, about
        assert response.json()["detail"][0]["loc"][:3] == ["body", "people", 0]
    application, who = file(api, worker, kind, said(kind))
    told = {"person_id": who, "citizenship_status": "us_citizen", "status_since": "2015-05-20"}
    url = f"/v1/{kind}/applications/{application}/status-answer"
    assert api.post(url, json=told, headers=worker).status_code == 422


@pytest.mark.parametrize("kind", [*KINDS, "magi"])
def test_only_those_who_record_evidence_may(
    api: TestClient, mint: Callable[..., str], registered: None, kind: str
) -> None:
    assister = bearer(mint(sub="assister-0001", roles=("assister",)))
    told = {"person_id": str(uuid.uuid4())}
    url = f"/v1/{kind}/applications/{uuid.uuid4()}"
    answer = told | {"citizenship_status": "us_citizen"}
    assert api.post(f"{url}/status-check", headers=assister).status_code == 403
    assert api.post(f"{url}/status-proof", json=told, headers=assister).status_code == 403
    assert api.post(f"{url}/status-answer", json=answer, headers=assister).status_code == 403
