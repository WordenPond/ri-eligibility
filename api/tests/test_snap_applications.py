"""Filing a SNAP application and reading it back (#112), through the API as the API's own role."""

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core import audit as core_audit
from app.core.audit import AuditAction, Outcome
from app.db.base import Base
from app.db.temporal import EvidenceBase, EvidenceSource, VerificationStatus
from app.models.application import Application, ApplicationPerson
from app.models.audit import AuditEvent
from app.models.financial import Frequency, IncomeType, ResourceType
from app.models.household import RelationshipType
from app.models.person import NameUse, Person, PersonName, SexAtBirth
from app.models.status import DisabilitySource, ImmigrationStatus
from app.rules.programs.snap.household import SnapRelationship
from app.schemas.snap_application import RelationshipItem, SnapApplicationIn
from app.services import person as person_module
from app.services.evidence import Provenance
from app.services.financial import FinancialEvidence
from app.services.household import HouseholdGraph
from app.services.person import PersonService
from app.services.snap_applications import SnapApplicationService, _content_hash
from app.services.status import StatusEvidence
from tests.auth_helpers import bearer

pytestmark = pytest.mark.db

URL = "/v1/snap/applications"
FILED = date(2026, 11, 4)
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]


def _people(household_ref: str) -> list[Body]:
    """Generated synthetic people (python -m app.synthetic), as the contract describes them."""
    households = json.loads(FIXTURES.read_text())["households"]
    household = next(h for h in households if h["household_ref"] == household_ref)
    return [
        {
            "ref": f"p{n}",
            "given_name": p["given_name"],
            "family_name": p["family_name"],
            "birth_date": p["date_of_birth"],
            "citizenship_status": "us_citizen",
            "disabled": False,
        }
        for n, p in enumerate(household["people"], start=1)
    ]


@pytest.fixture
def body() -> Body:
    """A grandmother (p1), her daughter (p2) and grandson (p3); grandmother cooks separately."""
    people = _people("hh003")
    people[0] |= {"disabled": True, "citizenship_status": "refugee"}
    return {
        "application_date": FILED.isoformat(),
        "applicant": "p2",
        "people": people,
        "relationships": [
            {"kind": "parent", "a": "p1", "b": "p2"},
            {"kind": "parental_control", "a": "p1", "b": "p3"},
            {"kind": "parent", "a": "p2", "b": "p3"},
        ],
        "living_together": [["p1", "p2", "p3"]],
        "purchase_and_prepare_together": [["p1"], ["p2", "p3"]],
        "income": [
            {
                "person": "p1",
                "type": "social_security",
                "amount": "913.40",
                "frequency": "monthly",
            },
            {"person": "p2", "type": "wages", "amount": "521.07", "frequency": "biweekly"},
        ],
        "expenses": [
            {"type": "rent", "amount": "1151.00", "frequency": "monthly", "paid_by": "p2"}
        ],
        "resources": [{"owner": "p1", "type": "savings", "value": "342.18"}],
    }


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0001"))


def _submit(api: TestClient, body: Body, headers: dict[str, str]) -> tuple[str, dict[str, Any]]:
    response = api.post(URL, json=body, headers=headers)
    assert response.status_code == 201, response.text
    created = response.json()
    return created["application_id"], {
        p["ref"]: uuid.UUID(p["person_id"]) for p in created["people"]
    }


def _without_ids(shown: Body) -> Body:
    extra = {"application_id", "status", "submitted_at"}
    out = {k: v for k, v in shown.items() if k not in extra}
    out["people"] = [{k: v for k, v in p.items() if k != "person_id"} for p in shown["people"]]
    return out


def _written(session: Session) -> dict[str, int]:
    """Rows in every table except the audit log (attempts stay recorded), deployed data and who
    has signed in (recorded on any authorized request, saved or not)."""
    skip = {"audit_event", "fact_type", "parameter_load", "parameter_value", "app_user"}
    counts = {
        t.fullname: session.scalar(select(func.count()).select_from(t)) or 0
        for t in Base.metadata.sorted_tables
        if t.name not in skip and not t.name.startswith("zz_test_")
    }
    return {name: n for name, n in counts.items() if n}


# -- submitting and reading back --------------------------------------------------------


