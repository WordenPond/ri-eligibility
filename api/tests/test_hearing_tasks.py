"""Hearings on the task list, and the day to decide one by (#47, #48):
docs/architecture/task-queues.md, docs/architecture/appeals.md#deadlines."""

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import Purpose
from app.models.audit import AuditEvent
from app.notices.snap import RHODE_ISLAND
from app.services.hearings import business_days_after
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_hearings_api import WRITTEN
from tests.test_msp_applications import (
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

__all__ = ["registered", "reviewed", "worker"]  # the fixtures

DAY = timedelta(days=1)
Who = dict[str, str]


def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


@pytest.fixture
def officer(mint: Mint) -> Who:
    return bearer(
        mint(sub="officer-0001", roles=("hearing_officer",)),
        **{"X-Purpose-Of-Use": Purpose.APPEAL.value},
    )


def _post(api: TestClient, who: Who, path: str, **said: Any) -> dict[str, Any]:
    response = api.post(f"/v1/hearings{path}", json=said, headers=who)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _asked(api: TestClient, who: Who, decided: dict[str, Any], **said: Any) -> str:
    asked = {"requested_on": today().isoformat(), "channel": "phone"} | said
    return str(_post(api, who, "", determination_id=decided["determination_id"], **asked)["id"])


def _decided(api: TestClient, who: Who) -> dict[str, Any]:
    [decided] = decide(api, who, file(api, who, body())["application_id"])
    return decided


def _give(api: TestClient, who: Who, hearing: str, kind: str) -> None:
    _post(api, who, f"/{hearing}/notice/given", kind=kind, language="en", method="by_mail")


def _waiting(api: TestClient, who: Who) -> list[dict[str, Any]]:
    response = api.get("/v1/tasks", headers=who)
    assert response.status_code == 200, response.text
    return response.json()["hearings"]  # type: ignore[no-any-return]


def test_a_hearing_waits_for_its_day_then_for_its_decision(
    api: TestClient, worker: Who, officer: Who, reviewed: None
) -> None:
    decided = _decided(api, worker)
    assert _waiting(api, worker) == []
    hearing = _asked(api, worker, decided)
    [task] = _waiting(api, worker)
    assert (task["hearing_id"], task["kind"], task["step"]) == (hearing, "msp", "schedule")
    assert task["application_id"] == decided["application_id"]
    assert task["given_name"]
    # 42 CFR 431.244(f)(1)(ii): 90 days from the request.
    assert task["decide_by"] == (today() + 90 * DAY).isoformat()
    assert (task["scheduled_for"], task["on_hold"]) == (None, False)

    # An adjustment conference is not the hearing.
    when = f"{today() + 10 * DAY}T10:00"
    _post(api, worker, f"/{hearing}/schedule", scheduled_for=when, adjustment_conference=True)
    assert _waiting(api, worker)[0]["step"] == "schedule"
    _post(api, worker, f"/{hearing}/schedule", scheduled_for=when)
    [task] = _waiting(api, officer)  # who decides it sees it too
    assert task["step"] == "decide"
    set_for = datetime.fromisoformat(task["scheduled_for"])
    assert set_for.astimezone(RHODE_ISLAND).strftime("%Y-%m-%dT%H:%M") == when
    # 210-RICR-10-05-2 section 2.3.1(B): told 15 days ahead, which 10 days ahead can't be.
    assert (task["notice_due"], task["notice_by"]) == (True, (today() - 5 * DAY).isoformat())
    when = f"{today() + 20 * DAY}T10:00"
    _post(api, worker, f"/{hearing}/schedule", scheduled_for=when, location="Synthetic room")
    [task] = _waiting(api, worker)
    assert (task["notice_due"], task["notice_by"]) == (True, (today() + 5 * DAY).isoformat())
    _give(api, worker, hearing, "scheduled")
    [task] = _waiting(api, worker)
    assert (task["step"], task["notice_due"], task["notice_by"]) == ("decide", False, None)

    said = {"outcome": "upheld", "decided_on": today().isoformat(), "written": WRITTEN}
    _post(api, officer, f"/{hearing}/decide", **said)
    [task] = _waiting(api, worker)
    assert (task["step"], task["notice_due"], task["decide_by"]) == ("notice", True, None)
    _give(api, worker, hearing, "decision")
    assert _waiting(api, worker) == []


def test_a_reversal_waits_until_the_month_is_decided_again(
    api: TestClient, worker: Who, officer: Who, reviewed: None, db_session: Session
) -> None:
    """Another month settles nothing, nor does a decision still waiting for proof."""
    application = file(api, worker, couple())["application_id"]
    first, _ = decide(api, worker, application)
    hearing = _asked(api, worker, first)
    month = first["dates"]["benefit_month"]
    said = {"outcome": "reversed", "decided_on": today().isoformat(), "redecide_month": month}
    _post(api, officer, f"/{hearing}/decide", written=WRITTEN, **said)
    assert _waiting(api, worker)[0]["notice_due"] is True
    _give(api, worker, hearing, "decision")
    [task] = _waiting(api, worker)
    assert (task["step"], task["redecide_month"], task["decide_by"]) == ("redecide", month, None)
    later = (date.fromisoformat(month) + 31 * DAY).replace(day=1)
    decide(api, worker, application, month=later.isoformat())
    assert [t["step"] for t in _waiting(api, worker)] == ["redecide"]
    decide(api, worker, application, month=month)  # their income still waits for proof
    assert [t["step"] for t in _waiting(api, worker)] == ["redecide"]
    verify_all(db_session)
    decide(api, worker, application, month=month)
    assert _waiting(api, worker) == []


def test_the_soonest_to_decide_by_comes_first(api: TestClient, worker: Who, reviewed: None) -> None:
    """An expedited hearing has 7 working days (42 CFR 431.244(f)(3)(i))."""
    decided = _decided(api, worker)
    ordinary = _asked(api, worker, decided)
    early = _asked(api, worker, decided, requested_on=(today() - 5 * DAY).isoformat())
    expedited = _asked(api, worker, decided, expedited=True)
    found = _waiting(api, worker)
    assert [t["hearing_id"] for t in found] == [expedited, early, ordinary]
    assert found[0]["decide_by"] == business_days_after(today(), 7).isoformat()


def test_a_delay_the_law_excuses_moves_the_day_to_decide_by(
    api: TestClient, worker: Who, officer: Who, reviewed: None
) -> None:
    hearing = _asked(api, worker, _decided(api, worker))
    delay = {"reason": "delay_requested", "began_on": (today() + 7 * DAY).isoformat()}
    [recorded] = _post(api, worker, f"/{hearing}/delays", **delay)["delays"]
    for shown in (
        api.get(f"/v1/hearings/{hearing}", headers=worker).json(),
        api.get(f"/v1/hearings/{hearing}/officer-view", headers=officer).json()["view"],
        _waiting(api, worker)[0],
    ):
        assert (shown["decide_by"], shown["on_hold"]) == (None, True)  # it goes on
    ended = {"ended_on": (today() + 21 * DAY).isoformat()}
    path = f"/v1/hearings/{hearing}/delays/{recorded['id']}/end"
    assert api.post(path, json=ended, headers=worker).status_code == 200
    shown = api.get(f"/v1/hearings/{hearing}", headers=worker).json()
    assert shown["decide_by"] == (today() + (90 + 14) * DAY).isoformat()
    assert shown["on_hold"] is False


def test_without_its_figure_there_is_no_day_to_decide_by(
    api: TestClient, worker: Who, reviewed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.params import ParameterError
    from app.reports import limits

    hearing = _asked(api, worker, _decided(api, worker))

    def none(*_: object) -> date:
        raise ParameterError("not on record")

    monkeypatch.setattr(limits, "medicaid_hearing", none)
    assert _waiting(api, worker)[0]["decide_by"] is None
    assert api.get(f"/v1/hearings/{hearing}", headers=worker).json()["decide_by"] is None


def test_showing_a_hearing_on_the_list_is_audited(
    api: TestClient, worker: Who, reviewed: None, db_session: Session
) -> None:
    hearing = _asked(api, worker, _decided(api, worker), reason="synthetic reason")
    since = db_session.scalar(select(AuditEvent.seq).order_by(AuditEvent.seq.desc()).limit(1))
    _waiting(api, worker)
    [event] = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.seq > since, AuditEvent.resource_type == "hearing_request"
        )
    )
    assert [str(i) for i in event.resource_ids] == [hearing]
    assert "reason" not in event.fields  # it isn't shown there
