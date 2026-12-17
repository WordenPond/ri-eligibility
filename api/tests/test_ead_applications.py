"""Recording an application for Medicaid for elders and adults with disabilities and deciding it
from the evidence (#231), through the API as its own role. The rule itself is tested in
api/golden/abd/. What this application shares with the Medicare Savings Program one (retries,
merged people, figures nobody reviewed, the rules in force) is tested in test_msp_applications.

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

from app.db.temporal import VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.models.financial import Income
from app.models.status import DisabilityFact, DisabilitySource, DisabilityType
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.services import medicaid_changes
from app.services.determinations import DeterminationService
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.figures import reviewed_figures

pytestmark = pytest.mark.db

URL = "/v1/ead/applications"
FILED = date(2026, 11, 4)
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]


def _people(household: str) -> list[dict[str, Any]]:
    """People of the generated synthetic households (python -m app.synthetic): ``hh005`` the
    older couple, ``hh011`` an adult under 65 living alone."""
    households = json.loads(FIXTURES.read_text())["households"]
    found = next(h for h in households if h["household_ref"] == household)
    return found["people"]  # type: ignore[no-any-return]


def _person(
    ref: str, household: str = "hh005", n: int = 0, *, applying: bool = True, **more: Any
) -> Body:
    p = _people(household)[n]
    return {
        "ref": ref,
        "given_name": p["given_name"],
        "family_name": p["family_name"],
        "birth_date": p["date_of_birth"],
        "citizenship_status": "us_citizen",
        "disabled": False,
        "applying": applying,
        "findings": [],
    } | more


def _income(person: str, amount: str, kind: str = "social_security") -> Body:
    return {"person": person, "type": kind, "amount": amount, "frequency": "monthly"}


def body(**changes: Any) -> Body:
    """Ann, over 65, applies alone, with Social Security and some savings."""
    return {
        "application_date": FILED.isoformat(),
        "applicant": "ann",
        "people": [_person("ann")],
        "spouse": None,
        "income": [_income("ann", "1100.00")],
        "resources": [{"owners": ["ann"], "type": "savings", "value": "2400.00"}],
    } | changes


def under_65(*findings: Body, disabled: bool = False) -> Body:
    """Cy, under 65, applies alone."""
    return body(
        applicant="cy",
        people=[_person("cy", "hh011", findings=list(findings), disabled=disabled)],
        income=[_income("cy", "1100.00")],
        resources=[],
    )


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


def decide(
    api: TestClient, worker: dict[str, str], application: str, **how: Any
) -> list[dict[str, Any]]:
    response = api.post(f"{URL}/{application}/determine", json=how or None, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()["determinations"]  # type: ignore[no-any-return]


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


def test_one_person_is_decided_from_what_the_application_says(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    [decided] = decide(api, worker, created["application_id"])

    assert decided["program"] == Program.NON_MAGI_MEDICAID
    assert decided["rule_id"] == "abd.ead_application"
    assert decided["dates"]["application_date"] == "2026-11-04"
    assert decided["dates"]["benefit_month"] == "2026-11-01"
    # What the person said, not proved yet.
    assert decided["outcome"] == "pending_verification"
    assert decided["values"]["countable_income"] == "1080.00"
    used = inputs(decided)
    assert used["income_1_social_security"] == "1100.00"
    assert used["receives_ssi"] is False
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    assert str(row.person_id) == created["people"][0]["person_id"]
    assert DeterminationService(db_session).replay(row.id).identical


def test_age_is_taken_on_the_last_day_of_the_month(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    born = date.fromisoformat(_people("hh005")[0]["date_of_birth"])
    created = file(api, worker, body())
    # The month of the birthday, after the first of the month.
    month = date(FILED.year + 1, born.month, 1)
    [decided] = decide(api, worker, created["application_id"], month=month.isoformat())
    assert inputs(decided)["age"] == month.year - born.year


def test_ssi_reported_means_medicaid_through_ssi(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body(income=[_income("ann", "994.00", "ssi")]))
    [decided] = decide(api, worker, created["application_id"])
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["EAD-RECEIVES-SSI"]


@pytest.mark.parametrize(
    ("findings", "disabled", "outcome"),
    [
        # SSA's finding binds; as the applicant reports it, it is waiting for proof.
        ([{"type": "disabled", "found_by": "ssa"}], False, "pending_verification"),
        ([{"type": "blind", "found_by": "state_review_team"}], False, "pending_verification"),
        # Only what the person says: waiting for the State's review team.
        ([], True, "unknown"),
        ([{"type": "disabled", "found_by": "physician_statement"}], False, "unknown"),
        # Under 65, neither blind nor disabled.
        ([], False, "fail"),
    ],
)
def test_under_65_a_finding_of_ssa_or_the_review_team_counts(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    findings: list[Body],
    disabled: bool,
    outcome: str,
) -> None:
    created = file(api, worker, under_65(*findings, disabled=disabled))
    [decided] = decide(api, worker, created["application_id"])
    assert decided["outcome"] == outcome
    if outcome == "fail":
        assert decided["reason_codes"] == ["EAD-NOT-AGED-BLIND-DISABLED"]


def test_a_finding_the_applicant_reports_waits_for_its_proof(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = under_65({"type": "disabled", "found_by": "ssa"}) | {"income": []}
    [decided] = decide(api, worker, file(api, worker, said)["application_id"])
    # Nothing else to prove: only the finding is waiting.
    assert decided["outcome"] == "pending_verification"


def test_a_binding_finding_counts_over_what_the_person_says(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = under_65({"type": "disabled", "found_by": "ssa"}, disabled=True)
    created = file(api, worker, said)
    cy = uuid.UUID(created["people"][0]["person_id"])
    [decided] = decide(api, worker, created["application_id"])
    assert decided["outcome"] == "pending_verification"
    assert inputs(decided)["disabled"] is True
    found = {
        (row.disability_type, row.determined_by)
        for row in db_session.scalars(select(DisabilityFact).where(DisabilityFact.person_id == cy))
    }
    assert found == {
        (DisabilityType.DISABLED, DisabilitySource.SSA),
        (DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED),
    }


def _with_spouse(spouse_applying: bool) -> Body:
    return body(
        people=[_person("ann"), _person("bo", n=1, applying=spouse_applying)],
        spouse="bo",
        income=[_income("ann", "1000.00"), _income("bo", "900.00")],
        resources=[{"owners": ["ann", "bo"], "type": "savings", "value": "5200.00"}],
    )


def test_a_spouse_at_home_is_deemed_but_not_in_a_retroactive_month(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, _with_spouse(spouse_applying=False))
    [now] = decide(api, worker, created["application_id"])
    # Over the limit for two ($1,803.33), as said: it fails once the income is proved.
    assert now["values"]["countable_income"] == "1880.00"
    [before] = decide(api, worker, created["application_id"], month="2026-09-01")
    assert before["outcome"] == "pending_verification"
    assert before["values"]["months_before_application"] == 2
    assert before["values"]["countable_income"] == "980.00"


def test_each_spouse_who_applies_is_decided_the_applicant_first(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = _with_spouse(spouse_applying=True)
    said["people"].reverse()
    created = file(api, worker, said)
    ids = {p["ref"]: p["person_id"] for p in created["people"]}
    decided = decide(api, worker, created["application_id"])
    rows = [db_session.get(Determination, uuid.UUID(d["determination_id"])) for d in decided]
    assert [str(r.person_id) for r in rows if r] == [ids["ann"], ids["bo"]]
    assert {d["values"]["countable_income"] for d in decided} == {"1880.00"}


def test_too_long_before_the_application_is_not_decided_eligible(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body())
    [decided] = decide(api, worker, created["application_id"], month="2026-07-01")
    assert decided["outcome"] == "fail"
    assert decided["reason_codes"] == ["EAD-NOT-THIS-MONTH"]


@pytest.mark.parametrize(
    ("finding", "code"),
    [
        ([{"type": "disabled", "found_by": "self_reported"}], "answers_conflict"),
        (
            [
                {"type": "blind", "found_by": "ssa"},
                {"type": "blind", "found_by": "state_review_team"},
            ],
            "duplicate_finding",
        ),
    ],
)
def test_findings_that_cannot_be_recorded_are_refused(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    finding: list[Body],
    code: str,
) -> None:
    response = api.post(URL, json=under_65(*finding), headers=worker)
    assert response.status_code == 422
    problems = response.json()["detail"]
    assert any(p["type"] == code and "findings" in p["loc"] for p in problems), problems
    assert db_session.scalar(select(Application)) is None


def test_each_endpoint_decides_only_its_own_applications(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body())
    other = api.post(f"/v1/msp/applications/{created['application_id']}/determine", headers=worker)
    assert other.status_code == 404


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
    created = file(api, worker, under_65({"type": "disabled", "found_by": "ssa"}))
    decide(api, worker, created["application_id"])
    written = caplog.text
    p = _people("hh011")[0]
    for said in (p["given_name"], p["family_name"], p["date_of_birth"], "1100", "social_security"):
        assert said not in written


def test_once_proved_a_pass_grants_a_year_and_a_month_before_by_itself(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    application = file(api, worker, body())["application_id"]
    verify_all(db_session)
    november = api.post(f"{URL}/{application}/determine", headers=worker).json()
    assert november["determinations"][0]["outcome"] == "pass"
    assert [(g["eligibility_group"], g["start"], g["end"]) for g in november["granted"]] == [
        ("ead", "2026-11-01", "2027-11-01")
    ]
    september = api.post(
        f"{URL}/{application}/determine", json={"month": "2026-09-01"}, headers=worker
    ).json()
    assert [(g["start"], g["end"]) for g in september["granted"]] == [("2026-09-01", "2026-10-01")]


RULED = {"reasons", "hearing", "help"}  # what 42 CFR 431.206 and 431.210 ask a notice to say


def test_a_denial_has_a_notice_in_both_languages(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    """Receiving SSI already is its own route to Medicaid (#44,
    docs/architecture/medicaid-notice.md)."""
    income = [{"person": "ann", "type": "ssi", "amount": "994.00", "frequency": "monthly"}]
    created = file(api, worker, body(income=income))
    [decided] = decide(api, worker, created["application_id"])
    assert decided["reason_codes"] == ["EAD-RECEIVES-SSI"]
    url = f"/v1/determinations/{decided['determination_id']}/notice"
    for language, title in (("en", "denied"), ("es", "denegada")):
        shown = api.get(url, params={"language": language}, headers=worker)
        assert shown.status_code == 200, shown.text
        notice = shown.json()
        assert (notice["kind"], notice["application_id"]) == ("denial", created["application_id"])
        assert title in notice["title"]
        [reason] = next(s for s in notice["sections"] if s["id"] == "reasons")["passages"]
        assert reason["reason_code"] == "EAD-RECEIVES-SSI"
        ruled = [s for s in notice["sections"] if s["id"] in RULED]
        assert all(p["sources"] for s in ruled for p in s["passages"])


# -- the notice of adverse action (#44) ----------------------------------------------------


def test_an_income_rise_ends_ead_only_once_the_notice_is_given_in_time(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 431.210(e), 431.211: a later decision that fails for a month EAD already covers
    (income now over the limit) is no longer refused outright (``would_end_coverage``); it gets
    the notice of adverse action, and coverage stands until the household is told, at least 15
    days ahead (#44, ``medicaid.adverse_action_days``)."""
    application = file(api, worker, body())["application_id"]
    verify_all(db_session)
    [approved] = decide(api, worker, application)
    assert approved["outcome"] == "pass"
    income = db_session.scalars(select(Income).where(func.upper_inf(Income.recorded_period))).one()
    proof = Provenance(source=income.source, verification_status=VerificationStatus.VERIFIED)
    EvidenceRepository(db_session, Income).correct(income.fact_id, proof, amount=Decimal("3000.00"))
    db_session.commit()
    [failed] = decide(api, worker, application)
    assert failed["outcome"] == "fail"
    assert failed["reason_codes"] == ["EAD-INCOME-OVER"]
    url = f"/v1/determinations/{failed['determination_id']}/notice"
    shown = api.get(f"{url}?language=en", headers=worker)
    assert shown.status_code == 200, shown.text
    out = shown.json()
    assert out["kind"] == "termination"
    assert out["waits"] is True
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    effective = date.fromisoformat(out["effective_on"])
    assert effective >= today + timedelta(days=15)
    soon = today + timedelta(days=10)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, soon=soon: soon)
    too_late = api.post(
        f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker
    )
    assert too_late.status_code == 422, too_late.text
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)
    in_time = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert in_time.status_code == 201, in_time.text
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert len(segments) == 1
    assert segments[0].eligibility_group == "ead"
    assert segments[0].period.upper == far
    assert segments[0].ended_by_determination_id == uuid.UUID(failed["determination_id"])
