"""A missed SNAP interview (#45): the notice of missed interview, the household's delay, the denial
on day 30 and the month of application (7 CFR 273.2(e)(3), (g)(3), (h)(1)(i)(D), (h)(2)(ii),
273.14(b)(3)(iii); 218-RICR-20-00-1 sections 1.3.4(A)(1), 1.3.7(B), 1.3.8(B)(1)(d), (C)(1)).
docs/architecture/snap-clock.md
"""

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import Response

from app.db.temporal import EvidenceSource, VerificationStatus
from app.services.evidence import Provenance
from tests.test_snap_clock import _clock, _days_later, _give, _today
from tests.test_snap_delay import _input
from tests.test_snap_determinations import FILED, URL, Body, Family, family, registered
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


def _say(family: Family, outcome: str, on: date, method: str | None = "telephone") -> Response:
    """A worker records an interview, or the household getting in touch."""
    answers: Body = {"outcome": outcome, "on": on.isoformat()}
    if method is not None:
        answers["method"] = method
    body = {"answers": answers, "reported_on": on.isoformat()}
    url = f"{URL}/{family.application}/interview"
    return family.api.post(url, json=body, headers=family.worker)


def _notice(family: Family) -> Response:
    url = f"{URL}/{family.application}/missed-interview-notice"
    return family.api.get(url, params={"language": "en"}, headers=family.worker)


def _told(family: Family, given_on: date | None = None) -> Response:
    """The household is given the notice of missed interview."""
    body: Body = {"language": "en", "method": "by_mail"}
    if given_on is not None:
        body["given_on"] = given_on.isoformat()
    url = f"{URL}/{family.application}/missed-interview-notice/given"
    return family.api.post(url, json=body, headers=family.worker)


def _deny(family: Family) -> Response:
    url = f"{URL}/{family.application}/deny-for-missed-interview"
    return family.api.post(url, headers=family.worker)


def _problem(response: Response) -> tuple[int, str]:
    (problem,) = response.json()["detail"]
    return response.status_code, problem["type"]


def _text(notice: Body, section: str) -> str:
    return " ".join(
        p["text"] for s in notice["sections"] if s["id"] == section for p in s["passages"]
    )


def _recent(family: Family, days_ago: int = 5) -> date:
    """Filed this many days ago, still waiting for an interview, which it missed the next day."""
    filed = _today() - timedelta(days=days_ago)
    family.file(application_date=filed.isoformat()).determine()
    assert _say(family, "missed", filed + timedelta(days=1)).status_code == 200
    shown = family.determine()
    assert ("interview", "ana") in family.needed(shown)
    return filed


