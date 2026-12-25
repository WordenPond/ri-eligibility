"""The supervisor's dashboard (ADR 0011, #337): docs/architecture/worker-activity.md.

Through the API: staff are named by their latest sign-in, a supervisor alone reads every
worker's counts and every queue's depth, and reading them discloses nobody.
"""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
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
        "hearings",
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


# -- one worker's actions (#338) -----------------------------------------------------------


def _events(api: TestClient, who: Headers, staff_id: str, **query: Any) -> Any:
    return api.get(f"{URL}/{staff_id}/events", params=query, headers=who)


def _staff_id(api: TestClient, supervisor: Headers, username: str) -> str:
    return _worker(_read(api, supervisor), username)["staff_id"]  # type: ignore[no-any-return]


def test_what_one_worker_did_is_disclosed_about_the_people_in_it(
    api: TestClient,
    worker: Headers,  # noqa: F811
    supervisor: Headers,
    registered: None,  # noqa: F811
) -> None:
    _signed_in(api, worker, supervisor)
    created = file(api, worker, couple())
    people = {p["person_id"] for p in created["people"]}
    assert api.get(URL, headers=worker).status_code == 403  # a denial is theirs too
    worker_id = _staff_id(api, supervisor, "synthetic-user")

    response = _events(api, supervisor, worker_id)
    assert response.status_code == 200, response.text
    found = response.json()
    assert (found["staff_id"], found["username"], found["next_before"]) == (
        worker_id,
        "synthetic-user",
        None,
    )
    events = found["events"]
    assert [e["seq"] for e in events] == sorted((e["seq"] for e in events), reverse=True)
    assert events[0]["outcome"] == "denied"  # the newest: what they were refused
    filed = next(
        e for e in events if (e["action"], e["resource_type"]) == ("create", "application")
    )
    assert filed["resource_ids"] == [created["application_id"]]
    assert set(filed["subject_person_ids"]) <= people
    assert set().union(*(e["subject_person_ids"] for e in events)) == people
    # Ids only: no name, and no value, since the log holds none.
    assert set(filed) == {
        "event_id",
        "seq",
        "occurred_at",
        "action",
        "purpose",
        "reason",
        "outcome",
        "resource_type",
        "resource_ids",
        "subject_person_ids",
        "data_classes",
    }

    # Each person's access history shows that a supervisor looked at this worker's work.
    for person in people:
        history = api.get(f"/v1/audit/people/{person}/access-history", headers=supervisor)
        assert history.status_code == 200, history.text
        seen = [
            e
            for e in history.json()["events"]
            if (e["actor_id"], e["resource_type"]) == ("supervisor-0001", "audit_event")
        ]
        assert len(seen) == 1 and seen[0]["action"] == "read"
        assert set(seen[0]["resource_ids"]) == {e["event_id"] for e in events}


def test_a_page_at_a_time(
    api: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    worker: Headers,  # noqa: F811
    supervisor: Headers,
    registered: None,  # noqa: F811
) -> None:
    monkeypatch.setattr("app.services.worker_activity.PAGE", 2)
    _signed_in(api, worker, supervisor)
    file(api, worker, body())
    worker_id = _staff_id(api, supervisor, "synthetic-user")
    pages, before = [], None
    while True:
        query = {"before": before} if before else {}
        page = _events(api, supervisor, worker_id, **query).json()
        pages.append([e["seq"] for e in page["events"]])
        before = page["next_before"]
        if before is None:
            break
        assert before == pages[-1][-1]
    seqs = [s for p in pages for s in p]
    assert len(pages) > 1 and all(len(p) == 2 for p in pages[:-1])
    assert seqs == sorted(set(seqs), reverse=True)  # newest first, none twice


def test_one_worker_s_actions_are_for_supervisors_in_a_period(
    api: TestClient,
    db_session: Session,
    worker: Headers,  # noqa: F811
    supervisor: Headers,
    registered: None,  # noqa: F811
) -> None:
    _signed_in(api, worker, supervisor)
    file(api, worker, body())
    worker_id = _staff_id(api, supervisor, "synthetic-user")
    assert _events(api, worker, worker_id).status_code == 403
    unknown = _events(api, supervisor, "00000000-0000-4000-8000-000000000000")
    assert (unknown.status_code, unknown.json()["detail"]) == (404, "staff member not found")
    too_long = _events(api, supervisor, worker_id, since="2026-01-01", until="2026-12-31")
    assert (too_long.status_code, too_long.json()["detail"]) == (422, "period_too_long")

    # Before they did anything: nothing shown, so nobody is disclosed.
    with acting_as(AuditContext("auditor-x", ActorType.USER, Purpose.AUDIT_REVIEW)):
        last = db_session.scalar(select(func.max(AuditEvent.seq)))
    empty = _events(api, supervisor, worker_id, since="2026-01-01", until="2026-01-31").json()
    assert (empty["events"], empty["next_before"]) == ([], None)
    with acting_as(AuditContext("auditor-x", ActorType.USER, Purpose.AUDIT_REVIEW)):
        recorded = db_session.scalars(
            select(AuditEvent).where(AuditEvent.seq > last).order_by(AuditEvent.seq)
        ).all()
    assert [(e.resource_type, e.resource_ids, e.subject_person_ids) for e in recorded] == [
        ("worker_activity", [uuid.UUID(worker_id)], [])
    ]
