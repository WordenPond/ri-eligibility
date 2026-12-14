"""The history of what was recorded about a household (#156), through the API as its own role:
docs/architecture/snap-answers.md, "The history of a record"."""

import json
import uuid
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.audit import AuditEvent
from app.models.financial import Frequency, IncomeType
from app.models.household import RelationshipType
from app.models.status import DisabilitySource, DisabilityType, FacilityType
from app.services.evidence import Provenance
from app.services.snap_history import SnapHistory
from tests.auth_helpers import bearer
from tests.snap_answers_helpers import FILED, LATER, PROOF, SAID, Worker
from tests.test_snap_determinations import PROVED, URL, Body, Mint, registered, reviewed
from tests.test_snap_determinations import SAID as REPORTED

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


@pytest.fixture
def filed(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Worker:
    worker = Worker(api, db_session, mint)
    worker.file()
    return worker


def _read(worker: Worker, record_id: str | None = None, status: int = 200) -> Any:
    response = worker.api.get(
        f"{URL}/{worker.application}/history",
        params={"record_id": record_id} if record_id else {},
        headers=worker.worker,
    )
    assert response.status_code == status, response.text
    return response.json()


def _history(worker: Worker, record: Body) -> Body:
    (found,) = _read(worker, record["record_id"])["records"]
    return found  # type: ignore[no-any-return]


def _of_kind(worker: Worker, kind: str) -> list[Body]:
    return [r for r in _read(worker)["records"] if r["kind"] == kind]


def _ends_meet(history: Body) -> None:
    """Each version begins when the one before it ended."""
    versions = history["versions"]
    for before, after in pairwise(versions):
        assert before["superseded_at"] == after["recorded_at"]


# -- what it shows -----------------------------------------------------------------------------


def test_what_was_said_what_contradicted_it_and_what_settled_it(filed: Worker, mint: Mint) -> None:
    filer = filed.worker
    wages = filed.record("income")
    filed.worker = bearer(mint(sub="worker-0002"))
    (doubted,) = filed.act(wages, "contradict")["records"]
    filed.worker = bearer(mint(sub="supervisor-0001", roles=("supervisor",)))
    (settled,) = filed.say(
        "income",
        wages["record_id"],
        {"type": "wages", "amount": "3250", "frequency": "monthly"},
        PROOF,
        version=doubted["version"],
    )
    filed.worker = filer
    history = _history(filed, wages)
    _ends_meet(history)
    assert (history["record_id"], history["kind"]) == (wages["record_id"], "income")
    assert history["person_id"] == str(filed.ids["ana"])
    assert history["on_record"] is True
    said, contradicted, proved = history["versions"]
    assert [v["version"] for v in history["versions"]] == [
        r["version"] for r in (wages, doubted, settled)
    ]
    assert [v["answers"]["amount"] for v in history["versions"]] == ["3100.00"] * 2 + ["3250.00"]
    assert [v["recorded_by"] for v in history["versions"]] == [
        "worker-0001",
        "worker-0002",
        "supervisor-0001",
    ]
    assert [v["verification"] for v in history["versions"]] == [
        "unverified",
        "discrepant",
        "verified",
    ]
    assert (said["source"], said["contradicted_by"]) == ("self_attested", None)
    assert (contradicted["contradicted_by"], contradicted["contradicted_on"]) == ("swica", LATER)
    assert (proved["source"], proved["reported_on"]) == ("document", LATER)
    assert proved["superseded_at"] is None
    assert not any(v["ruled_out"] for v in history["versions"])


def test_what_was_ruled_out_is_found_with_what_shows_it(filed: Worker) -> None:
    ben = filed.ids["ben"]
    filed.status.record_disability(
        ben, DisabilityType.DISABLED, DisabilitySource.SSA, PROVED, FILED
    )
    filed.session.commit()
    finding = filed.record("disability-finding")
    filed.act(finding, "rule-out", source="fdsh_ssa")
    assert filed.records("disability-finding") == []

    (history,) = _of_kind(filed, "disability-finding")
    assert history == _history(filed, finding)
    _ends_meet(history)
    assert history["on_record"] is False
    believed, closing = history["versions"]
    assert (believed["ruled_out"], believed["recorded_by"]) == (False, "test-suite")
    assert (closing["ruled_out"], closing["recorded_by"]) == (True, "worker-0001")
    assert (closing["source"], closing["reported_on"]) == ("fdsh_ssa", LATER)
    assert closing["superseded_at"] is None
    assert closing["answers"] == believed["answers"] == {"determined_by": "ssa"}


def test_an_owner_who_was_taken_off(filed: Worker) -> None:
    """What proves that Ben owns nothing proves no answer about his share."""
    ana, ben = str(filed.ids["ana"]), str(filed.ids["ben"])
    seen = filed.record("resources")
    both = [{"person_id": p, "share": "0.5", "can_access": True} for p in (ana, ben)]
    filed.say("resources", seen["record_id"], {"owners": both}, version=seen["version"])
    share = filed.record("resource-ownership", "ben")
    assert share["answers"]["can_access"] is None  # said without proof, so it can be a placeholder
    only = {
        "owners": [{"person_id": ana, "share": "1", "can_access": True}],
        "value": "812.40",
        "owed": "0",
    }
    version = filed.record("resources")["version"]
    filed.say("resources", seen["record_id"], only, PROOF, version=version)

    history = _history(filed, share)
    said, closing = history["versions"]
    assert (history["on_record"], closing["ruled_out"]) == (False, True)
    assert closing["answers"] == said["answers"] == share["answers"]
    assert (closing["proved"], closing["without_proof"]) == ([], [])
    worth = _history(filed, seen)
    assert worth["person_id"] is None
    assert worth["versions"][-1]["recorded_by"] == "worker-0001"
    assert [o["person_id"] for o in worth["versions"][-1]["answers"]["owners"]] == [ana]


def test_something_taken_back_without_a_reason(filed: Worker) -> None:
    """Nothing in the API does that, but the evidence allows it."""
    job = filed.money.employment.record(
        REPORTED, FILED, person_id=filed.ids["ben"], employer_name="Synthetic Grocery"
    )
    filed.session.commit()
    filed.money.employment.retract(job.fact_id)
    filed.session.commit()
    (history,) = _of_kind(filed, "job")
    (only,) = history["versions"]
    assert (history["on_record"], only["ruled_out"]) == (False, False)
    assert only["superseded_at"] is not None


def test_each_answer_that_is_proved_already_names_its_proof(filed: Worker) -> None:
    filed.say("work-status", "ben", {"unfit": True}, PROOF)
    record = filed.record("work-status", "ben")
    filed.say(
        "work-status",
        "ben",
        {"weekly_hours": "9"},
        wait_for_proof=True,
    )
    latest = _history(filed, record)["versions"][-1]
    assert latest["verification"] == "unverified"
    assert latest["proved"] == [{"answer": "unfit", "source": "document", "seen_on": LATER}]


def test_records_that_follow_each_other_say_so(filed: Worker) -> None:
    wages = filed.record("income")
    changed = {"changed_on": "2026-11-15", "version": wages["version"]}
    filed.say("income", wages["record_id"], {"amount": "2000"}, SAID, **changed)
    first, second = _of_kind(filed, "income")
    assert first["series_id"] == second["series_id"]
    assert first["record_id"] == wages["record_id"] != second["record_id"]
    assert first["versions"][-1]["valid_to"] == second["versions"][0]["valid_from"] == "2026-11-15"
    assert [r["versions"][-1]["answers"]["amount"] for r in (first, second)] == [
        "3100.00",
        "2000.00",
    ]


def test_who_lives_and_eats_together_is_shown_as_it_was_recorded(filed: Worker) -> None:
    for request in ("lives-together", "eats-together"):
        before = filed.record(request, "ben")
        assert before["answers"] == {"together": True}
        filed.say(request, "ben", {"together": False}, version=before["version"])
        found = [r for r in _of_kind(filed, request) if r["person_id"] == str(filed.ids["ben"])]
        said = [v["answers"]["together"] for r in found for v in r["versions"]]
        assert (said[0], said[-1]) == (True, False)


def test_relationships_say_who_is_whose_parent(filed: Worker) -> None:
    ana, ben, kim = (str(filed.ids[r]) for r in ("ana", "ben", "kim"))
    said = [r["versions"][0]["answers"] for r in _of_kind(filed, "relationships")]
    assert {"a": ana, "b": ben, "kind": "spouse"} in said
    assert {"a": ana, "b": kim, "kind": "parent"} in said
    assert len(said) == 5
    # One that makes no difference to SNAP is not shown, as in ``GET /records``.
    filed.graph.relate(
        filed.ids["kim"], filed.ids["leo"], RelationshipType.SIBLING, REPORTED, FILED
    )
    filed.session.commit()
    assert len(_of_kind(filed, "relationships")) == 5


def test_the_latest_version_is_what_is_on_record(filed: Worker) -> None:
    """The same answers, sources and proof as ``GET /records``, for every kind of record."""
    filed.answer_everything()
    filed.say("student-status", "ana", {"enrollment": "not_enrolled"})
    filed.say("work-status", "ben", {"unfit": True}, PROOF)
    filed.say("immigration-status", "ben", {"status": "us_citizen"}, PROOF)
    filed.answer("pregnancy", {"expected_due_date": "2027-02-01", "number_expected": 1}, "ana")
    filed.status.record_disability(
        filed.ids["ben"], DisabilityType.DISABLED, DisabilitySource.SSA, PROVED, FILED
    )
    filed.session.commit()
    filed.act(filed.record("expenses", type="rent"), "contradict")
    latest = {
        r["record_id"]: r["versions"][-1] | {"kind": r["kind"], "person_id": r["person_id"]}
        for r in _read(filed)["records"]
        if r["on_record"]
    }
    now = filed.records()
    same = ("kind", "person_id", "answers", "source", "reported_on", "verification")
    same += ("without_proof", "contradicted_by", "contradicted_on", "valid_from", "valid_to")
    for record in now:
        shown = latest.pop(record["record_id"])
        assert {k: shown[k] for k in same} == {k: record[k] for k in same}
        if record["kind"] not in ("resources", "eats-together"):  # theirs depend on others too
            assert shown["version"] == record["version"]
        assert [p["answer"] for p in shown["proved"]] == record["proved"]
    assert latest == {}
    assert len({r["kind"] for r in now}) > 12


def test_it_tells_what_a_decision_was_made_from(filed: Worker) -> None:
    """The version that was on record when it was decided."""
    wages = filed.record("income")
    decided = datetime.fromisoformat(filed.determine()["created_at"])
    filed.act(wages, "verify")
    first, second = _history(filed, wages)["versions"]
    assert datetime.fromisoformat(first["recorded_at"]) <= decided
    assert decided < datetime.fromisoformat(first["superseded_at"])
    assert first["version"] == wages["version"] != second["version"]


# -- what it leaves out ------------------------------------------------------------------------


def test_sensitive_places_and_numbers_are_not_named(filed: Worker) -> None:
    filed.status.admit(
        filed.ids["ben"], FacilityType.SUBSTANCE_USE_TREATMENT, "Synthetic Center", REPORTED, FILED
    )
    filed.answer("pregnancy", {"expected_due_date": "2027-02-01", "number_expected": 1}, "ana")
    filed.answer_everything()
    found = _read(filed)
    (stay,) = [r for r in found["records"] if r["kind"] == "stay"]
    (pregnancy,) = [r for r in found["records"] if r["kind"] == "pregnancy"]
    assert stay["versions"][0]["answers"] == pregnancy["versions"][0]["answers"] == {}
    shown = json.dumps(found)
    for hidden in ("Synthetic Center", "substance", "2027-02-01", "attributes", "change_reason"):
        assert hidden not in shown
    for person in filed.home["people"]:
        assert person["ssn"] not in shown
        assert person["ssn"].replace("-", "") not in shown
        assert person["family_name"] not in shown


def test_what_ended_before_the_application_is_not_shown(filed: Worker) -> None:
    """It can't have been used, so nobody needs to see it."""
    ben = filed.ids["ben"]
    for start, end in (
        (date(2025, 1, 1), FILED),
        (date(2025, 1, 1), FILED + timedelta(days=1)),
    ):
        filed.money.income.record(
            Provenance(EvidenceSource.SELF_ATTESTED, VerificationStatus.UNVERIFIED),
            start,
            end,
            person_id=ben,
            income_type=IncomeType.OTHER,
            amount=10,
            frequency=Frequency.MONTHLY,
        )
    filed.session.commit()
    (shown,) = [r for r in _of_kind(filed, "income") if r["person_id"] == str(ben)]
    assert shown["versions"][0]["valid_to"] == (FILED + timedelta(days=1)).isoformat()


def test_only_records_of_this_application_are_found(filed: Worker, mint: Mint) -> None:
    other = Worker(filed.api, filed.session, mint)
    other.file()
    theirs = other.record("income")["record_id"]
    for record in (theirs, str(uuid.uuid4())):
        assert _read(filed, record, 404) == {"detail": "not found"}
    shown = {r["record_id"] for r in _read(filed)["records"]}
    assert shown.isdisjoint(r["record_id"] for r in other.records())
    filed.application = str(uuid.uuid4())
    assert _read(filed, status=404) == {"detail": "not found"}


# -- who may read it, and the audit log --------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "status"),
    [
        ("eligibility_worker", 200),
        ("supervisor", 200),
        ("assister", 403),
        ("applicant", 403),
        ("authorized_representative", 403),
        ("policy_admin", 403),
        ("auditor", 403),
    ],
)
def test_who_may_read_it(filed: Worker, mint: Mint, role: str, status: int) -> None:
    filed.worker = bearer(mint(sub="someone-0001", roles=(role,)))
    _read(filed, status=status)


def test_reading_it_is_audited_without_any_value(filed: Worker) -> None:
    wages = filed.record("income")
    (doubted,) = filed.act(wages, "contradict")["records"]
    since = filed.event_count()
    history = _history(filed, wages)
    events = filed.session.scalars(select(AuditEvent).order_by(AuditEvent.seq)).all()[since:]
    (event,) = [e for e in events if e.action is AuditAction.READ]
    assert (event.resource_type, event.actor_id) == ("income", "worker-0001")
    assert set(map(str, event.resource_ids)) == {v["version"] for v in history["versions"]}
    assert {wages["version"], doubted["version"]} == set(map(str, event.resource_ids))
    assert event.subject_person_ids == [filed.ids["ana"]]
    assert "amount" in event.fields
    assert "3100" not in str(event.fields)
    filed.session.commit()


def test_a_version_without_an_audit_event_names_nobody(filed: Worker) -> None:
    (history,) = SnapHistory(filed.session, uuid.UUID(filed.application)).read(
        uuid.UUID(filed.record("income")["record_id"])
    )
    (version,) = history.out({}).versions
    assert version.recorded_by is None
    filed.session.commit()