def test_an_interview_is_never_asked_for_in_writing(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The notice of what is missing lists it, but it is not proof the household can bring: the
    household is never denied for it as for what it did not give (#45)."""
    shown = family.file().complete(interviewed=False).determine()
    assert family.needed(shown) == {("interview", "ana")}
    _give(family, shown)
    _days_later(monkeypatch, 90)
    clock = _clock(family)
    assert [f["fact"] for a in clock["asked"] for f in a["facts"]] == []
    assert (clock["waiting_on"], clock["still_missing"], clock["may_deny_from"]) == (
        "agency",
        [],
        None,
    )
    refused = family.api.post(
        f"{URL}/{family.application}/deny-for-missing-proof", headers=family.worker
    )
    assert _problem(refused) == (409, "waits_on_agency")
    assert clock["missed_interview"] is None  # none was missed


def test_a_missed_interview_is_the_agencys_delay_until_the_household_is_told(
    family: Family,
) -> None:
    filed = _recent(family)
    clock = _clock(family)
    assert clock["missed_interview"] == {
        "missed_on": (filed + timedelta(days=1)).isoformat(),
        "notice_given_on": None,
        "contacted_on": None,
        "due_on": None,
        "may_deny_from": None,
    }
    assert clock["waiting_on"] == "agency"
    assert _problem(_deny(family)) == (409, "waits_on_agency")


def test_the_notice_of_missed_interview_says_what_to_do_and_from_when_it_can_be_denied(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """15 days to get in touch, as for a request in writing (RICR 1.3.8(B)(1)(c)(2)); denied only
    once day 60 is over too (1.3.8(C)(1)(c)), which favors the household."""
    filed = _recent(family)
    response = _notice(family)
    assert response.status_code == 200, response.text
    notice = response.json()
    assert notice["kind"] == "missed_interview"
    said = _text(notice, "missed_interview")
    missed, day_30 = filed + timedelta(days=1), filed + timedelta(days=30)
    due, deny = _today() + timedelta(days=15), filed + timedelta(days=61)
    for day in (missed, day_30, due, deny):
        assert f"{day:%B} {day.day}, {day.year}" in said
    assert "It is up to you to call us" in said
    assert f"there is no payment for {filed:%B %Y}" in said

    given = _told(family)
    assert given.status_code == 201, given.text
    assert given.json()["kind"] == "missed_interview"
    listed = family.api.get(
        f"{URL}/{family.application}/missed-interview-notice/given", headers=family.worker
    ).json()
    assert [g["given_on"] for g in listed] == [_today().isoformat()]
    clock = _clock(family)
    assert clock["missed_interview"]["notice_given_on"] == _today().isoformat()
    assert clock["missed_interview"]["due_on"] == due.isoformat()
    assert clock["missed_interview"]["may_deny_from"] == deny.isoformat()
    assert clock["waiting_on"] == "agency"  # while its days to get in touch run
    _days_later(monkeypatch, 16)
    assert _clock(family)["waiting_on"] == "household"
    # Not the decision's own notice: that is still to be given.
    own = f"/v1/determinations/{clock['latest_determination_id']}/notice/given"
    assert family.api.get(own, headers=family.worker).json() == []


def test_the_notice_is_given_on_or_after_the_interview_it_is_about(family: Family) -> None:
    filed = _recent(family)
    assert _problem(_told(family, filed)) == (422, "invalid_date")


def test_there_is_no_such_notice_without_a_missed_interview(family: Family) -> None:
    family.file().determine()
    assert _problem(_notice(family)) == (409, "no_missed_interview")
    family.interviewed(outcome="missed")
    family.interviewed(on=FILED + timedelta(days=2))  # held after it
    assert _problem(_notice(family)) == (409, "no_missed_interview")


def test_without_contact_it_is_denied_once_day_60_is_over_and_a_worker_confirms_it(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    filed = _recent(family)
    _told(family)
    assert _problem(_deny(family)) == (409, "too_early")
    _days_later(monkeypatch, 25)  # day 30: not yet
    assert _problem(_deny(family)) == (409, "too_early")
    _days_later(monkeypatch, 56)  # day 61
    response = _deny(family)
    assert response.status_code == 201, response.text
    denied = response.json()
    assert (denied["outcome"], denied["reason_codes"]) == ("fail", ["SNAP-INTERVIEW-MISSED"])
    assert _problem(_deny(family)) == (409, "already_decided")

    url = f"/v1/determinations/{denied['determination_id']}/notice"
    notice = family.api.get(url, params={"language": "en"}, headers=family.worker).json()
    assert notice["kind"] == "denial"
    (why,) = next(s["passages"] for s in notice["sections"] if s["id"] == "reasons")
    assert why["reason_code"] == "SNAP-INTERVIEW-MISSED"
    missed = filed + timedelta(days=1)
    assert f"{missed:%B} {missed.day}, {missed.year}" in why["text"]
    assert "proof" not in [s["id"] for s in notice["sections"]]


def test_getting_in_touch_after_missing_it_makes_the_next_interview_the_agencys(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """273.2(e)(3): the agency schedules a second interview; 273.2(g)(3): no denial on day 30."""
    filed = _recent(family)
    _told(family)
    contact = _say(family, "contacted", filed + timedelta(days=2), None)
    assert contact.status_code == 200, contact.text
    _days_later(monkeypatch, 40)
    clock = _clock(family)
    assert clock["missed_interview"]["contacted_on"] == (filed + timedelta(days=2)).isoformat()
    assert (clock["missed_interview"]["may_deny_from"], clock["waiting_on"]) == (None, "agency")
    assert _problem(_deny(family)) == (409, "waits_on_agency")
    # Missing the second one is the household's again (273.2(h)(1)(i)(D)).
    assert _say(family, "missed", filed + timedelta(days=3)).status_code == 200
    assert _clock(family)["missed_interview"]["contacted_on"] is None


@pytest.mark.parametrize(
    ("answers", "loc"),
    [
        ({"outcome": "contacted", "on": "2026-11-20", "method": "telephone"}, "answers"),
        ({"outcome": "missed", "on": "2026-11-20"}, "answers"),
    ],
    ids=["contact with a method", "interview without one"],
)
def test_only_an_interview_says_how_it_was_held(family: Family, answers: Body, loc: str) -> None:
    family.file().determine()
    body = {"answers": answers, "reported_on": "2026-11-20"}
    response = family.api.post(
        f"{URL}/{family.application}/interview", json=body, headers=family.worker
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["loc"][:2] == ["body", loc]


def test_told_late_it_still_has_its_days_and_day_60(family: Family) -> None:
    """Filed November 4, so day 30 is over: the household is told today, and has its 15 days."""
    family.file().determine()
    assert _say(family, "missed", FILED + timedelta(days=1)).status_code == 200
    _told(family)
    day_60 = FILED + timedelta(days=60)
    expected = max(day_60, _today() + timedelta(days=15)) + timedelta(days=1)
    assert _clock(family)["missed_interview"]["may_deny_from"] == expected.isoformat()
    notice = _notice(family).json()
    said = _text(notice, "missed_interview")
    assert f"{expected:%B} {expected.day}, {expected.year}" in said
    assert "there is no payment" not in said  # day 30 is over already


def _proved(family: Family, filed: date) -> None:
    proof = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=filed)
    for repository in (family.money.valuations, family.money.expenses, family.money.income):
        for row in repository.as_of(filed):  # type: ignore[attr-defined]
            repository.correct(row.fact_id, proof)  # type: ignore[attr-defined]
    family.session.commit()


def _first_month(family: Family, monkeypatch: pytest.MonkeyPatch, *, contacted: bool) -> Any:
    """Filed 5 days ago, missed its interview the next day and was told today; interviewed on
    day 35. What it gets for the month it applied in."""
    filed = _today() - timedelta(days=5)
    family.file(application_date=filed.isoformat()).complete(interviewed=False)
    _proved(family, filed)
    family.determine()
    assert _say(family, "missed", filed + timedelta(days=1)).status_code == 200
    family.determine()
    assert _told(family).status_code == 201
    if contacted:
        assert _say(family, "contacted", filed + timedelta(days=2), None).status_code == 200
    family.interviewed(on=filed + timedelta(days=35))
    _days_later(monkeypatch, 36)
    shown = family.determine()
    assert shown["outcome"] == "pass", shown["facts_needed"]
    return shown


def test_an_interview_made_up_after_day_30_costs_the_month_of_application(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = _first_month(family, monkeypatch, contacted=False)
    assert shown["values"]["initial_month_allotment"] == "0"
    (late,) = _input(shown["trace"], "late_on_day_30")
    assert (late["fact"], late["given_on"]) == (
        "interview",
        (_today() + timedelta(days=30)).isoformat(),
    )
    url = f"/v1/determinations/{shown['determination_id']}/notice"
    notice = family.api.get(url, params={"language": "en"}, headers=family.worker).json()
    assert "You missed your interview on" in _text(notice, "benefits")


def test_not_when_the_household_got_in_touch_by_day_30(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = _first_month(family, monkeypatch, contacted=True)
    assert shown["values"]["initial_month_allotment"] != "0"
    assert _input(shown["trace"], "late_on_day_30") is None
