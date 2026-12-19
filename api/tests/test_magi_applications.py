"""Recording a MAGI Medicaid application and deciding it from the evidence (#42), through the API
as its own role. The rule itself is tested in api/golden/magi/.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.financial import Frequency, Income, IncomeType
from app.models.household import LivingGroupMember, TaxDependentClaim, TaxFilingIntent
from app.models.status import MedicareEntitlement
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.rules.programs.snap.certification import add_months
from app.services import medicaid_changes
from app.services.determinations import DeterminationService
from app.services.evidence import EvidenceRepository, Provenance
from app.services.facts import current_attributes, sync_registry
from app.services.financial import FinancialEvidence
from app.services.parameters import load_parameters
from app.services.person import PersonService
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.figures import draft_figures, reviewed_figures

pytestmark = pytest.mark.db

URL = "/v1/magi/applications"
FILED = date(2026, 11, 4)
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]


def _family() -> list[dict[str, Any]]:
    """The two parents and two children of the generated synthetic households
    (python -m app.synthetic)."""
    households = json.loads(FIXTURES.read_text())["households"]
    found = next(h for h in households if h["household_ref"] == "hh002")
    return found["people"]  # type: ignore[no-any-return]


REFS = ("dad", "mom", "kid", "teen")


def _person(n: int, **answers: Any) -> Body:
    p = _family()[n]
    return {
        "ref": REFS[n],
        "given_name": p["given_name"],
        "family_name": p["family_name"],
        "birth_date": p["date_of_birth"],
        "citizenship_status": "us_citizen",
        "disabled": False,
        "applying": True,
        "medicare": {"part_a": "none", "part_b": False},
    } | answers


def body(**changes: Any) -> Body:
    """Two parents filing jointly and claiming their two children, the father working: about
    91% of the poverty guideline for four."""
    return {
        "application_date": FILED.isoformat(),
        "applicant": "dad",
        "people": [
            _person(0, taxes="married_filing_jointly", files_jointly_with="mom"),
            _person(1, taxes="married_filing_jointly", files_jointly_with="dad"),
            _person(2, taxes="not_filing", claimed_by="dad"),
            _person(3, taxes="not_filing", claimed_by="dad"),
        ],
        "relationships": [
            {"kind": "spouse", "a": "dad", "b": "mom"},
            {"kind": "parent", "a": "dad", "b": "kid"},
            {"kind": "parent", "a": "mom", "b": "kid"},
            {"kind": "parent", "a": "dad", "b": "teen"},
            {"kind": "parent", "a": "mom", "b": "teen"},
            {"kind": "sibling", "a": "kid", "b": "teen"},
        ],
        "living_together": [list(REFS)],
        "income": [{"person": "dad", "type": "wages", "amount": "2500.00", "frequency": "monthly"}],
    } | changes


def alone(**answers: Any) -> Body:
    """The father on his own, earning about 100% of the poverty guideline for one."""
    return body(
        people=[_person(0, taxes="single") | answers],
        relationships=[],
        living_together=[],
        income=[{"person": "dad", "type": "wages", "amount": "1330.00", "frequency": "monthly"}],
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


def decided(
    api: TestClient, worker: dict[str, str], application: str, **how: Any
) -> dict[str, Any]:
    response = api.post(f"{URL}/{application}/determine", json=how or None, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def ids(created: dict[str, Any]) -> dict[str, str]:
    return {p["ref"]: p["person_id"] for p in created["people"]}


def person_of(db_session: Session, determination: dict[str, Any]) -> str:
    """Whom a determination decides, from its row."""
    row = db_session.get(Determination, uuid.UUID(determination["determination_id"]))
    assert row is not None
    return str(row.person_id)


def inputs(determination: dict[str, Any]) -> dict[str, Any]:
    """Every input in a trace, by name."""
    found: dict[str, Any] = {}

    def walk(node: dict[str, Any]) -> None:
        for used in node.get("inputs", []):
            found[used["name"]] = used["value"]
        for child in node.get("children", []):
            walk(child)

    walk(determination["trace"])
    return found


def test_each_person_applying_is_decided_on_the_household_as_recorded(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    who = ids(created)
    out = decided(api, worker, created["application_id"])
    rows = out["determinations"]
    # The applicant first, then the others in the order listed.
    assert [person_of(db_session, r) for r in rows] == [who[r] for r in REFS]
    for row in rows:
        assert row["program"] == Program.MAGI_MEDICAID
        assert row["rule_id"] == "magi.application"
        assert row["dates"]["application_date"] == "2026-11-04"
        assert row["dates"]["benefit_month"] == "2026-11-01"
        assert row["outcome"] == "pending_verification"  # what they said, not proved yet
    groups = [r["values"]["coverage_group"] for r in rows]
    assert groups == ["parent_caretaker_1931", "parent_caretaker_1931", "child", "child"]
    assert inputs(rows[0])["family_size"] == 4
    assert out["granted"] == []  # nothing until it is proved
    for row in rows:
        stored = db_session.get(Determination, uuid.UUID(row["determination_id"]))
        assert stored is not None and stored.other_person_ids is not None
        everyone = {str(stored.person_id), *map(str, stored.other_person_ids)}
        assert everyone == set(who.values())
        assert DeterminationService(db_session).replay(stored.id).identical


def test_the_household_is_recorded_as_evidence(
    api: TestClient, worker: dict[str, str], registered: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    who = {ref: uuid.UUID(p) for ref, p in ids(created).items()}
    members = db_session.scalars(select(LivingGroupMember)).all()
    assert {m.person_id for m in members} == set(who.values())
    assert len({m.living_group_id for m in members}) == 1
    intents = {i.person_id: i for i in db_session.scalars(select(TaxFilingIntent))}
    assert intents[who["dad"]].joint_filer_person_id == who["mom"]
    assert intents[who["mom"]].joint_filer_person_id == who["dad"]
    assert not intents[who["kid"]].expects_to_file
    assert {i.tax_year for i in intents.values()} == {2026}
    claims = db_session.scalars(select(TaxDependentClaim)).all()
    assert {(c.claimant_person_id, c.dependent_person_id) for c in claims} == {
        (who["dad"], who["kid"]),
        (who["dad"], who["teen"]),
    }
    [pay] = db_session.scalars(select(Income)).all()
    assert (pay.person_id, pay.income_type, pay.frequency) == (
        who["dad"],
        IncomeType.WAGES,
        Frequency.MONTHLY,
    )
    assert pay.amount == Decimal("2500.00")
    assert pay.source is EvidenceSource.SELF_ATTESTED
    answers = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "magi_answers")
    ).all()
    assert {current_attributes(a).get("without_medicare") for a in answers} == {True}
    assert db_session.scalar(select(MedicareEntitlement)) is None


def test_once_proved_each_one_is_granted_a_period_and_again_nothing_more(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    who = ids(created)
    application = created["application_id"]
    verify_all(db_session)
    out = decided(api, worker, application)
    assert {r["outcome"] for r in out["determinations"]} == {"pass"}
    granted = {g["person_id"]: g for g in out["granted"]}
    assert set(granted) == set(who.values())
    for ref in ("kid", "teen"):  # children: 12 months whenever decided
        assert granted[who[ref]] | {"determination_id": None} == {
            "person_id": who[ref],
            "determination_id": None,
            "eligibility_group": "child",
            "start": "2026-11-01",
            "end": "2027-11-01",
        }
    assert granted[who["dad"]]["eligibility_group"] == "parent_caretaker_1931"
    assert granted[who["dad"]]["end"] == "2027-11-01"  # not the adult group: 12 months
    again = decided(api, worker, application)
    assert {r["outcome"] for r in again["determinations"]} == {"pass"}
    assert again["granted"] == []
    segments = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert len(segments) == 4
    assert {s.program for s in segments} == {Program.MAGI_MEDICAID}


def test_an_adults_period_follows_the_day_it_is_decided(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, alone(indian_health_eligible=False))
    verify_all(db_session)
    out = decided(api, worker, created["application_id"])
    [row] = out["determinations"]
    assert row["values"]["coverage_group"] == "expansion_adult"
    today = datetime.now(UTC).astimezone(RHODE_ISLAND).date()
    on = date.fromisoformat(row["dates"]["decision_date"])
    assert abs((on - today).days) <= 1  # a test running across midnight
    months = 6 if on >= date(2027, 1, 1) else 12
    end = add_months(date(2026, 11, 1), months)
    assert row["values"]["period_end"] == end.isoformat()
    assert inputs(row)["renewal_exempt"] is False
    assert out["granted"][0]["end"] == end.isoformat()


def test_the_indian_health_answer_keeps_the_longer_period(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, alone(indian_health_eligible=True))
    [row] = decided(api, worker, created["application_id"])["determinations"]
    assert inputs(row)["renewal_exempt"] is True
    assert row["values"]["period_end"] == "2027-11-01"


def test_medicare_on_record_keeps_an_adult_out_of_the_adult_group(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, alone(medicare={"part_a": "premium_free", "part_b": False}))
    [row] = decided(api, worker, created["application_id"])["determinations"]
    assert row["outcome"] == "fail"
    assert "MAGI-NO-GROUP" in row["reason_codes"]
    assert db_session.scalar(select(func.count()).select_from(MedicareEntitlement)) == 1


def test_medicare_not_asked_stays_open(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = alone()
    del said["people"][0]["medicare"]
    [row] = decided(api, worker, file(api, worker, said)["application_id"])["determinations"]
    assert row["outcome"] == "unknown"


def test_a_child_whose_income_counts_only_if_required_to_file(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    pay = [
        {"person": "dad", "type": "wages", "amount": "2500.00", "frequency": "monthly"},
        {"person": "teen", "type": "wages", "amount": "400.00", "frequency": "monthly"},
    ]
    open_ = file(api, worker, body(income=pay))
    first = decided(api, worker, open_["application_id"])["determinations"][0]
    assert first["outcome"] == "unknown"  # whether the teenager has to file is not said
    people = body()["people"]
    people[3] = people[3] | {"required_to_file": False}
    answered = file(api, worker, body(income=pay, people=people))
    first = decided(api, worker, answered["application_id"])["determinations"][0]
    assert first["outcome"] == "pending_verification"


def test_a_later_month_and_the_application_read_back(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = file(api, worker, body())
    application = created["application_id"]
    out = decided(api, worker, application, month="2026-12-01")
    assert {r["dates"]["benefit_month"] for r in out["determinations"]} == {"2026-12-01"}
    read = api.get(f"{URL}/{application}", headers=worker).json()
    assert [p["ref"] for p in read["people"]] == list(REFS)
    assert {p["applying"] for p in read["people"]} == {True}
    listed = api.get(f"{URL}/{application}/determinations", headers=worker).json()
    assert len(listed) == 4 and {d["month"] for d in listed} == {"2026-12-01"}
    page = api.get(URL, headers=worker).json()
    assert [a["application_id"] for a in page["applications"]] == [application]
    # Each kind of application lists its own only.
    assert api.get("/v1/msp/applications", headers=worker).json()["total"] == 0
    assert api.get(f"/v1/msp/applications/{application}", headers=worker).status_code == 404


def test_someone_not_applying_is_counted_but_not_decided(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    people = body()["people"]
    people[1] = people[1] | {"applying": False}
    created = file(api, worker, body(people=people))
    rows = decided(api, worker, created["application_id"])["determinations"]
    assert ids(created)["mom"] not in {person_of(db_session, r) for r in rows}
    assert inputs(rows[0])["family_size"] == 4


@pytest.mark.parametrize(
    ("change", "where", "code"),
    [
        (
            {
                "income": [
                    {"person": "dad", "type": "pension", "amount": "900.00", "frequency": "monthly"}
                ]
            },
            ["income", 0, "type"],
            "not_taken_yet",
        ),
        (
            {
                "income": [
                    {
                        "person": "dad",
                        "type": "self_employment",
                        "amount": "900.00",
                        "frequency": "monthly",
                        "business_expenses": "1000.00",
                    }
                ]
            },
            ["income", 0, "business_expenses"],
            "not_taken_yet",
        ),
        (
            {
                "income": [
                    {
                        "person": "dad",
                        "type": "wages",
                        "amount": "900.00",
                        "frequency": "monthly",
                        "business_expenses": "100.00",
                    }
                ]
            },
            ["income", 0, "business_expenses"],
            "answers_conflict",
        ),
        (
            {
                "income": [
                    {"person": "dad", "type": "wages", "amount": "15.00", "frequency": "hourly"}
                ]
            },
            ["income", 0, "hours_per_week"],
            "answers_conflict",
        ),
        (
            {
                "income": [
                    {
                        "person": "dad",
                        "type": "wages",
                        "amount": "600.00",
                        "frequency": "weekly",
                        "hours_per_week": "40",
                    }
                ]
            },
            ["income", 0, "hours_per_week"],
            "answers_conflict",
        ),
        (
            {
                "income": [
                    {
                        "person": "dad",
                        "type": "self_employment",
                        "amount": "30.00",
                        "frequency": "hourly",
                        "hours_per_week": "20",
                        "business_expenses": "5.00",
                    }
                ]
            },
            ["income", 0, "business_expenses"],
            "answers_conflict",
        ),
        ({"applicant": "nobody"}, ["applicant"], "unknown_ref"),
        ({"living_together": [["dad"]]}, ["living_together", 0], "group_too_small"),
        (
            {"living_together": [["dad", "mom"], ["mom", "kid"]]},
            ["living_together", 1, 0],
            "in_two_groups",
        ),
        (
            {"relationships": [{"kind": "sibling", "a": "kid", "b": "kid"}]},
            ["relationships", 0, "b"],
            "same_person",
        ),
        (
            {
                "relationships": [
                    {"kind": "spouse", "a": "dad", "b": "mom"},
                    {"kind": "parent", "a": "mom", "b": "dad"},
                ]
            },
            ["relationships", 1],
            "duplicate_relationship",
        ),
        ({"relationships": []}, ["people", 0, "files_jointly_with"], "not_spouses"),
        ({"application_date": "2099-01-01"}, ["application_date"], "date_in_future"),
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
    assert db_session.scalar(select(Application)) is None


def test_the_people_and_their_tax_answers_are_checked(
    api: TestClient, worker: dict[str, str], registered: None
) -> None:
    people = body()["people"]

    def refused(changed: list[Body], where: list[Any], code: str) -> None:
        response = api.post(URL, json=body(people=changed), headers=worker)
        assert response.status_code == 422
        problems = response.json()["detail"]
        assert any(p["type"] == code and p["loc"][-len(where) :] == where for p in problems), (
            problems
        )

    solo = people[0] | {"taxes": "married_filing_jointly", "files_jointly_with": None}
    refused([solo, *people[1:]], ["people", 0, "files_jointly_with"], "answers_conflict")
    single = people[1] | {"taxes": "single", "files_jointly_with": None}
    refused(
        [people[0], single, *people[2:]], ["people", 0, "files_jointly_with"], "answers_conflict"
    )
    claimed = people[2] | {"claimed_by": "kid"}
    refused([*people[:2], claimed, people[3]], ["people", 2, "claimed_by"], "same_person")
    twice = people[3] | {"ref": "kid"}
    refused([*people[:3], twice], ["people", 3, "ref"], "duplicate_ref")
    not_applying = people[0] | {"applying": False}
    refused([not_applying, *people[1:]], ["applicant"], "not_applying")
    level = people[3] | {"school": {"enrollment": "not_enrolled", "level": "secondary"}}
    refused([*people[:3], level], ["people", 3, "school", "level"], "answers_conflict")
    early = people[1] | {"pregnancy": {"due_date": "2026-10-01"}}
    refused(
        [people[0], early, *people[2:]],
        ["people", 1, "pregnancy", "due_date"],
        "date_before_application",
    )
    many = [_person(2) | {"ref": f"p{n}", "taxes": None} for n in range(13)]
    response = api.post(URL, json=body(people=many, applicant="p0"), headers=worker)
    assert response.status_code == 422


def test_a_pregnancy_and_a_full_time_student_are_recorded_and_read(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    people = body()["people"]
    people[1] = people[1] | {"pregnancy": {"due_date": "2027-03-01", "expected": 2}}
    people[3] = people[3] | {"school": {"enrollment": "full_time", "level": "secondary"}}
    created = file(api, worker, body(people=people))
    codes = {f.fact_type_code for f in db_session.scalars(select(PersonFact)) if f.fact_type_code}
    assert {"pregnancy", "student_status"} <= codes
    rows = decided(api, worker, created["application_id"])["determinations"]
    # Expecting twins, the household is six for the pregnant mother (435.603(b)).
    mom = next(r for r in rows if person_of(db_session, r) == ids(created)["mom"])
    assert inputs(mom)["family_size"] == 6


def test_a_retry_returns_what_was_recorded(
    api: TestClient, worker: dict[str, str], registered: None
) -> None:
    said = body(submission_key=str(uuid.uuid4()))
    first = file(api, worker, said)
    again = api.post(URL, json=said, headers=worker)
    assert again.status_code == 200
    assert again.json() == first
    changed = api.post(URL, json=said | {"income": []}, headers=worker)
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
    created = file(api, worker, body(application_date="2025-08-01"))
    _refused(api, worker, created["application_id"], "rules_not_in_force")


def test_nothing_is_decided_once_a_person_was_merged(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    first = file(api, worker, body())
    second = file(api, worker, body())
    PersonService(db_session).merge(
        uuid.UUID(ids(first)["kid"]), uuid.UUID(ids(second)["kid"]), "the same person"
    )
    db_session.commit()
    _refused(api, worker, first["application_id"], "person_merged")


@pytest.mark.parametrize(
    "pay",
    [
        {"amount": "600.00", "frequency": "weekly"},
        {"amount": "1200.00", "frequency": "biweekly"},
        {"amount": "1300.00", "frequency": "semimonthly"},
        {"amount": "15.00", "frequency": "hourly", "hours_per_week": "40"},
    ],
)
def test_pay_at_another_frequency_is_made_a_months_by_the_rules(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, pay: Body
) -> None:
    """52/12 a week, 26/12 every two weeks, twice a month, hourly as weekly (#94): each of
    these is $2,600 a month, recorded as said and converted only in the decision."""
    created = file(api, worker, body(income=[{"person": "dad", "type": "wages", **pay}]))
    [stored] = db_session.scalars(select(Income)).all()
    assert (stored.amount, stored.frequency.value) == (Decimal(pay["amount"]), pay["frequency"])
    assert stored.hours_per_week == (
        Decimal(pay["hours_per_week"]) if "hours_per_week" in pay else None
    )
    first = decided(api, worker, created["application_id"])["determinations"][0]
    used = inputs(first)
    assert Decimal(str(used["household_income"])) == Decimal("2600")
    assert used["income[0]"]["frequency"] == pay["frequency"]
    assert Decimal(str(used["income[0]"]["monthly_amount"])) == Decimal("2600")
    row = db_session.get(Determination, uuid.UUID(first["determination_id"]))
    assert row is not None and DeterminationService(db_session).replay(row.id).identical


def test_income_on_record_paid_less_often_than_monthly_is_refused(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=FILED)
    FinancialEvidence(db_session).record_income(
        uuid.UUID(ids(created)["mom"]),
        IncomeType.WAGES,
        Decimal("3000.00"),
        Frequency.QUARTERLY,
        said,
        FILED,
    )
    db_session.commit()
    _refused(api, worker, created["application_id"], "income_not_taken")
    assert db_session.scalar(select(func.count()).select_from(Determination)) == 0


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
    created = file(api, worker, body())
    decided(api, worker, created["application_id"])
    written = caplog.text
    for p in _family():
        assert p["given_name"] not in written
        assert p["family_name"] not in written
        assert p["date_of_birth"] not in written
    assert "2500" not in written and "wages" not in written


# -- notices (#44) ------------------------------------------------------------------------


def _segments(db_session: Session) -> list[EligibilitySegment]:
    return list(
        db_session.scalars(
            select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
        ).all()
    )


def test_the_notice_of_a_magi_decision_and_that_it_was_given(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """42 CFR 435.917: the group and its basis, what to report, the renewal, the other bases of
    eligibility (435.917(c)) and the hearing, in either language; and the record it was given."""
    application = file(api, worker, alone())["application_id"]
    verify_all(db_session)
    [approved] = decided(api, worker, application)["determinations"]
    assert approved["outcome"] == "pass"
    url = f"/v1/determinations/{approved['determination_id']}/notice"
    shown = api.get(f"{url}?language=es", headers=worker)
    assert shown.status_code == 200, shown.text
    notice = shown.json()
    assert notice["kind"] == "approval"
    assert notice["title"] == "Su solicitud de Medicaid fue aprobada"
    assert "Medicaid para adultos de 19 a 64 años" in notice["sections"][0]["passages"][0]["text"]
    ids = [s["id"] for s in notice["sections"]]
    assert ids == [
        "decision",
        "coverage",
        "figures",
        "reporting",
        "renewal",
        "other_bases",
        "hearing",
        "help",
    ]
    given = api.post(f"{url}/given", json={"language": "es", "method": "by_mail"}, headers=worker)
    assert given.status_code == 201, given.text
    assert given.json()["kind"] == "approval"


def test_a_magi_termination_takes_effect_only_once_its_notice_is_given_in_time(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 431.210, 431.211: a later decision that fails where a pass stood ends coverage only
    once its notice is given, at least ``medicaid.adverse_action_days`` (15) ahead."""
    application = file(api, worker, alone())["application_id"]
    verify_all(db_session)
    [approved] = decided(api, worker, application)["determinations"]
    assert approved["values"]["coverage_group"] == "expansion_adult"
    income = db_session.scalars(select(Income).where(func.upper_inf(Income.recorded_period))).one()
    proof = Provenance(source=income.source, verification_status=VerificationStatus.VERIFIED)
    EvidenceRepository(db_session, Income).correct(income.fact_id, proof, amount=Decimal(5000))
    db_session.commit()
    [denied] = decided(api, worker, application)["determinations"]
    assert (denied["outcome"], denied["reason_codes"]) == ("fail", ["MAGI-INCOME-OVER"])
    url = f"/v1/determinations/{denied['determination_id']}/notice"
    out = api.get(f"{url}?language=en", headers=worker).json()
    assert (out["kind"], out["waits"]) == ("termination", True)
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    assert date.fromisoformat(out["effective_on"]) >= today + timedelta(days=15)
    assert "other_bases" in [s["id"] for s in out["sections"]]
    [segment] = _segments(db_session)
    assert segment.ended_by_determination_id is None  # nothing taken away yet
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)
    given = api.post(f"{url}/given", json={"language": "en", "method": "by_mail"}, headers=worker)
    assert given.status_code == 201, given.text
    assert (given.json()["kind"], given.json()["effective_on"]) == ("termination", far.isoformat())
    [segment] = _segments(db_session)
    assert (segment.eligibility_group, segment.period.upper) == ("expansion_adult", far)
    assert segment.ended_by_determination_id == uuid.UUID(denied["determination_id"])


