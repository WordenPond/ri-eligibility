"""Reports counted by the ``reports`` worker, outside the processes that serve pages, and kept
(#399): docs/architecture/reports.md."""

import signal
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import acting_as
from app.models.audit import AuditEvent
from app.models.report_run import ReportCount, ReportRequest
from app.reports import worker
from app.services import report_requests
from app.services.report_requests import REPORTS, WORKER, ReportRequests, prepare_next
from tests.test_reports import counted, supervisor, worked

pytestmark = pytest.mark.db

__all__ = ["supervisor"]  # fixture

URL = "/v1/reports/performance-indicators?year=2026&month=1"


def _requests(session: Session) -> list[ReportRequest]:
    with acting_as(WORKER):
        return list(session.scalars(select(ReportRequest).order_by(ReportRequest.created_at)))


def test_a_report_is_counted_by_the_worker_and_kept(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    assert api.get(URL, headers=supervisor).json()["detail"] == "not_counted"
    asked = api.post(URL, headers=supervisor).json()
    assert (asked["state"], asked["report"], asked["since"]) == (
        "preparing",
        "performance_indicators",
        "2026-01-01",
    )
    waiting = api.get(URL, headers=supervisor)
    assert (waiting.status_code, waiting.json()["id"]) == (202, asked["id"])
    # Asked again while it waits: the same request, nothing counted twice.
    assert api.post(URL, headers=supervisor).json()["id"] == asked["id"]
    assert worked() == 1
    shown = api.get(URL, headers=supervisor).json()
    assert (shown["preparing"], shown["report"]) == (False, "performance_indicators")
    assert shown["counted_at"] is not None
    done = api.get(f"/v1/reports/requests/{asked['id']}", headers=supervisor).json()
    assert (done["state"], done["refused"], done["run"]) == ("counted", None, None)
    nobody = api.get(f"/v1/reports/requests/{uuid.uuid4()}", headers=supervisor)
    assert (nobody.status_code, nobody.json()["detail"]) == (404, "request_not_found")

    # Counted again: the one before is shown until the new one is ready.
    again = api.post(URL, headers=supervisor).json()
    assert again["id"] != asked["id"]
    assert api.get(URL, headers=supervisor).json()["preparing"] is True
    assert worked() == 1
    newer = api.get(URL, headers=supervisor).json()
    assert (newer["preparing"], newer["as_of"] > shown["as_of"]) == (False, True)
    assert [r.created_by for r in _requests(db_session)] == ["supervisor-0001"] * 2


def test_what_was_asked_for_another_moment_is_another_count(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    at = f"{URL}&as_of=2026-03-01T12:00:00Z"
    assert counted(api, supervisor, at).json()["as_of"].startswith("2026-03-01")
    assert api.get(f"{URL}&as_of=2026-03-02T12:00:00Z", headers=supervisor).status_code == 404
    # The latest of the period, whenever it was counted as of.
    assert api.get(URL, headers=supervisor).json()["as_of"].startswith("2026-03-01")
    # One asked for as of an earlier moment is no newer count of the latest.
    assert api.post(f"{URL}&as_of=2026-02-01T12:00:00Z", headers=supervisor).status_code == 202
    assert api.get(URL, headers=supervisor).json()["preparing"] is False


def test_a_report_that_fails_is_kept_as_refused_and_logged_without_a_word_of_it(
    api: TestClient,
    supervisor: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(*_: Any) -> Any:
        raise RuntimeError("something about someone")

    report = REPORTS["performance_indicators"]
    monkeypatch.setitem(REPORTS, "performance_indicators", report.__class__(broken, report.out))
    asked = api.post(URL, headers=supervisor).json()
    assert worked() == 1
    done = api.get(f"/v1/reports/requests/{asked['id']}", headers=supervisor).json()
    assert (done["state"], done["refused"]) == ("refused", "count_failed")
    assert api.get(URL, headers=supervisor).json()["detail"] == "not_counted"
    assert "something about someone" not in caplog.text


def test_a_request_another_worker_holds_is_left_to_it(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    asked = uuid.UUID(api.post(URL, headers=supervisor).json()["id"])
    with Session(db_session.get_bind()) as other, acting_as(WORKER):
        key = report_requests._key(asked)
        assert other.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": key})
        assert worked() == 0  # held by the other
        other.rollback()  # it stopped: the lock goes with its transaction
    assert worked() == 1


def test_a_refusal_never_takes_the_place_of_a_count(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    """A worker whose count failed takes the request again to say so. Another may have counted
    it meanwhile: that count stands."""
    assert counted(api, supervisor, URL).status_code == 200
    asked = _requests(db_session)[0].id
    with Session(db_session.get_bind()) as session, acting_as(WORKER):
        started = datetime.now(UTC)
        report_requests._refused(session, asked, started, "count_failed")
    with acting_as(WORKER):
        kept = db_session.get(ReportCount, asked)
    assert kept is not None and (kept.refused, kept.content is not None) == (None, True)


def test_a_request_counted_while_the_worker_looked_is_left(
    api: TestClient,
    supervisor: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Between looking for requests waiting and taking one, another worker may have counted it.
    It is counted once."""
    counted(api, supervisor, URL)
    monkeypatch.setattr(report_requests, "_waiting", lambda: ())  # as it looked a moment ago
    assert worked() == 0
    with acting_as(WORKER):
        assert len(db_session.scalars(select(ReportCount)).all()) == 1


def test_nothing_waiting_is_nothing_to_do(db_session: Session) -> None:
    assert prepare_next(db_session) is False
    assert ReportRequests(db_session).get(uuid.uuid4()) is None


def test_the_worker_runs_until_stopped(
    api: TestClient,
    supervisor: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert worker.main(["--every-minute"]) == 2
    api.post(URL, headers=supervisor)
    assert worker.main(["--once"]) == 0
    assert api.get(URL, headers=supervisor).status_code == 200

    stop = worker.Stop()
    naps: list[float] = []

    def nap(seconds: float) -> None:
        naps.append(seconds)
        stop(signal.SIGTERM, None)  # stopped while it waited

    monkeypatch.setattr(worker.time, "sleep", nap)
    assert worker.work(stop) == 0
    assert naps == [worker.IDLE]


def test_requests_and_counts_are_never_changed(
    api: TestClient, supervisor: dict[str, str], owner_session: Session, db_session: Session
) -> None:
    counted(api, supervisor, URL)
    for change in (
        "UPDATE report_request SET keep = true",
        "DELETE FROM report_request",
        "UPDATE report_count SET refused = 'x'",
        "DELETE FROM report_count",
    ):
        with pytest.raises(DBAPIError, match=r"immutable|insert-only|append-only"):
            owner_session.execute(text(change))
        owner_session.rollback()


def test_every_step_is_recorded_with_nobody_in_it(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    asked = supervisor | {"X-Purpose-Of-Use": "eligibility_determination"}
    counted(api, asked, URL)
    events = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.resource_type.in_(("report_request", "report_count", "report")))
        .order_by(AuditEvent.seq)
    ).all()
    assert [(e.resource_type, e.actor_id, e.on_behalf_of) for e in events] == [
        ("report_request", "supervisor-0001", None),
        ("report_count", "report-worker", "supervisor-0001"),
        ("report", "supervisor-0001", None),
    ]
    for event in events:
        assert (event.purpose.value, event.subject_person_ids) == ("reporting", [])
