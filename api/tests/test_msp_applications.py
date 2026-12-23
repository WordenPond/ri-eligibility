"""Recording a Medicare Savings Program application and deciding it from the evidence (#231),
through the API as its own role. The rule itself is tested in api/golden/msp/.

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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.models.financial import Income
from app.models.hearings import HearingChannel
from app.models.household import LivingGroupMember
from app.models.status import MedicarePart
from app.notices import Language
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.rules.programs.msp.application import MspApplicationFacts
from app.services import medicaid_changes
from app.services.determinations import DeterminationService
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import sync_registry
from app.services.hearings import HearingService
from app.services.household import HouseholdGraph
from app.services.msp_applications import MspApplicationService
from app.services.notices import NoNoticeError, NoticeService
from app.services.parameters import load_parameters
from app.services.person import PersonService
from app.services.status import StatusEvidence
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.figures import draft_figures, reviewed_figures

pytestmark = pytest.mark.db

URL = "/v1/msp/applications"
FILED = date(2026, 11, 4)
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]


def _couple() -> list[dict[str, Any]]:
    """The older couple of the generated synthetic households (python -m app.synthetic)."""
    households = json.loads(FIXTURES.read_text())["households"]
    found = next(h for h in households if h["household_ref"] == "hh005")
    return found["people"]  # type: ignore[no-any-return]


def _person(ref: str, n: int, *, applying: bool = True, **medicare: Any) -> Body:
    p = _couple()[n]
    return {
        "ref": ref,
        "given_name": p["given_name"],
        "family_name": p["family_name"],
        "birth_date": p["date_of_birth"],
        "citizenship_status": "us_citizen",
        "disabled": False,
        "applying": applying,
        "medicare": {"part_a": "premium_free", "part_b": True} | medicare,
    }


def body(**changes: Any) -> Body:
    """Ann applies alone, with Social Security and some savings."""
    return {
        "application_date": FILED.isoformat(),
        "applicant": "ann",
        "people": [_person("ann", 0)],
        "spouse": None,
        "income": [
            {
                "person": "ann",
                "type": "social_security",
                "amount": "1380.00",
                "frequency": "monthly",
            }
        ],
        "resources": [{"owners": ["ann"], "type": "savings", "value": "2400.00"}],
    } | changes


def couple(spouse_applying: bool = True, **changes: Any) -> Body:
    return body(
        people=[_person("ann", 0), _person("bo", 1, applying=spouse_applying)],
        spouse="bo",
        income=[
            {
                "person": "ann",
                "type": "social_security",
                "amount": "1380.00",
                "frequency": "monthly",
            },
            {"person": "bo", "type": "social_security", "amount": "760.00", "frequency": "monthly"},
        ],
        resources=[{"owners": ["ann", "bo"], "type": "savings", "value": "5200.00"}],
        **changes,
    )


@pytest.fixture
def registered(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    owner_session.commit()


@pytest.fixture
def reviewed(owner_session: Session, registered: None) -> None:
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
    ann = next(p["person_id"] for p in created["people"] if p["ref"] == "ann")
    [decided] = decide(api, worker, created["application_id"], month="2026-12-01")

    assert decided["program"] == Program.MSP
    assert decided["rule_id"] == "msp.application"
    assert decided["dates"]["application_date"] == "2026-11-04"
    assert decided["dates"]["benefit_month"] == "2026-12-01"
    # What the person said, not proved yet.
    assert decided["outcome"] == "pending_verification"
    assert decided["values"]["msp_group"] == "qmb"
    used = inputs(decided)
    assert used["income_1_social_security"] == "1380.00"
    assert used["part_a"] is True
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None and str(row.person_id) == ann
    assert DeterminationService(db_session).replay(row.id).identical


def test_the_month_of_application_by_default(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body())
    [decided] = decide(api, worker, created["application_id"])
    assert decided["dates"]["benefit_month"] == "2026-11-01"
    # QMB begins the month after the application, and the others ask for QI's other Medicaid.
    assert decided["values"].get("msp_group") != "qmb"


def test_each_spouse_who_applies_is_decided_with_both_incomes(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, couple())
    ids = {p["ref"]: p["person_id"] for p in created["people"]}
    first, second = decide(api, worker, created["application_id"], month="2026-12-01")
    assert inputs(first)["people"] == inputs(second)["people"] == [ids["ann"], ids["bo"]]
    rows = [
        db_session.get(Determination, uuid.UUID(d["determination_id"])) for d in (first, second)
    ]
    assert [str(r.person_id) for r in rows if r] == [ids["ann"], ids["bo"]]
    for decided in (first, second):
        used = inputs(decided)
        assert used["income_1_social_security"] == "1380.00"
        assert used["income_2_social_security"] == "760.00"


def test_a_spouse_at_home_who_is_not_applying_is_deemed_and_not_decided(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, couple(spouse_applying=False))
    ids = {p["ref"]: p["person_id"] for p in created["people"]}
    [decided] = decide(api, worker, created["application_id"], month="2026-12-01")
    used = inputs(decided)
    assert used["spouse_not_applying_at_home"] is True
    assert used["income_2_social_security"] == "760.00"
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None and str(row.person_id) == ids["ann"]
    assert {str(p) for p in [row.person_id, *row.other_person_ids]} == set(ids.values())


def test_without_part_a_qdwi_asks_whether_they_may_buy_it(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(people=[_person("ann", 0, part_a="none", part_b=None)])
    [decided] = decide(api, worker, file(api, worker, said)["application_id"], month="2026-12-01")
    assert inputs(decided)["part_a"] is False
    assert decided["outcome"] == "unknown"
    said = body(people=[_person("ann", 0, part_a="none", may_buy_part_a_after_work=False)])
    [decided] = decide(api, worker, file(api, worker, said)["application_id"], month="2026-12-01")
    assert decided["outcome"] == "fail"
    assert "MSP-NO-MEDICARE" in decided["reason_codes"]


def test_nobody_says_whether_there_is_part_a(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(people=[_person("ann", 0, part_a=None)])
    [decided] = decide(api, worker, file(api, worker, said)["application_id"], month="2026-12-01")
    assert inputs(decided)["part_a"] is None
    assert decided["outcome"] == "unknown"


def test_an_extra_help_application_is_read_with_the_objection(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(extra_help_filed_on="2026-09-10")
    [decided] = decide(api, worker, file(api, worker, said)["application_id"], month="2026-10-01")
    assert inputs(decided)["lis_application_date"] == "2026-09-10"
    assert decided["outcome"] == "pending_verification"
    said = body(extra_help_filed_on="2026-09-10", objected_to_msp_application=True)
    [decided] = decide(api, worker, file(api, worker, said)["application_id"], month="2026-10-01")
    assert "lis_application_date" not in inputs(decided)


def test_weekly_pay_and_business_expenses_are_kept_as_said(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = body(
        income=[
            {
                "person": "ann",
                "type": "wages",
                "amount": "15.50",
                "frequency": "hourly",
                "hours_per_week": "10",
            },
            {
                "person": "ann",
                "type": "self_employment",
                "amount": "800.00",
                "frequency": "monthly",
                "business_expenses": "300.00",
            },
        ],
    )
    [decided] = decide(api, worker, file(api, worker, said)["application_id"], month="2026-12-01")
    used = inputs(decided)
    assert sorted([used["income_1_monthly"], used["income_2_monthly"]]) == ["500.00", "620.00"]


@pytest.mark.parametrize(
    ("change", "where", "code"),
    [
        ({"applicant": "zed"}, ["applicant"], "unknown_ref"),
        ({"people": [_person("ann", 0, applying=False)]}, ["applicant"], "not_applying"),
        ({"people": [_person("ann", 0), _person("bo", 1)]}, ["people"], "not_the_spouse"),
        ({"spouse": "ann"}, ["spouse"], "unknown_ref"),
        (
            {"people": [_person("ann", 0), _person("ann", 1)], "spouse": "ann"},
            ["people", 1, "ref"],
            "duplicate_ref",
        ),
        ({"application_date": "2099-01-01"}, ["application_date"], "date_in_future"),
        (
            {"application_date": "1950-01-01"},
            ["people", 0, "birth_date"],
            "birth_after_application",
        ),
        (
            {
                "application_date": "1951-06-14",
                "people": [_person("ann", 0) | {"birth_date": "1800-01-01"}],
            },
            ["people", 0, "birth_date"],
            "birth_too_early",
        ),
        (
            {"people": [_person("ann", 0, part_b=False, part_b_immunosuppressive_only=True)]},
            ["people", 0, "medicare", "part_b_immunosuppressive_only"],
            "answers_conflict",
        ),
        (
            {"people": [_person("ann", 0, may_buy_part_a_after_work=True)]},
            ["people", 0, "medicare", "may_buy_part_a_after_work"],
            "answers_conflict",
        ),
        (
            {"income": [{"person": "zed", "type": "wages", "amount": "1", "frequency": "monthly"}]},
            ["income", 0, "person"],
            "unknown_ref",
        ),
        (
            {
                "income": [
                    {"person": "ann", "type": "rental", "amount": "1", "frequency": "monthly"}
                ]
            },
            ["income", 0, "type"],
            "not_taken_yet",
        ),
        (
            {"income": [{"person": "ann", "type": "wages", "amount": "1", "frequency": "daily"}]},
            ["income", 0, "frequency"],
            "not_taken_yet",
        ),
        (
            {"income": [{"person": "ann", "type": "wages", "amount": "1", "frequency": "hourly"}]},
            ["income", 0, "hours_per_week"],
            "hours_per_week",
        ),
        (
            {
                "income": [
                    {
                        "person": "ann",
                        "type": "wages",
                        "amount": "1",
                        "frequency": "monthly",
                        "business_expenses": "1",
                    }
                ]
            },
            ["income", 0, "business_expenses"],
            "answers_conflict",
        ),
        (
            {"resources": [{"owners": ["ann", "ann"], "type": "savings", "value": "1"}]},
            ["resources", 0, "owners"],
            "same_person",
        ),
        (
            {"resources": [{"owners": ["zed"], "type": "savings", "value": "1"}]},
            ["resources", 0, "owners", 0],
            "unknown_ref",
        ),
        ({"extra_help_filed_on": "2026-12-01"}, ["extra_help_filed_on"], "date_after_application"),
        (
            {"objected_to_msp_application": True},
            ["objected_to_msp_application"],
            "answers_conflict",
        ),
    ],
)
def test_what_could_not_be_recorded_or_decided_is_refused(
    api: TestClient,
    worker: dict[str, str],
    registered: None,
    db_session: Session,
    change: Body,
    where: list[Any],
    code: str,
) -> None:
    response = api.post(URL, json=body(**change), headers=worker)
    assert response.status_code == 422
    problems = response.json()["detail"]
    assert any(p["type"] == code and p["loc"][-len(where) :] == where for p in problems), problems
    assert "input" not in json.dumps(problems)
    assert db_session.scalar(select(Application).where(Application.program == Program.MSP)) is None


def test_a_retry_returns_what_was_recorded(
    api: TestClient, worker: dict[str, str], registered: None
) -> None:
    said = body(submission_key=str(uuid.uuid4()))
    first = file(api, worker, said)
    again = api.post(URL, json=said, headers=worker)
    assert again.status_code == 200
    assert again.json() == first
    changed = api.post(URL, json=said | {"resources": []}, headers=worker)
    assert changed.status_code == 409
    assert changed.json()["detail"][0]["type"] == "submission_changed"


def _refused(api: TestClient, worker: dict[str, str], application: str, code: str) -> None:
    response = api.post(f"{URL}/{application}/determine", headers=worker)
    assert response.status_code == 409, response.text
    assert response.json()["detail"][0]["type"] == code


def test_nothing_is_decided_with_figures_nobody_reviewed(
    api: TestClient, worker: dict[str, str], registered: None, owner_session: Session
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    _refused(api, worker, file(api, worker, body())["application_id"], "parameters_not_reviewed")


def test_nothing_is_decided_before_the_rules_are_in_force(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body(application_date="2026-05-04"))
    _refused(api, worker, created["application_id"], "rules_not_in_force")


def test_nothing_is_decided_once_a_person_was_merged(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    first = file(api, worker, body())
    second = file(api, worker, body())
    people = PersonService(db_session)
    people.merge(
        uuid.UUID(first["people"][0]["person_id"]),
        uuid.UUID(second["people"][0]["person_id"]),
        "the same person",
    )
    db_session.commit()
    _refused(api, worker, first["application_id"], "person_merged")


def test_only_an_msp_application_and_a_first_day_of_a_month(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    missing = api.post(f"{URL}/{uuid.uuid4()}/determine", headers=worker)
    assert missing.status_code == 404
    created = file(api, worker, body())
    late = api.post(
        f"{URL}/{created['application_id']}/determine", json={"month": "2026-12-02"}, headers=worker
    )
    assert late.status_code == 422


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
    created = file(api, worker, couple(spouse_applying=False))
    decide(api, worker, created["application_id"], month="2026-12-01")
    written = caplog.text
    for p in _couple()[:2]:
        assert p["given_name"] not in written
        assert p["family_name"] not in written
        assert p["date_of_birth"] not in written
    assert "1380" not in written and "social_security" not in written


def test_a_spouse_who_moved_out_is_neither_deemed_nor_counted(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, couple(spouse_applying=False))
    ids = {p["ref"]: uuid.UUID(p["person_id"]) for p in created["people"]}
    graph = HouseholdGraph(db_session)
    [moved] = graph.living_members.as_of(FILED, person_id=ids["bo"])
    assert isinstance(moved, LivingGroupMember)
    said = Provenance(EvidenceSource.SELF_ATTESTED, reported_on=FILED)
    graph.leave_group(moved, date(2026, 11, 20), said)
    db_session.commit()
    [decided] = decide(api, worker, created["application_id"], month="2026-12-01")
    used = inputs(decided)
    assert used["spouse_not_applying_at_home"] is False
    assert "income_2_social_security" not in used
    assert used["resources[0]"]["owners"] == [str(ids["ann"])]


def test_a_disability_is_recorded_and_read(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    ann = _person("ann", 0) | {"disabled": True}
    [decided] = decide(
        api, worker, file(api, worker, body(people=[ann]))["application_id"], month="2026-12-01"
    )
    assert inputs(decided)["person_facts[0]"]["disabled"] is True


def test_two_attempts_at_once_cannot_both_be_recorded(
    api: TestClient,
    worker: dict[str, str],
    registered: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said = body(submission_key=str(uuid.uuid4()))
    first = file(api, worker, said)
    real = MspApplicationService._by_key
    calls = {"n": 0}

    def blind_once(self: MspApplicationService, key: uuid.UUID) -> Any:
        calls["n"] += 1
        return None if calls["n"] == 1 else real(self, key)

    monkeypatch.setattr(MspApplicationService, "_by_key", blind_once)
    again = api.post(URL, json=said, headers=worker)
    assert again.status_code == 200, again.text
    assert again.json() == first
    assert calls["n"] == 2


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"applicant": "bo"}, "the applicant must be applying"),
        ({"spouse_at_home": "ann"}, "a spouse whose income is deemed isn't applying"),
        ({"people": [{"person": "ann"}, {"person": "cy"}]}, "people are exactly"),
        (
            {"income": [{"person": "cy", "type": "wages", "amount": 1, "frequency": "monthly"}]},
            "income of someone",
        ),
        (
            {"income": [{"person": "ann", "type": "rental", "amount": 1, "frequency": "monthly"}]},
            "not taken yet",
        ),
        (
            {"income": [{"person": "ann", "type": "wages", "amount": 1, "frequency": "one_time"}]},
            "by the day or once",
        ),
        (
            {
                "income": [
                    {
                        "person": "ann",
                        "type": "wages",
                        "amount": 1,
                        "frequency": "weekly",
                        "hours_per_week": 3,
                    }
                ]
            },
            "hourly pay",
        ),
    ],
)
def test_the_rule_refuses_what_it_cannot_decide(change: Body, message: str) -> None:
    facts = {"applicant": "ann", "applying": ["ann"], "people": [{"person": "ann"}]} | change
    with pytest.raises(ValueError, match=message):
        MspApplicationFacts.model_validate(facts)


def test_a_failed_write_without_a_key_is_not_taken_for_a_retry(
    api: TestClient, worker: dict[str, str], registered: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: Any) -> Any:
        raise IntegrityError("insert", {}, Exception("refused"))

    monkeypatch.setattr(MspApplicationService, "_record", fail)
    response = api.post(URL, json=body(), headers=worker)
    assert response.status_code == 500


def test_the_applicant_is_decided_first_wherever_listed(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = couple()
    said["people"].reverse()
    created = file(api, worker, said)
    ids = {p["ref"]: p["person_id"] for p in created["people"]}
    first, _ = decide(api, worker, created["application_id"], month="2026-12-01")
    row = db_session.get(Determination, uuid.UUID(first["determination_id"]))
    assert row is not None and str(row.person_id) == ids["ann"]


def test_a_spouse_living_apart_is_not_deemed(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, couple(spouse_applying=False))
    ids = {p["ref"]: uuid.UUID(p["person_id"]) for p in created["people"]}
    graph = HouseholdGraph(db_session)
    said = Provenance(EvidenceSource.SELF_ATTESTED, reported_on=FILED)
    [moved] = graph.living_members.as_of(FILED, person_id=ids["bo"])
    assert isinstance(moved, LivingGroupMember)
    graph.leave_group(moved, date(2026, 11, 20), said)
    graph.form_living_group([ids["bo"]], said, date(2026, 11, 20))
    db_session.commit()
    [decided] = decide(api, worker, created["application_id"], month="2026-12-01")
    assert inputs(decided)["spouse_not_applying_at_home"] is False


def test_the_medicare_parts_said_are_recorded_as_evidence(
    api: TestClient, worker: dict[str, str], registered: None, db_session: Session
) -> None:
    created = file(api, worker, couple())
    ids = {p["ref"]: uuid.UUID(p["person_id"]) for p in created["people"]}
    said = body(people=[_person("ann", 0, part_a="bought", part_b=False)])
    alone = uuid.UUID(file(api, worker, said)["people"][0]["person_id"])
    status = StatusEvidence(db_session)
    assert set(status.medicare_parts(ids["ann"], FILED)) == {MedicarePart.A, MedicarePart.B}
    [part_a] = status.medicare_parts(alone, FILED).values()
    assert part_a.part is MedicarePart.A and part_a.premium_free is False


# -- eligibility (#231) -------------------------------------------------------------------


def test_a_decision_that_passes_grants_eligibility_and_a_better_group_follows(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    application = created["application_id"]
    response = api.post(f"{URL}/{application}/determine", headers=worker)
    first = response.json()
    assert first["determinations"][0]["outcome"] == "pending_verification"
    assert first["granted"] == []  # nothing until it is proved
    verify_all(db_session)
    november = api.post(f"{URL}/{application}/determine", headers=worker).json()
    decided = november["determinations"][0]
    assert (decided["outcome"], decided["values"]["msp_group"]) == ("pass", "slmb")
    ann = created["people"][0]["person_id"]
    assert november["granted"] == [
        {
            "person_id": ann,
            "determination_id": decided["determination_id"],
            "eligibility_group": "slmb",
            "start": "2026-11-01",
            "end": "2027-11-01",
        }
    ]
    # QMB begins the month after the application, and keeps the renewal date.
    december = api.post(
        f"{URL}/{application}/determine", json={"month": "2026-12-01"}, headers=worker
    ).json()
    assert december["granted"][0] | {"determination_id": None} == {
        "person_id": ann,
        "determination_id": None,
        "eligibility_group": "qmb",
        "start": "2026-12-01",
        "end": "2027-11-01",
    }
    # Deciding November again gives nothing more than is on record.
    again = api.post(f"{URL}/{application}/determine", headers=worker).json()
    assert again["determinations"][0]["outcome"] == "pass"
    assert again["granted"] == []
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert sorted((s.eligibility_group, str(s.period.lower)) for s in segments) == [
        ("qmb", "2026-12-01"),
        ("slmb", "2026-11-01"),
    ]


def test_two_at_once_are_refused(
    api: TestClient, worker: dict[str, str], reviewed: None, owner_session: Session
) -> None:
    application = file(api, worker, body())["application_id"]
    key = func.hashtextextended(application, 0)
    owner_session.scalar(select(func.pg_advisory_xact_lock(key)))
    response = api.post(f"{URL}/{application}/determine", headers=worker)
    owner_session.rollback()
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "already_being_decided"


# -- notices (#44) ------------------------------------------------------------------------


def test_the_notice_of_a_decision_and_that_it_was_given(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    application = file(api, worker, body())["application_id"]
    [pending] = decide(api, worker, application)
    response = api.get(
        f"/v1/determinations/{pending['determination_id']}/notice?language=en", headers=worker
    )
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "not_decided"
    verify_all(db_session)
    [approved] = decide(api, worker, application)
    url = f"/v1/determinations/{approved['determination_id']}/notice"
    shown = api.get(f"{url}?language=es", headers=worker)
    assert shown.status_code == 200, shown.text
    notice = shown.json()
    assert (notice["kind"], notice["title"]) == (
        "approval",
        "Su solicitud de Medicaid fue aprobada",
    )
    assert "noviembre de 2026" in notice["sections"][0]["passages"][0]["text"]
    given = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert given.status_code == 201, given.text
    assert given.json()["kind"] == "approval"
    # Income goes up: the month would be denied, but what was granted isn't taken away until the
    # household is told, at least 15 days ahead (#44, medicaid.adverse_action_days).
    income = db_session.scalars(select(Income).where(func.upper_inf(Income.recorded_period))).one()
    proof = Provenance(source=income.source, verification_status=VerificationStatus.VERIFIED)
    EvidenceRepository(db_session, Income).correct(income.fact_id, proof, amount=Decimal(5000))
    db_session.commit()
    [denied] = decide(api, worker, application)
    assert denied["outcome"] == "fail"
    response = api.get(
        f"/v1/determinations/{denied['determination_id']}/notice?language=en", headers=worker
    )
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "termination"
    assert response.json()["waits"] is True
    assert response.json()["effective_on"] is not None
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert {s.eligibility_group for s in segments} == {"slmb"}  # not taken away yet


def test_a_denial_has_a_notice_with_its_reasons(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    rich = [
        {"person": "ann", "type": "social_security", "amount": "5000.00", "frequency": "monthly"}
    ]
    application = file(api, worker, body(income=rich))["application_id"]
    verify_all(db_session)
    [denied] = decide(api, worker, application)
    shown = api.get(
        f"/v1/determinations/{denied['determination_id']}/notice?language=en", headers=worker
    )
    assert shown.status_code == 200, shown.text
    sections = {s["id"]: s for s in shown.json()["sections"]}
    assert shown.json()["kind"] == "denial"
    assert [p["reason_code"] for p in sections["reasons"]["passages"]] == ["MSP-INCOME-OVER"]


def test_another_rule_still_has_no_notice(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """Only SNAP's rule and the three Medicaid applications have a notice; anything else keeps
    the refusal rather than matching everything."""
    application = file(api, worker, body())["application_id"]
    [decided] = decide(api, worker, application)
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    db_session.expunge(row)  # changed in memory only: the API role can't UPDATE it
    row.rule_id = "some.other.rule"
    with pytest.raises(NoNoticeError) as exc:
        NoticeService(db_session).notice(row, Language.EN)
    assert exc.value.code == "not_a_snap_decision"


# -- the notice of adverse action (#44) ----------------------------------------------------


def _raise_income(db_session: Session, amount: str) -> None:
    income = db_session.scalars(select(Income).where(func.upper_inf(Income.recorded_period))).one()
    proof = Provenance(source=income.source, verification_status=VerificationStatus.VERIFIED)
    EvidenceRepository(db_session, Income).correct(income.fact_id, proof, amount=Decimal(amount))
    db_session.commit()


def test_a_termination_takes_effect_only_once_the_notice_is_given_in_time(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 431.210(e), 431.211: a decision that fails for a month an earlier decision on the
    same application already covers is no longer refused outright (``would_end_coverage``); it
    gets the notice of adverse action, and what was granted stands until the household is told,
    at least 15 days ahead (#44, ``medicaid.adverse_action_days``, 210-RICR-10-05-2 section
    2.2.2(C))."""
    application = file(api, worker, body())["application_id"]
    decide(api, worker, application)
    verify_all(db_session)
    [approved] = decide(api, worker, application)
    assert approved["values"]["msp_group"] == "slmb"
    _raise_income(db_session, "5000.00")
    [denied] = decide(api, worker, application)
    assert denied["outcome"] == "fail"
    url = f"/v1/determinations/{denied['determination_id']}/notice"
    shown = api.get(f"{url}?language=en", headers=worker)
    assert shown.status_code == 200, shown.text
    out = shown.json()
    assert out["kind"] == "termination"
    assert out["waits"] is True
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    effective = date.fromisoformat(out["effective_on"])
    assert effective >= today + timedelta(days=15)  # at least medicaid.adverse_action_days ahead
    decision = next(s for s in out["sections"] if s["id"] == "decision")
    assert "no longer qualifies" in decision["passages"][0]["text"]
    # Giving the notice too close to the day it names is refused: the household needs the days
    # the figure asks for (15), counted from today. As if the change took effect soon.
    soon = today + timedelta(days=10)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, soon=soon: soon)
    too_late = api.post(
        f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker
    )
    assert too_late.status_code == 422, too_late.text
    assert too_late.json()["detail"][0]["type"] == "invalid_date"
    assert "needs" in too_late.json()["detail"][0]["msg"]
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert {s.eligibility_group for s in segments} == {"slmb"}  # still nothing taken away
    # With the change far enough ahead, it goes through, and ends what stood from that day.
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)
    in_time = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert in_time.status_code == 201, in_time.text
    assert in_time.json()["kind"] == "termination"
    assert in_time.json()["effective_on"] == far.isoformat()
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert len(segments) == 1
    assert segments[0].eligibility_group == "slmb"
    assert segments[0].period.upper == far
    assert segments[0].ended_by_determination_id == uuid.UUID(denied["determination_id"])