def test_a_magi_decision_is_compared_by_its_coverage_group(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """What a later decision is compared with is the coverage group the rules found; deciding
    again in a group that gives as much is an approval, and nothing waits on its notice. (That
    no MAGI group gives less than another is in test_medicaid_notices.py.)"""
    application = file(api, worker, alone())["application_id"]
    verify_all(db_session)
    [first] = decided(api, worker, application)["determinations"]
    assert first["outcome"] == "pass"
    row = db_session.get(Determination, uuid.UUID(first["determination_id"]))
    assert row is not None
    assert medicaid_changes.group_of(row) == first["values"]["coverage_group"]
    [again] = decided(api, worker, application)["determinations"]
    shown = api.get(
        f"/v1/determinations/{again['determination_id']}/notice?language=en", headers=worker
    ).json()
    assert (shown["kind"], shown["waits"]) == ("approval", False)


@pytest.mark.parametrize("prior", ["refugee", "lawful_permanent_resident"])
def test_only_a_permanent_resident_held_another_status_before(
    api: TestClient, worker: dict[str, str], reviewed: None, prior: str
) -> None:
    """What the records can't hold is refused at its field, never an error of the server."""
    now = "asylee" if prior == "refugee" else prior
    said = alone(citizenship_status=now, prior_status=prior)
    response = api.post(URL, json=said, headers=worker)
    assert response.status_code == 422, response.text
    (problem,) = response.json()["detail"]
    assert (problem["type"], problem["loc"]) == (
        "answers_conflict",
        ["body", "people", 0, "prior_status"],
    )


def test_a_retry_with_another_social_security_number_is_not_the_same_application(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    said = alone(ssn="900-01-0001") | {"submission_key": str(uuid.uuid4())}
    created = file(api, worker, said)
    again = api.post(URL, json=said, headers=worker)
    assert (again.status_code, again.json()) == (200, created)
    said["people"][0]["ssn"] = "900-01-0002"
    changed = api.post(URL, json=said, headers=worker)
    assert changed.status_code == 409
    assert changed.json()["detail"][0]["type"] == "submission_changed"