@pytest.mark.parametrize("descending", [False, True])
def test_an_application_reads_back_as_submitted(
    api: TestClient,
    db_session: Session,
    body: Body,
    worker: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    descending: bool,
) -> None:
    # A relationship is stored from the lower person id to the higher, so check both orders.
    ids = iter(sorted((uuid.uuid4() for _ in range(5)), reverse=descending))
    monkeypatch.setattr(person_module, "Person", lambda status: Person(id=next(ids), status=status))
    body["people"] += [{**p, "ref": f"p{n}"} for n, p in enumerate(_people("hh005"), start=4)]
    body["relationships"].append({"kind": "spouse", "a": "p4", "b": "p5"})
    body["living_together"].append(["p4", "p5"])
    response = api.post(URL, json=body, headers=worker)
    assert response.status_code == 201
    created = response.json()
    assert set(created) == {"application_id", "people"}
    assert [p["ref"] for p in created["people"]] == ["p1", "p2", "p3", "p4", "p5"]

    shown = api.get(f"{URL}/{created['application_id']}", headers=worker)
    assert shown.status_code == 200
    recorded = shown.json()
    assert _without_ids(recorded) == body
    assert recorded["application_id"] == created["application_id"]
    assert recorded["status"] == "submitted"
    assert [{"ref": p["ref"], "person_id": p["person_id"]} for p in recorded["people"]] == created[
        "people"
    ]