def test_a_timely_hearing_request_keeps_the_termination_from_taking_effect(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 431.230: benefits continue past the notice if a hearing is asked for before the
    date of action. Recording the notice as given still succeeds -- that is a fact about what the
    household was told -- but ``take_effect`` does nothing while the hearing is pending (#47)."""
    application = file(api, worker, body())["application_id"]
    decide(api, worker, application)
    verify_all(db_session)
    decide(api, worker, application)
    _raise_income(db_session, "5000.00")
    [denied] = decide(api, worker, application)
    determination_id = uuid.UUID(denied["determination_id"])
    url = f"/v1/determinations/{denied['determination_id']}/notice"
    api.get(f"{url}?language=en", headers=worker)
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)

    row = db_session.get(Determination, determination_id)
    assert row is not None
    HearingService(db_session).request(
        row,
        person_id=row.person_id,
        requested_on=today,
        channel=HearingChannel.PHONE,
        reason="disagree with the income used",
    )
    db_session.commit()

    given = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert given.status_code == 201, given.text  # the notice is still recorded as given
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert {s.eligibility_group for s in segments} == {"slmb"}  # nothing taken away yet


def test_recording_the_termination_notice_twice_changes_nothing_more(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = file(api, worker, body())["application_id"]
    decide(api, worker, application)
    verify_all(db_session)
    decide(api, worker, application)
    _raise_income(db_session, "5000.00")
    [denied] = decide(api, worker, application)
    url = f"/v1/determinations/{denied['determination_id']}/notice"
    out = api.get(f"{url}?language=en", headers=worker).json()
    effective = date.fromisoformat(out["effective_on"])
    monkeypatch.setattr(
        medicaid_changes, "month_after", lambda _, eff=effective + timedelta(days=30): eff
    )
    first = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert first.status_code == 201, first.text
    again = api.post(f"{url}/given", json={"language": "es", "method": "in_person"}, headers=worker)
    assert again.status_code == 201, again.text
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert len(segments) == 1  # given a second time, or in the other language, changes nothing


def test_deciding_again_after_the_notice_refuses_the_older_ones_notice(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
) -> None:
    application = file(api, worker, body())["application_id"]
    decide(api, worker, application)
    verify_all(db_session)
    decide(api, worker, application)
    _raise_income(db_session, "5000.00")
    [denied] = decide(api, worker, application)
    _raise_income(db_session, "5500.00")
    decide(api, worker, application)
    url = f"/v1/determinations/{denied['determination_id']}/notice/given"
    refused = api.post(url, json={"language": "en", "method": "by_mail"}, headers=worker)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"][0]["type"] == "decided_again"
