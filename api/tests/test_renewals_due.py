"""Which cases still have something to renew (#45, #48): a case keeps the date its coverage was to
end, so the case view and the task list ask what is on record now (docs/architecture/case.md)."""

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.case import Case
from app.services.renewals_due import RenewalsDue
from app.services.snap_clock import SnapClock
from tests.test_death_endings import _ann, _die
from tests.test_medicaid_renewals import (
    FAILS,
    NEXT,
    RENEWAL,
    _give,
    _granted,
    _raise_income,
    decide,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db
__all__ = ["registered", "reviewed", "worker"]  # fixtures, used by name

LAST = RENEWAL - timedelta(days=1)


def _due(session: Session, today: date) -> date | None:
    session.expire_all()
    [case] = session.scalars(select(Case)).all()
    return RenewalsDue(session).last_day(case, today)


def _shown(api: TestClient, who: dict[str, str], person: str) -> Any:
    return api.get(f"/v1/people/{person}", headers=who).json()["renewals"]


def _queued(api: TestClient, who: dict[str, str]) -> list[Any]:
    return api.get("/v1/tasks", headers=who).json()["renewals"]  # type: ignore[no-any-return]


def test_medicaid_is_to_be_renewed_until_that_is_decided_and_told(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = _granted(api, worker, db_session)
    ann = str(_ann(db_session, application))
    assert _shown(api, worker, ann) == [
        {"program": "msp", "last_day": LAST.isoformat(), "application_id": application}
    ]
    assert _due(db_session, RENEWAL + timedelta(days=40)) == LAST  # late, and still to decide

    monkeypatch.setattr(SnapClock, "today", lambda self: LAST)
    assert len(_queued(api, worker)) == 1
    _raise_income(db_session, FAILS)
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert len(_queued(api, worker)) == 1  # nobody was told yet
    _give(api, worker, failed)
    assert _queued(api, worker) == []
    assert _shown(api, worker, ann) == []


def test_a_renewal_that_passes_moves_the_date(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    application = _granted(api, worker, db_session)
    decide(api, worker, application, month=RENEWAL.isoformat())
    assert _due(db_session, date(2026, 12, 1)) == NEXT - timedelta(days=1)


def test_nothing_is_renewed_after_a_death_ended_the_coverage(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = _granted(api, worker, db_session)
    ann = _ann(db_session, application)
    [ended] = _die(api, worker, ann, "document")["decided"]
    _give(api, worker, {"determination_id": ended["determination_ids"][0]})
    assert _shown(api, worker, str(ann)) == []
    monkeypatch.setattr(SnapClock, "today", lambda self: LAST)
    assert _queued(api, worker) == []
