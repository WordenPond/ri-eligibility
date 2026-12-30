"""What is waiting on a worker (#48): applications to decide, notices to give, changes to decide
and renewals due, all worked out from what is on record (docs/architecture/task-queues.md)."""

import uuid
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
from app.services.facts import PersonFactService
from app.services.snap_clock import SnapClock
from app.services.snap_determinations import SnapDeterminationService
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_ltss_applications import URL, Mint, body, file, reviewed, worker
from tests.test_magi_applications import alone as magi_alone
from tests.test_magi_applications import decided as magi_decided
from tests.test_magi_applications import file as magi_file
from tests.test_magi_applications import reviewed as magi_reviewed
from tests.test_magi_applications import worker as magi_worker
from tests.test_medicaid_renewals import RENEWAL, _give, _granted, _report_income
from tests.test_medicaid_renewals import decide as renewal_decide
from tests.test_medicaid_renewals import reviewed as renewal_reviewed
from tests.test_medicaid_renewals import worker as renewal_worker
from tests.test_msp_applications import URL as MSP_URL
from tests.test_msp_applications import body as msp_body
from tests.test_msp_applications import file as msp_file
from tests.test_msp_applications import registered  # msp_reviewed's and magi_reviewed's own
from tests.test_msp_applications import reviewed as msp_reviewed
from tests.test_msp_applications import worker as msp_worker
from tests.test_snap_determinations import FILED, Family, _again, _prove_income
from tests.test_snap_determinations import registered as snap_registered

pytestmark = pytest.mark.db

__all__ = [  # fixtures
    "magi_reviewed",
    "magi_worker",
    "msp_reviewed",
    "msp_worker",
    "registered",
    "renewal_reviewed",
    "renewal_worker",
    "reviewed",
    "snap_registered",
    "worker",
]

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


