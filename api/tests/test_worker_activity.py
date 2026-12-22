"""The supervisor's dashboard (ADR 0011, #337): docs/architecture/worker-activity.md.

Through the API: staff are named by their latest sign-in, a supervisor alone reads every
worker's counts and every queue's depth, and reading them discloses nobody.
"""

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditAction, AuditContext, Purpose, acting_as
from app.models.audit import AuditEvent
from app.models.staff import StaffMember
from app.notices.snap import RHODE_ISLAND
from app.services.worker_activity import DEFAULT_DAYS, LONGEST_DAYS
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_msp_applications import (  # noqa: F401 (fixtures)
    FILED,
    Mint,
    body,
    couple,
    decide,
    file,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db

Headers = dict[str, str]
URL = "/v1/supervisor/worker-activity"


@pytest.fixture
def supervisor(mint: Mint) -> Headers:
    return bearer(mint(sub="supervisor-0001", roles=["supervisor"], preferred_username="sup-one"))


@pytest.fixture
def idle(mint: Mint) -> Headers:
    return bearer(mint(sub="worker-0002", preferred_username="idle-worker"))


def _staff(session: Session) -> dict[str, StaffMember]:
    session.expire_all()
    return {s.actor_id: s for s in session.scalars(select(StaffMember))}


def _signed_in(api: TestClient, *who: Headers) -> None:
    for headers in who:
        assert api.get("/v1/me", headers=headers).status_code == 200


def _read(api: TestClient, who: Headers, **query: str) -> Any:
    response = api.get(URL, params=query, headers=who)
    assert response.status_code == 200, response.text
    return response.json()


def _worker(found: dict[str, Any], username: str) -> dict[str, Any]:
    return next(w for w in found["workers"] if w["username"] == username)


def test_staff_are_named_by_their_latest_sign_in(
    api: TestClient,
    db_session: Session,
    mint: Mint,
    worker: Headers,  # noqa: F811
) -> None:
    _signed_in(api, worker)
    [row] = _staff(db_session).values()
    assert (row.actor_id, row.username, row.roles) == (
        "worker-0001",
        "synthetic-user",
        ["eligibility_worker"],
    )
    # An ordinary page load writes nothing.
    seen = row.last_seen_at
    _signed_in(api, worker)
    assert _staff(db_session)["worker-0001"].last_seen_at == seen
    # New roles or a new username are written at once.
    both = mint(
        sub="worker-0001", roles=["eligibility_worker", "supervisor"], preferred_username="w1"
    )
    _signed_in(api, bearer(both))
    row = _staff(db_session)["worker-0001"]
    assert (row.username, row.roles) == ("w1", ["eligibility_worker", "supervisor"])
    assert row.first_seen_at <= seen <= row.last_seen_at
    # A day later, a page load says they are still here.
    with acting_as(AuditContext("worker-0001", ActorType.USER, Purpose.CASE_MANAGEMENT)):
        db_session.execute(
            update(StaffMember).values(last_seen_at=row.last_seen_at - timedelta(days=2))
        )
        db_session.commit()
    _signed_in(api, bearer(both))
    assert _staff(db_session)["worker-0001"].last_seen_at > row.last_seen_at - timedelta(days=1)


def test_only_staff_who_do_casework_are_named(
    api: TestClient, db_session: Session, mint: Mint
) -> None:
    for n, role in enumerate(["applicant", "authorized_representative", "assister", "auditor"]):
        _signed_in(api, bearer(mint(sub=f"not-staff-{n}", roles=[role])))
    assert _staff(db_session) == {}


def test_a_sign_in_writes_only_its_own_row(
    api: TestClient,
    db_session: Session,
    worker: Headers,  # noqa: F811
) -> None:
    _signed_in(api, worker)
    someone_else = AuditContext("worker-0002", ActorType.USER, Purpose.CASE_MANAGEMENT)
    with acting_as(someone_else):
        # Staff read every row...
        assert set(_staff(db_session)) == {"worker-0001"}
        # ...and change none but their own.
        with pytest.raises(DBAPIError, match="row-level security"):
            db_session.add(StaffMember(actor_id="worker-0001", username="x", roles=[]))
            db_session.flush()
        db_session.rollback()
        with pytest.raises(DBAPIError, match="row-level security"):
            db_session.execute(update(StaffMember).values(username="renamed"))
        db_session.rollback()
    assert _staff(db_session)["worker-0001"].username == "synthetic-user"


def test_only_supervisors_read_it(api: TestClient, mint: Mint, worker: Headers) -> None:  # noqa: F811
    assert api.get(URL, headers=worker).status_code == 403
    assert api.get(URL, headers=bearer(mint(roles=["auditor"]))).status_code == 403
    assert api.get(URL).status_code == 401


def test_each_worker_s_counts(
    api: TestClient,
    db_session: Session,
    worker: Headers,  # noqa: F811
    idle: Headers,
    supervisor: Headers,
    reviewed: None,  # noqa: F811
) -> None:
    _signed_in(api, worker, idle, supervisor)
    application = file(api, worker, couple())["application_id"]
    verify_all(db_session)
    [ann, bo] = decide(api, worker, application, month="2026-12-01")
    assert {ann["outcome"], bo["outcome"]} <= {"pass", "fail"}
    given = api.post(
        f"/v1/determinations/{ann['determination_id']}/notice/given",
        json={"language": "en", "method": "by_mail"},
        headers=worker,
    )
    assert given.status_code == 201, given.text
    file(api, worker, body())  # waits to be decided

    found = _read(api, supervisor)
    today = datetime.now(RHODE_ISLAND).date()
    assert (found["since"], found["until"]) == (
        (today - timedelta(days=DEFAULT_DAYS - 1)).isoformat(),
        today.isoformat(),
    )
    assert [w["username"] for w in found["workers"]] == ["idle-worker", "sup-one", "synthetic-user"]
    busy = _worker(found, "synthetic-user")
    assert busy["roles"] == ["eligibility_worker"]
    assert {
        k: busy[k]
        for k in busy
        if k
        not in ("staff_id", "username", "roles", "last_seen_at", "records_changed", "people_opened")
    } == {
        "applications_filed": 2,
        "decisions_made": 2,
        "notices_given": 1,
        "first_decisions": 1,
        "days_to_decide_average": float((today - FILED).days),
        "days_to_decide_longest": (today - FILED).days,
    }
    # Filing records the household's facts; deciding and the notice opened both of them, and
    # Ann of the second application.
    assert busy["records_changed"] > 0
    assert busy["people_opened"] == 3
    for name in ("idle-worker", "sup-one"):
        nothing = _worker(found, name)
        assert nothing["applications_filed"] == nothing["decisions_made"] == 0
        assert nothing["first_decisions"] == 0
        assert nothing["days_to_decide_average"] is nothing["days_to_decide_longest"] is None
    # The supervisor's own read is no one's work.
    assert _worker(found, "sup-one")["people_opened"] == 0

    # Statewide, what is waiting: the second application, and nothing assigned to anyone.
    waiting = {q["queue"]: q for q in found["waiting"]}
    assert list(waiting) == [
        "to_decide",
        "notices",
        "changes",
        "renewals",
        "restorations",
        "reminders",
        "unfinished",
    ]
    assert waiting["to_decide"] == {"queue": "to_decide", "count": 1, "oldest": FILED.isoformat()}
    assert waiting["unfinished"] == {"queue": "unfinished", "count": 0, "oldest": None}

    # A period before any of it counts nothing.
    before = _read(api, supervisor, since="2026-01-01", until="2026-01-31")
    assert (before["since"], before["until"]) == ("2026-01-01", "2026-01-31")
    assert _worker(before, "synthetic-user")["decisions_made"] == 0
    assert _worker(before, "synthetic-user")["people_opened"] == 0


def test_a_first_decision_counts_once(
    api: TestClient,
    db_session: Session,
    worker: Headers,  # noqa: F811
    idle: Headers,
    supervisor: Headers,
    reviewed: None,  # noqa: F811
) -> None:
    """Deciding again is a decision, never a second first one; nor is someone else's."""
    _signed_in(api, worker, idle, supervisor)
    application = file(api, worker, body())["application_id"]
    verify_all(db_session)
    decide(api, worker, application)
    decide(api, idle, application)
    found = _read(api, supervisor)
    assert _worker(found, "synthetic-user")["first_decisions"] == 1
    again = _worker(found, "idle-worker")
    assert (again["decisions_made"], again["first_decisions"]) == (1, 0)


def test_the_period_asked_for(api: TestClient, supervisor: Headers) -> None:
    def answer(**query: str) -> Any:
        return api.get(URL, params=query, headers=supervisor)

    one = answer(since="2026-03-01").json()
    assert (one["since"], one["until"]) == ("2026-03-01", "2026-03-30")
    other = answer(until="2026-03-30").json()
    assert (other["since"], other["until"]) == ("2026-03-01", "2026-03-30")
    longest = date(2026, 3, 1) + timedelta(days=LONGEST_DAYS - 1)
    assert answer(since="2026-03-01", until=longest.isoformat()).status_code == 200
    too_long = answer(since="2026-03-01", until=(longest + timedelta(days=1)).isoformat())
    assert (too_long.status_code, too_long.json()["detail"]) == (422, "period_too_long")
    backwards = answer(since="2026-03-02", until="2026-03-01")
    assert (backwards.status_code, backwards.json()["detail"]) == (422, "since_after_until")


def test_reading_it_is_audited_and_discloses_nobody(
    api: TestClient,
    db_session: Session,
    worker: Headers,  # noqa: F811
    supervisor: Headers,
    registered: None,  # noqa: F811
) -> None:
    _signed_in(api, worker, supervisor)
    file(api, worker, body())
    _read(api, supervisor)
    with acting_as(AuditContext("auditor-x", ActorType.USER, Purpose.AUDIT_REVIEW)):
        # The latest: the audit log is append-only, and other tests' reads stay in it.
        event = db_session.scalars(
            select(AuditEvent)
            .where(AuditEvent.resource_type == "worker_activity")
            .order_by(AuditEvent.seq.desc())
            .limit(1)
        ).one()
        staff = set(db_session.scalars(select(StaffMember.id)))
    assert (event.actor_id, event.action) == ("supervisor-0001", AuditAction.READ)
    assert set(event.resource_ids) == staff and len(staff) == 2
    assert event.subject_person_ids == [] and event.data_classes == []
