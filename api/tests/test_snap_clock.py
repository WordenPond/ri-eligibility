"""How long a SNAP application has waited, and for whom (#159): docs/architecture/snap-clock.md."""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.models.audit import AuditEvent
from app.services.parameters import load_parameters
from app.services.snap_clock import SnapClock
from tests.auth_helpers import bearer
from tests.figures import draft_figures
from tests.test_snap_determinations import FILED, URL, Body, Family, Mint, family, registered
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "registered", "reviewed"]  # the fixtures

RHODE_ISLAND = ZoneInfo("America/New_York")


def _clock(family: Family) -> Body:
    response = family.api.get(f"{URL}/{family.application}/clock", headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _give(family: Family, shown: Body) -> Body:
    """Record that the household was given the notice of what is missing, today."""
    url = f"/v1/determinations/{shown['determination_id']}/notice/given"
    body = {"language": "en", "method": "in_person"}
    response = family.api.post(url, json=body, headers=family.worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _keyed(facts: list[Body]) -> list[Body]:
    """As the clock gives an open fact."""
    return [{k: f[k] for k in ("fact", "person", "fact_id")} for f in facts]


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def _days_later(monkeypatch: pytest.MonkeyPatch, days: int) -> date:
    later = _today() + timedelta(days=days)
    monkeypatch.setattr(SnapClock, "today", lambda self: later)
    return later


def test_an_application_nobody_has_asked_anything_waits_on_the_agency(family: Family) -> None:
    shown = family.file().determine()
    clock = _clock(family)
    assert clock["filed_on"] == FILED.isoformat()
    assert clock["days_since_filing"] == (_today() - FILED).days
    assert clock["decide_by"] == (FILED + timedelta(days=30)).isoformat()
    assert clock["deny_after"] == (FILED + timedelta(days=60)).isoformat()
    assert (clock["decided"], clock["latest_outcome"]) == (False, "unknown")
    assert clock["latest_determination_id"] == shown["determination_id"]
    assert (clock["asked"], clock["waiting_on"], clock["may_deny_from"]) == ([], "agency", None)


def test_once_asked_it_still_waits_on_the_agency_while_the_days_to_answer_run(
    family: Family,
) -> None:
    shown = family.file().determine()
    given = _give(family, shown)
    (asked,) = _clock(family)["asked"]
    assert asked["determination_id"] == shown["determination_id"]
    assert asked["given_on"] == given["given_on"]
    due = date.fromisoformat(given["given_on"]) + timedelta(days=15)
    assert asked["due_on"] == due.isoformat()
    open_facts = [*shown["facts_needed"], *shown["facts_to_verify"]]
    assert asked["facts"] == _keyed([f for f in open_facts if f["fact"] != "disqualifications"])
    assert _clock(family)["waiting_on"] == "agency"


def test_after_the_days_to_answer_it_waits_on_the_household_for_what_it_was_asked(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked in writing, offered help, and given 15 days: only then is the delay the household's.
    It can be denied from the day after day 60, or after the day it was due if that is later."""
    shown = family.file().determine()
    _give(family, shown)
    _days_later(monkeypatch, 15)  # the last day to answer
    assert _clock(family)["waiting_on"] == "agency"
    _days_later(monkeypatch, 16)
    clock = _clock(family)
    assert clock["waiting_on"] == "household"
    (asked,) = clock["asked"]
    assert clock["still_missing"] == asked["facts"]
    due = date.fromisoformat(asked["due_on"])
    after = max(FILED + timedelta(days=60), due) + timedelta(days=1)
    assert clock["may_deny_from"] == after.isoformat()


def test_what_was_asked_for_and_is_settled_since_is_not_the_households_delay(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once everything asked for is on record, what is still open was never asked in writing."""
    shown = family.file().determine()
    _give(family, shown)
    family.complete("wages", "savings")
    again = family.determine()
    assert again["outcome"] == "pending_verification"
    asked = {(f["fact"], f["person"]) for f in _clock(family)["asked"][0]["facts"]}
    still = {(f["fact"], f["person"]) for f in again["facts_to_verify"]}
    _days_later(monkeypatch, 16)
    clock = _clock(family)
    expected = _keyed([f for f in again["facts_to_verify"] if (f["fact"], f["person"]) in asked])
    assert clock["still_missing"] == expected
    assert clock["waiting_on"] == ("household" if asked & still else "agency")


def test_a_decided_application_waits_on_nobody(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    _give(family, family.file().determine())
    assert family.complete().determine()["outcome"] == "pass"
    _days_later(monkeypatch, 90)
    clock = _clock(family)
    assert (clock["decided"], clock["waiting_on"], clock["may_deny_from"]) == (True, None, None)
    assert clock["still_missing"] == []


def test_an_unknown_application_is_a_404(family: Family) -> None:
    family.file()
    url = f"{URL}/00000000-0000-4000-8000-000000000000/clock"
    assert family.api.get(url, headers=family.worker).status_code == 404


@pytest.mark.parametrize(
    "role", ["applicant", "authorized_representative", "assister", "policy_admin", "auditor"]
)
def test_only_those_who_may_read_decisions_see_it(family: Family, mint: Mint, role: str) -> None:
    family.file()
    other = bearer(mint(sub="other-0001", roles=(role,)))
    response = family.api.get(f"{URL}/{family.application}/clock", headers=other)
    assert response.status_code == 403


def test_reading_it_is_audited(family: Family) -> None:
    _give(family, family.file().determine())
    _clock(family)
    read = family.session.scalars(
        select(AuditEvent.resource_type).where(
            AuditEvent.actor_id == "worker-0001", AuditEvent.action == AuditAction.READ
        )
    )
    assert {"application", "determination", "notice_delivery"} <= set(read)


def test_without_reviewed_days_outside_demo_mode_there_is_no_clock(
    family: Family, owner_session: Session
) -> None:
    family.file()
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    response = family.api.get(f"{URL}/{family.application}/clock", headers=family.worker)
    assert response.status_code == 409, response.text
    assert response.json()["detail"][0]["type"] == "parameters_not_reviewed"


def test_the_list_shows_day_30_and_day_60(family: Family) -> None:
    family.file()
    response = family.api.get(URL, headers=family.worker)
    assert response.status_code == 200, response.text
    (row,) = response.json()["applications"]
    assert row["decide_by"] == (FILED + timedelta(days=30)).isoformat()
    assert row["deny_after"] == (FILED + timedelta(days=60)).isoformat()


# -- a denial for what the household did not give ------------------------------------------------


def _deny(family: Family, headers: dict[str, str] | None = None) -> Any:
    url = f"{URL}/{family.application}/deny-for-missing-proof"
    return family.api.post(url, headers=headers or family.worker)


def _refused(family: Family) -> str:
    response = _deny(family)
    assert response.status_code == 409, response.text
    return response.json()["detail"][0]["type"]  # type: ignore[no-any-return]


def test_nobody_is_denied_for_a_delay_that_is_the_agencys(family: Family) -> None:
    family.file().determine()
    assert _refused(family) == "waits_on_agency"


def test_nor_before_day_60_and_the_day_it_was_due_are_over(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The day before it may be denied is still too early. Filed and given today, not on the
    fixed ``FILED`` other tests use: that keeps the 60-day floor from filing comfortably after
    the 15-day floor from being given, so the regime this test means to check (day 60 is later)
    holds regardless of the real day the suite runs, instead of drifting as real "today" moves
    further past ``FILED``."""
    today = datetime.now(RHODE_ISLAND).date()
    given = _give(family, family.file(application_date=today.isoformat()).determine())
    due = date.fromisoformat(given["given_on"]) + timedelta(days=15)
    after = max(today + timedelta(days=60), due) + timedelta(days=1)
    monkeypatch.setattr(SnapClock, "today", lambda self: after - timedelta(days=1))
    clock = _clock(family)
    assert clock["waiting_on"] == "household"
    assert clock["may_deny_from"] == after.isoformat()
    assert _refused(family) == "too_early"


def test_once_a_worker_confirms_it_the_household_is_denied_for_what_it_did_not_give(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _give(family, family.file().determine())
    later = _days_later(monkeypatch, 90)
    assert later >= date.fromisoformat(_clock(family)["may_deny_from"])
    response = _deny(family)
    assert response.status_code == 201, response.text
    denied = response.json()
    assert (denied["outcome"], denied["reason_codes"]) == ("fail", ["SNAP-PROOF-NOT-GIVEN"])
    assert _clock(family)["decided"] is True
    assert _refused(family) == "already_decided"

    url = f"/v1/determinations/{denied['determination_id']}/notice"
    notice = family.api.get(url, params={"language": "en"}, headers=family.worker).json()
    assert notice["kind"] == "denial"
    (why,) = next(s["passages"] for s in notice["sections"] if s["id"] == "reasons")
    assert why["reason_code"] == "SNAP-PROOF-NOT-GIVEN" and why["items"]
    given = date.fromisoformat(asked["given_on"])
    assert f"{given:%B} {given.day}, {given.year}" in why["text"]
    assert "proof" not in [s["id"] for s in notice["sections"]]
    next_steps = " ".join(
        p["text"] for s in notice["sections"] if s["id"] == "next" for p in s["passages"]
    )
    assert "bring what we asked for" in next_steps


def test_only_those_who_decide_may_deny(family: Family, mint: Mint) -> None:
    family.file().determine()
    roles = ("applicant", "authorized_representative", "assister", "policy_admin", "auditor")
    for role in roles:
        assert _deny(family, bearer(mint(sub="other-0001", roles=(role,)))).status_code == 403