def test_a_month_owed_before_the_application_waits_to_be_restored(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Filed after the household's period ended, delayed by the agency's fault, the new period
    should have begun in the month before the month of application (273.14(e)(3); #45): that
    month waits to be restored until a worker checks it. As in test_snap_recertification, Ana
    applies again on December 2 as if her period had ended October 31."""
    again = date(2026, 12, 2)
    assert family.file().complete().determine()["outcome"] == "pass"
    assert _tasks(family.api, family.worker)["restorations"] == []
    monkeypatch.setattr(SnapDeterminationService, "_periods", lambda *_: [])
    monkeypatch.setattr(SnapDeterminationService, "restored_from", lambda *_: date(2026, 11, 1))
    _again(family, again)
    _prove_income(family, again)
    shown = family.determine()
    assert shown["outcome"] == "pass"

    [owed] = _tasks(family.api, family.worker)["restorations"]
    assert (owed["application_id"], owed["kind"], owed["month"]) == (
        family.application,
        "snap",
        "2026-11-01",
    )
    assert owed["determination_id"] == shown["determination_id"]
    assert owed["person_id"] == str(family.ids["ana"]) and owed["given_name"]

    url = f"/v1/snap/applications/{family.application}/restoration"
    checked = family.api.post(url, json={"benefit_month": "2026-11-01"}, headers=family.worker)
    assert checked.status_code == 201, checked.text
    assert _tasks(family.api, family.worker)["restorations"] == []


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


# -- renewals due (#45, ADR 0008) ----------------------------------------------------------------


def test_an_ltss_renewal_shows_once_within_its_lead_time(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EAD and LTSS share one case (``Program.NON_MAGI_MEDICAID``); the live segment's group
    tells LTSS apart for the worker's page. Shown only within the 30-day IHCC lead time
    (210-RICR-40-00-2 sections 2.8.2.3, 2.9, via 50-00-4 section 4.11(A))."""
    created = file(api, worker, body())
    application, ann = created["application_id"], created["people"][0]["person_id"]
    verify_all(db_session)
    [approved] = api.post(f"{URL}/{application}/determine", headers=worker).json()["determinations"]
    assert approved["outcome"] == "pass"
    due = date.fromisoformat(approved["values"]["period_end"])
    assert _tasks(api, worker)["renewals"] == []  # real today: far from due

    monkeypatch.setattr(SnapClock, "today", lambda self: due - timedelta(days=45))
    assert _tasks(api, worker)["renewals"] == []  # outside the 30-day lead time

    monkeypatch.setattr(SnapClock, "today", lambda self: due - timedelta(days=10))
    [renewal] = _tasks(api, worker)["renewals"]
    assert (renewal["kind"], renewal["person_id"]) == ("ltss", ann)
    assert renewal["renewal_due_date"] == due.isoformat()
    assert renewal["application_id"] == application  # the one to redecide, ex parte


def test_an_msp_renewal_shows_by_its_own_lead_time(
    api: TestClient,
    msp_worker: dict[str, str],
    msp_reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = msp_file(api, msp_worker, msp_body())
    application = created["application_id"]
    api.post(f"{MSP_URL}/{application}/determine", headers=msp_worker)
    verify_all(db_session)
    [approved] = api.post(f"{MSP_URL}/{application}/determine", headers=msp_worker).json()[
        "determinations"
    ]
    assert approved["outcome"] == "pass"
    due = date.fromisoformat(approved["values"]["period_end"])

    monkeypatch.setattr(SnapClock, "today", lambda self: due - timedelta(days=10))
    [renewal] = _tasks(api, msp_worker)["renewals"]
    assert (renewal["kind"], renewal["renewal_due_date"]) == ("msp", due.isoformat())


def test_a_magi_application_is_in_every_queue(
    api: TestClient,
    magi_worker: dict[str, str],
    magi_reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """To decide, its notice to give, and its renewal with its own 60-day lead time
    (210-RICR-30-00-3 section 3.2), each with the page that decides it (#48)."""
    created = magi_file(api, magi_worker, magi_alone(indian_health_eligible=False))
    [waiting] = _tasks(api, magi_worker)["to_decide"]
    assert (waiting["application_id"], waiting["kind"]) == (created["application_id"], "magi")

    verify_all(db_session)
    out = magi_decided(api, magi_worker, created["application_id"])
    [granted] = out["granted"]
    tasks = _tasks(api, magi_worker)
    assert tasks["to_decide"] == []
    [notice] = tasks["notices"]
    decision = out["determinations"][0]["determination_id"]
    assert (notice["determination_id"], notice["kind"]) == (decision, "magi")
    due = date.fromisoformat(granted["end"])

    monkeypatch.setattr(SnapClock, "today", lambda self: due - timedelta(days=90))
    assert _tasks(api, magi_worker)["renewals"] == []  # outside the 60-day lead time

    monkeypatch.setattr(SnapClock, "today", lambda self: due - timedelta(days=10))
    [renewal] = _tasks(api, magi_worker)["renewals"]
    assert (renewal["kind"], renewal["program"]) == ("magi", "magi_medicaid")
    assert renewal["renewal_due_date"] == due.isoformat()
    assert renewal["application_id"] == created["application_id"]


def test_a_renewal_form_is_a_notice_to_give_until_one_is_given(
    api: TestClient,
    renewal_worker: dict[str, str],
    renewal_reviewed: None,
    db_session: Session,
) -> None:
    """The person's 30 days start with the form (42 CFR 435.916(a)(3)(i)), so a renewal that
    waits for it can't be left off the list. Decided again while they have time, there is no new
    form to give."""
    application = _granted(api, renewal_worker, db_session)
    _report_income(db_session, "3300.00")
    [asked] = renewal_decide(api, renewal_worker, application, month=RENEWAL.isoformat())
    assert asked["outcome"] == "pending_verification"

    def forms() -> list[str]:
        notices = _tasks(api, renewal_worker)["notices"]
        return [n["determination_id"] for n in notices if n["month"] == RENEWAL.isoformat()]

    assert forms() == [asked["determination_id"]]
    _give(api, renewal_worker, asked)
    assert forms() == []
    [again] = renewal_decide(api, renewal_worker, application, month=RENEWAL.isoformat())
    assert again["values"]["renewal_form_asked"] is True
    assert forms() == []


# -- who may read it, and the audit log --------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "status"),
    [
        ("eligibility_worker", 200),
        ("supervisor", 200),
        ("hearing_officer", 200),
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

    # That a source was asked in order to renew her says nothing about her circumstances.
    asked = {
        "application_id": application,
        "month": "2027-11-01",
        "data": "income",
        "asked_on": "2026-12-01",
    }
    worked = Provenance(source=EvidenceSource.CASEWORKER, reported_on=date(2026, 12, 1))
    facts = PersonFactService(db_session)
    facts.record(uuid.UUID(ann), "renewal_check", asked, worked, date(2026, 12, 1))
    # Nor does why the agency was late (#367).
    late = {"application_id": application, "reason": "emergency", "began_on": "2026-12-01"}
    facts.record(uuid.UUID(ann), "deadline_delay", late, worked, date(2026, 12, 1))
    # Nor is that something was asked for.
    wanted = {
        "application_id": late["application_id"],
        "item": "resources",
        "asked_on": "2026-12-01",
    }
    facts.record(uuid.UUID(ann), "information_request", wanted, worked, date(2026, 12, 1))
    db_session.commit()
    assert _tasks(api, worker)["changes"] == []

    # She joined a drug plan: a record that wasn't there, and closes nothing.
    said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=date(2026, 12, 2))
    repository = EvidenceRepository(db_session, MedicareEntitlement)
    repository.record(said, date(2026, 12, 1), person_id=ann, part=MedicarePart.D)
    db_session.commit()
    [change] = _tasks(api, worker)["changes"]
    assert (change["application_id"], change["changes"]) == (application, 1)