def test_facts_are_self_attested_evidence_with_one_recorded_time(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    application_id, ids = _submit(api, body, worker)
    application = db_session.get_one(Application, uuid.UUID(application_id))
    assert (application.application_date, application.created_by) == (FILED, "worker-0001")
    assert application.applicant_person_id == ids["p2"]

    rows: list[EvidenceBase] = []
    for mapper in Base.registry.mappers:
        model = mapper.class_
        if not issubclass(model, EvidenceBase) or model.__tablename__.startswith("zz_test_"):
            continue
        rows += db_session.scalars(select(model)).all()
    assert {r.__tablename__ for r in rows} == {
        *("person_name", "person_demographic", "immigration_status", "disability"),
        *("relationship", "parental_control", "living_group_member", "meal_group_member"),
        *("income", "expense", "resource_valuation", "resource_ownership"),
    }
    for row in rows:
        assert row.source is EvidenceSource.SELF_ATTESTED
        assert row.verification_status is VerificationStatus.UNVERIFIED
        assert row.reported_on == FILED
        assert (row.valid_period.lower, row.valid_period.upper) == (FILED, None)
        assert row.recorded_period.lower == application.created_at


def test_facts_mean_the_same_to_the_services_that_read_them(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    _, ids = _submit(api, body, worker)
    grandmother, mother, child = ids["p1"], ids["p2"], ids["p3"]
    graph = HouseholdGraph(db_session)
    assert graph.relationship_between(grandmother, mother, FILED) == {RelationshipType.PARENT}
    assert graph.relationship_between(child, mother, FILED) == {RelationshipType.CHILD}
    assert graph.controllers_of(child, FILED) == {grandmother}
    assert graph.controllers_of(grandmother, FILED) == set()
    assert graph.co_residents(mother, FILED) == {grandmother, child}
    assert graph.meal_group_of(mother, FILED) == {mother, child}
    assert graph.meal_group_of(grandmother, FILED) == {grandmother}

    status = StatusEvidence(db_session)
    immigration = status.immigration_status(grandmother, FILED)
    assert immigration is not None
    assert immigration.status is ImmigrationStatus.REFUGEE
    (disability,) = status.disabilities_of(grandmother, FILED)
    assert disability.determined_by is DisabilitySource.SELF_REPORTED
    assert status.disabilities_of(mother, FILED) == []

    money = FinancialEvidence(db_session)
    (wages,) = money.incomes_of(mother, FILED)
    assert (wages.income_type, wages.amount, wages.frequency) == (
        IncomeType.WAGES,
        Decimal("521.07"),
        Frequency.BIWEEKLY,
    )
    (savings,) = money.resources_of(grandmother, FILED)
    assert savings.valuation.resource_type is ResourceType.SAVINGS
    assert savings.valuation.fair_market_value == Decimal("342.18")
    assert savings.ownership.ownership_share == 1

    # What the application does not ask is stored as unknown, not as a likely answer.
    (about,) = PersonService(db_session).demographics.as_of(FILED, person_id=child)
    assert about.sex_at_birth is SexAtBirth.UNKNOWN
    assert about.preferred_language == "und"


def test_relationship_kinds_are_those_of_the_snap_rule() -> None:
    ours, rule = RelationshipItem.model_fields, SnapRelationship.model_fields
    assert ours["kind"].annotation == rule["kind"].annotation


def test_later_corrections_do_not_change_the_application_as_recorded(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    application_id, ids = _submit(api, body, worker)
    money = FinancialEvidence(db_session)
    (wages,) = money.incomes_of(ids["p2"], FILED)
    by_worker = Provenance(source=EvidenceSource.DOCUMENT, change_reason="pay stub")
    money.income.correct(wages.fact_id, by_worker, amount=Decimal("600.00"))
    people = PersonService(db_session)
    people.add_name(  # an alias recorded later is not part of the application either
        ids["p2"],
        by_worker,
        FILED,
        person_module.NameIn("Synthetic", "Alias", name_use=NameUse.ALIAS),
    )
    db_session.commit()
    assert [i.amount for i in money.incomes_of(ids["p2"], FILED)] == [Decimal("600.00")]
    shown = api.get(f"{URL}/{application_id}", headers=worker).json()
    assert _without_ids(shown) == body


@pytest.mark.parametrize(
    ("sent", "stored", "shown"),
    [("22.50", "22.50", "22.5"), ("0", "0", "0"), ("168", "168", "168")],
)
def test_hourly_pay_is_recorded_as_the_rate_and_the_weekly_hours(
    api: TestClient,
    db_session: Session,
    body: Body,
    worker: dict[str, str],
    sent: str,
    stored: str,
    shown: str,
) -> None:
    wages = {"person": "p2", "type": "wages", "amount": "18.25", "frequency": "hourly"}
    body["income"][1] = wages | {"hours_per_week": sent}
    application_id, ids = _submit(api, body, worker)
    (row,) = FinancialEvidence(db_session).incomes_of(ids["p2"], FILED)
    assert (row.amount, row.frequency) == (Decimal("18.25"), Frequency.HOURLY)
    assert row.hours_per_week == Decimal(stored)
    income = api.get(f"{URL}/{application_id}", headers=worker).json()["income"]
    assert income[1] == wages | {"hours_per_week": shown}
    assert "hours_per_week" not in income[0]


def test_a_field_added_later_does_not_turn_a_retry_into_a_conflict(body: Body) -> None:
    """The hash of an application without hourly pay, or without what a resource is used for, is
    what it was before those were added to the contract (#183), so a retry across that deployment is
    still the same application (#127)."""
    before = json.dumps(
        {
            k: v
            for k, v in SnapApplicationIn(**body).model_dump(mode="json").items()
            if k not in {"submission_key", "income", "resources"}
        }
        | {"income": body["income"], "resources": body["resources"]},  # with fields added later
        sort_keys=True,
    )
    assert _content_hash(SnapApplicationIn(**body)) == hashlib.sha256(before.encode()).hexdigest()


def test_empty_lists_are_answers_and_amounts_are_normalized(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    body |= {key: [] for key in ("relationships", "living_together", "expenses", "resources")}
    body |= {"purchase_and_prepare_together": [], "people": body["people"][:1], "applicant": "p1"}
    body["income"] = [
        {"person": "p1", "type": "ssi", "amount": "9", "frequency": "monthly"},
    ]
    body["people"][0]["given_name"] = f"  {body['people'][0]['given_name']} "
    application_id, _ = _submit(api, body, worker)
    shown = api.get(f"{URL}/{application_id}", headers=worker).json()
    assert shown["income"][0]["amount"] == "9.00"
    assert shown["people"][0]["given_name"] == body["people"][0]["given_name"].strip()
    assert shown["expenses"] == shown["living_together"] == []


def test_an_unknown_application_is_not_found(
    api: TestClient, db_session: Session, worker: dict[str, str]
) -> None:
    missing = api.get(f"{URL}/{uuid.uuid4()}", headers=worker)
    assert (missing.status_code, missing.json()) == (404, {"detail": "application not found"})


# -- all or nothing, and nothing leaks ---------------------------------------------------


def test_a_database_failure_saves_nothing_and_leaks_nothing(
    api: TestClient,
    db_session: Session,
    body: Body,
    worker: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Fails after every fact is written, on a statement whose parameters include a name."""
    record = SnapApplicationService._record_finances
    attempted: dict[str, Any] = {}

    def then_fail(self: SnapApplicationService, body: Any, ids: Any, reported: Any) -> None:
        record(self, body, ids, reported)
        attempted.update(_written(self.session))
        person = body.people[0]
        self.session.add(
            PersonName(
                fact_id=uuid.uuid4(),
                lineage_id=uuid.uuid4(),
                valid_period=Range(empty=True),
                source=EvidenceSource.SELF_ATTESTED,
                person_id=ids["p1"],
                name_use=NameUse.ALIAS,
                given_name=person.given_name,
                family_name=person.family_name,
            )
        )
        try:
            self.session.flush()
        except DBAPIError as exc:
            attempted["message"] = str(exc)
            raise

    monkeypatch.setattr(SnapApplicationService, "_record_finances", then_fail)
    response = api.post(URL, json=body, headers=worker)
    assert (response.status_code, response.json()) == (500, {"detail": "Internal Server Error"})
    assert attempted["person"] == 3 and attempted["income"] == 2
    assert _written(db_session) == {}

    name = body["people"][0]["family_name"]
    assert "[SQL parameters hidden" in attempted["message"]
    assert name not in attempted["message"]
    logged = capsys.readouterr()
    assert name not in logged.out + logged.err
    (failure,) = [
        event
        for event in map(json.loads, logged.out.strip().splitlines())
        if event["event"] == "database_error"
    ]
    assert failure["error"] == "IntegrityError"
    assert failure["sqlstate"] == "23514"
    assert failure["constraint"].endswith("valid_period_not_empty")


def test_nothing_is_saved_when_the_disclosure_cannot_be_recorded(
    api: TestClient,
    db_session: Session,
    body: Body,
    worker: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise RuntimeError("audit log unavailable")

    monkeypatch.setattr("app.services.audit.AuditLog.record_disclosure", refuse)
    with pytest.raises(RuntimeError, match="audit log unavailable"):
        api.post(URL, json=body, headers=worker)
    assert _written(db_session) == {}


def _set(path: str, value: Any) -> Callable[[Body], None]:
    *parents, last = [int(p) if p.isdigit() else p for p in path.split(".")]

    def change(body: Body) -> None:
        target: Any = body
        for key in parents:
            target = target[key]
        if last == "+":
            target.append(value)
        else:
            target[last] = value

    return change


def _future_date(body: Body) -> None:
    """Set the application date to tomorrow, computed when the request is made, not at import, so a
    run that crosses UTC midnight cannot leave the date no longer in the future."""
    body["application_date"] = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()


INVALID = [
    # refs that do not resolve, wherever they are used
    (_set("applicant", "p9"), "applicant", "unknown_ref"),
    (_set("relationships.0.a", "p9"), "relationships.0.a", "unknown_ref"),
    (_set("relationships.0.b", "p9"), "relationships.0.b", "unknown_ref"),
    (_set("living_together.0.1", "p9"), "living_together.0.1", "unknown_ref"),
    (
        _set("purchase_and_prepare_together.1.0", "p9"),
        "purchase_and_prepare_together.1.0",
        "unknown_ref",
    ),
    (_set("income.1.person", "p9"), "income.1.person", "unknown_ref"),
    (_set("expenses.0.paid_by", "p9"), "expenses.0.paid_by", "unknown_ref"),
    (_set("resources.0.owner", "p9"), "resources.0.owner", "unknown_ref"),
    (_set("people.1.ref", "p1"), "people.1.ref", "duplicate_ref"),
    # facts that contradict each other
    (_set("relationships.0.b", "p1"), "relationships.0.b", "same_person"),
    (
        _set("relationships.+", {"kind": "spouse", "a": "p2", "b": "p1"}),
        "relationships.3",
        "duplicate_relationship",
    ),
    (
        _set("relationships.+", {"kind": "parental_control", "a": "p3", "b": "p1"}),
        "relationships.3",
        "duplicate_relationship",
    ),
    (_set("living_together.+", ["p1"]), "living_together.1.0", "already_in_group"),
    (
        _set("purchase_and_prepare_together.0.+", "p1"),
        "purchase_and_prepare_together.0.1",
        "already_in_group",
    ),
    (_set("living_together.+", []), "living_together.1", "empty_group"),
    (_future_date, "application_date", "date_in_future"),
    (_set("people.2.birth_date", "2026-11-05"), "people.2.birth_date", "birth_after_application"),
    (_set("people.0.birth_date", "1895-12-31"), "people.0.birth_date", "birth_too_early"),
    # values that cannot be stored as given
    (_set("income.0.frequency", "hourly"), "income.0.hours_per_week", "hours_required"),
    (_set("income.0.hours_per_week", "20"), "income.0.hours_per_week", "hours_not_hourly"),
    (_set("income.0.hours_per_week", "168.01"), "income.0.hours_per_week", "too_many_hours"),
    (_set("income.0.hours_per_week", "-1"), "income.0.hours_per_week", "string_pattern_mismatch"),
    (_set("income.0.hours_per_week", 20), "income.0.hours_per_week", "string_type"),
    (_set("expenses.0.hours_per_week", "20"), "expenses.0.hours_per_week", "extra_forbidden"),
    (_set("expenses.0.frequency", "hourly"), "expenses.0.frequency", "hourly_not_supported"),
    (_set("people.0.birth_date", 0), "people.0.birth_date", "date_format"),
    (_set("people.0.birth_date", "19580208"), "people.0.birth_date", "date_format"),
    (_set("people.0.disabled", "no"), "people.0.disabled", "bool_type"),
    (_set("people.0.given_name", "  "), "people.0.given_name", "string_too_short"),
    (_set("people.0.given_name", "a\u0000b"), "people.0.given_name", "string_pattern_mismatch"),
    (_set("people.0.ssn", "not accepted"), "people.0.ssn", "extra_forbidden"),
    (_set("income.0.amount", 913.4), "income.0.amount", "string_type"),
    (_set("income.0.amount", "-1.00"), "income.0.amount", "string_pattern_mismatch"),
    (_set("income.0.amount", "1.005"), "income.0.amount", "string_pattern_mismatch"),
    (_set("resources.0.value", "99999999999"), "resources.0.value", "string_pattern_mismatch"),
    (_set("people", []), "people", "too_short"),
]


@pytest.mark.parametrize(("change", "where", "code"), INVALID)
def test_invalid_input_names_the_field_saves_nothing_and_echoes_nothing(
    api: TestClient,
    db_session: Session,
    body: Body,
    worker: dict[str, str],
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Body], None],
    where: str,
    code: str,
) -> None:
    names = {p["family_name"] for p in body["people"]}
    change(body)
    response = api.post(URL, json=body, headers=worker)
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert all(set(e) == {"type", "loc", "msg"} for e in errors)
    found = {(".".join(str(x) for x in e["loc"]), e["type"]) for e in errors}
    assert (f"body.{where}", code) in found
    assert _written(db_session) == {}
    logged = capsys.readouterr()
    assert not [n for n in names if n in response.text + logged.out + logged.err]


@pytest.mark.parametrize("field", ["income", "relationships", "people", "application_date"])
def test_a_missing_answer_is_refused_without_repeating_the_rest(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str], field: str
) -> None:
    del body[field]
    response = api.post(URL, json=body, headers=worker)
    assert response.status_code == 422
    assert response.json() == {
        "detail": [{"type": "missing", "loc": ["body", field], "msg": "Field required"}]
    }


def test_every_problem_is_reported_at_once(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    body["applicant"] = "p8"
    body["income"][0]["person"] = "p9"
    response = api.post(URL, json=body, headers=worker)
    assert [e["loc"] for e in response.json()["detail"]] == [
        ["body", "applicant"],
        ["body", "income", 0, "person"],
    ]


# -- who may, and what is recorded about it ----------------------------------------------


def _events(session: Session, actor: str, action: AuditAction) -> dict[str, AuditEvent]:
    events = session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == actor, AuditEvent.action == action)
    ).all()
    by_table = {e.resource_type: e for e in events}
    assert len(by_table) == len(events) or action is AuditAction.CREATE
    return by_table


def test_filing_and_reading_are_audited(
    api: TestClient, db_session: Session, body: Body, mint: Mint
) -> None:
    filer = bearer(mint(sub="assister-0001", roles=("assister",)))
    application_id, ids = _submit(api, body, filer)
    everyone = set(ids.values())
    created = _events(db_session, "assister-0001", AuditAction.CREATE)
    assert created["application"].resource_ids == [uuid.UUID(application_id)]
    assert set(created["application_person"].subject_person_ids) == everyone
    assert {"person", "person_name", "income", "resource_valuation"} <= set(created)
    told = _events(db_session, "assister-0001", AuditAction.READ)
    assert set(told) == {"application_person"}
    assert set(told["application_person"].subject_person_ids) == everyone

    reader = bearer(mint(sub="worker-0002"))
    assert api.get(f"{URL}/{application_id}", headers=reader).status_code == 200
    seen = _events(db_session, "worker-0002", AuditAction.READ)
    assert set(seen) == {
        *("application", "application_person", "person_name", "person_demographic"),
        *("immigration_status", "disability", "relationship", "parental_control"),
        *("living_group_member", "meal_group_member", "income", "expense"),
        *("resource_ownership", "resource_valuation"),
    }
    assert set(seen["person_name"].subject_person_ids) == everyone
    assert seen["person_name"].fields == ["given_name", "family_name"]
    assert seen["disability"].subject_person_ids == [ids["p1"]]
    assert seen["disability"].data_classes == ["phi"]
    for table, event in seen.items():
        columns = {c.name for c in Base.metadata.tables[table].columns}
        assert event.fields and set(event.fields) <= columns, table


@pytest.mark.parametrize(
    "role", ["applicant", "authorized_representative", "policy_admin", "auditor"]
)
def test_other_roles_are_refused(
    api: TestClient, db_session: Session, body: Body, mint: Mint, role: str
) -> None:
    headers = bearer(mint(sub="other-0001", roles=(role,)))
    assert api.post(URL, json=body, headers=headers).status_code == 403
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=headers).status_code == 403
    refused = db_session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "other-0001").order_by(AuditEvent.seq)
    ).all()
    assert [(e.outcome, e.fields) for e in refused] == [
        (Outcome.DENIED, [f"POST {URL}", "person:write"]),
        (Outcome.DENIED, [f"GET {URL}/{{application_id}}", "person:read"]),
    ]
    assert _written(db_session) == {}


def test_signing_in_comes_before_validation(api: TestClient) -> None:
    assert api.post(URL, json={}).status_code == 401
    assert api.get(f"{URL}/{uuid.uuid4()}").status_code == 401


# -- the tables --------------------------------------------------------------------------


def test_applications_are_hidden_without_a_context(
    api: TestClient, db_session: Session, body: Body, worker: dict[str, str]
) -> None:
    _submit(api, body, worker)
    count = select(func.count())
    assert db_session.scalar(count.select_from(Application)) == 1
    assert db_session.scalar(count.select_from(ApplicationPerson)) == 3
    token = core_audit._context.set(None)
    try:
        assert db_session.scalar(count.select_from(Application)) == 0
        assert db_session.scalar(count.select_from(ApplicationPerson)) == 0
    finally:
        core_audit._context.reset(token)


def test_an_application_cannot_be_changed(
    api: TestClient,
    db_session: Session,
    owner_session: Session,
    body: Body,
    worker: dict[str, str],
) -> None:
    _submit(api, body, worker)
    for statement in (
        "UPDATE application SET application_date = '2026-01-01'",
        "DELETE FROM application",
        "UPDATE application_person SET ref = 'p7'",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            db_session.execute(text(statement))
        db_session.rollback()
    # Who was on the application is fixed even for the owner.
    with pytest.raises(DBAPIError, match="rows are immutable"):
        owner_session.execute(text("UPDATE application_person SET ref = 'p7'"))
    owner_session.rollback()


def test_every_field_is_required(api: TestClient, body: Body) -> None:
    """An empty list is an answer; a missing one is not. The only field a client may leave out is
    the optional ``submission_key`` (#127)."""
    schema = api.get("/openapi.json").json()["components"]["schemas"]["SnapApplicationIn"]
    optional = {"submission_key"}
    assert set(schema["required"]) == set(body)
    assert set(schema["properties"]) == set(body) | optional
