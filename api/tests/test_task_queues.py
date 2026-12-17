"""What is waiting on a worker (#48): applications to decide, notices to give and changes to
decide, all worked out from what is on record (docs/architecture/task-queues.md)."""

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.audit import AuditEvent
from app.models.financial import Income
from app.models.status import MedicareEntitlement, MedicarePart
from app.services.evidence import EvidenceRepository, Provenance
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_ltss_applications import URL, Mint, body, file, reviewed, worker
from tests.test_snap_determinations import FILED, Family
from tests.test_snap_determinations import registered as snap_registered

pytestmark = pytest.mark.db

__all__ = ["reviewed", "snap_registered", "worker"]  # fixtures, used by name

TASKS = "/v1/tasks"


def _tasks(api: TestClient, who: dict[str, str]) -> Any:
    response = api.get(TASKS, headers=who)
    assert response.status_code == 200, response.text
    return response.json()


def _ids(tasks: list[dict[str, Any]], key: str = "application_id") -> list[str]:
    return [t[key] for t in tasks]


@pytest.fixture
def family(
    api: TestClient, db_session: Session, mint: Mint, snap_registered: None, reviewed: None
) -> Family:
    return Family(api, db_session, mint)


def test_a_snap_application_waits_to_be_decided_then_for_its_notice(family: Family) -> None:
    family.file()
    [waiting] = _tasks(family.api, family.worker)["to_decide"]
    assert (waiting["application_id"], waiting["kind"]) == (family.application, "snap")
    assert waiting["person_id"] == str(family.ids["ana"])
    assert waiting["given_name"] and waiting["waiting_on"] == "agency"
    assert waiting["decide_by"] == (FILED + timedelta(days=30)).isoformat()
    assert _tasks(family.api, family.worker)["notices"] == []

    shown = family.complete().determine()
    assert shown["outcome"] == "pass"
    tasks = _tasks(family.api, family.worker)
    assert tasks["to_decide"] == []
    [notice] = tasks["notices"]
    assert (notice["determination_id"], notice["kind"], notice["outcome"]) == (
        shown["determination_id"],
        "snap",
        "pass",
    )

    given = f"/v1/determinations/{shown['determination_id']}/notice/given"
    recorded = family.api.post(
        given, json={"language": "en", "method": "in_person"}, headers=family.worker
    )
    assert recorded.status_code == 201, recorded.text
    assert _tasks(family.api, family.worker)["notices"] == []


def test_a_notice_of_what_is_missing_is_a_notice_to_give(family: Family) -> None:
    family.file()
    shown = family.determine()
    assert shown["outcome"] not in ("pass", "fail")
    tasks = _tasks(family.api, family.worker)
    assert _ids(tasks["to_decide"]) == [family.application]
    assert _ids(tasks["notices"], "determination_id") == [shown["determination_id"]]


def test_an_ltss_application_then_a_change_after_its_approval(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    application, ann = created["application_id"], created["people"][0]["person_id"]
    pending = api.post(f"{URL}/{application}/determine", headers=worker).json()
    tasks = _tasks(api, worker)
    assert [(t["application_id"], t["kind"]) for t in tasks["to_decide"]] == [(application, "ltss")]
    assert tasks["to_decide"][0]["waiting_on"] is None  # SNAP's clock only
    # Not decided: a Medicaid application has no notice of what is missing.
    assert pending["determinations"][0]["outcome"] not in ("pass", "fail")
    assert tasks["notices"] == []

    verify_all(db_session)
    [approved] = api.post(f"{URL}/{application}/determine", headers=worker).json()["determinations"]
    assert approved["outcome"] == "pass"
    tasks = _tasks(api, worker)
    assert tasks["to_decide"] == []
    assert _ids(tasks["notices"], "determination_id") == [approved["determination_id"]]
    assert tasks["changes"] == []

    # Her pension went up: recorded after the decision read the evidence.
    [pension] = db_session.scalars(
        select(Income).where(Income.person_id == ann, func.upper_inf(Income.recorded_period))
    ).all()
    said = Provenance(
        source=pension.source,
        verification_status=VerificationStatus.VERIFIED,
        reported_on=date(2026, 12, 2),
    )
    EvidenceRepository(db_session, Income).correct(pension.fact_id, said, amount=1600)
    db_session.commit()
    [change] = _tasks(api, worker)["changes"]
    assert (change["application_id"], change["kind"], change["person_id"]) == (
        application,
        "ltss",
        ann,
    )
    assert change["determination_id"] == approved["determination_id"]
    assert change["changes"] == 1  # one record, though two of its versions changed
    assert change["changed_at"] > change["decided_at"]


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
def test_who_may_read_it(api: TestClient, mint: Mint, role: str, status: int) -> None:
    someone = bearer(mint(sub="someone-0001", roles=(role,)))
    assert api.get(TASKS, headers=someone).status_code == status
    assert api.get(TASKS).status_code == 401


def test_reading_it_is_audited_without_a_value(
    api: TestClient, mint: Mint, reviewed: None, db_session: Session
) -> None:
    reader = bearer(mint(sub="worker-0004"))
    created = file(api, reader, body())
    api.post(f"{URL}/{created['application_id']}/determine", headers=reader)
    since = db_session.scalar(select(AuditEvent.seq).order_by(AuditEvent.seq.desc()).limit(1))

    _tasks(api, reader)
    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.seq > since,
            AuditEvent.actor_id == "worker-0004",
            AuditEvent.action == "read",
        )
    ).all()
    shown = {e.resource_type: e for e in events}
    assert {"application", "person_name"} <= set(shown)
    assert [str(i) for i in shown["application"].resource_ids] == [created["application_id"]]
    assert shown["person_name"].fields == ["given_name", "family_name"]
    assert "1500" not in str([e.fields for e in events])


def test_something_newly_recorded_after_an_approval_is_a_change(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, body())
    application, ann = created["application_id"], created["people"][0]["person_id"]
    verify_all(db_session)
    api.post(f"{URL}/{application}/determine", headers=worker)
    assert _tasks(api, worker)["changes"] == []

    # She joined a drug plan: a record that wasn't there, and closes nothing.
    said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=date(2026, 12, 2))
    repository = EvidenceRepository(db_session, MedicareEntitlement)
    repository.record(said, date(2026, 12, 1), person_id=ann, part=MedicarePart.D)
    db_session.commit()
    [change] = _tasks(api, worker)["changes"]
    assert (change["application_id"], change["changes"]) == (application, 1)
