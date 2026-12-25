"""Giving the notices about a fair hearing, and a hearing that goes on after all (#47):
docs/architecture/appeals.md#notices. MSP and SNAP decisions made through the API."""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.hearings import (
    HearingDecision,
    HearingNotice,
    HearingNoticeKind,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.models.notices import DeliveryMethod
from app.notices.snap import RHODE_ISLAND
from app.services import hearings as hearing_service
from app.services.parameters import load_parameters
from tests.db_helpers import DemoMode
from tests.figures import draft_figures
from tests.test_hearing_tasks import (
    DAY,
    Who,
    _asked,
    _decided,
    _post,
    _waiting,
    officer,
    today,
)
from tests.test_hearings_api import WRITTEN
from tests.test_msp_applications import registered, reviewed, worker
from tests.test_representatives import medicaid, snap
from tests.test_snap_determinations import Family, family

pytestmark = pytest.mark.db

__all__ = ["family", "officer", "registered", "reviewed", "worker"]  # the fixtures

SPANISH = {part: f"{words} En español." for part, words in WRITTEN.items()} | {"language": "es"}


def _set(api: TestClient, who: Who, hearing: str, ahead: int, **said: Any) -> dict[str, Any]:
    when = {"scheduled_for": f"{today() + ahead * DAY}T10:00", "location": "Synthetic room 2"}
    return _post(api, who, f"/{hearing}/schedule", **when | said)


def _read(api: TestClient, who: Who, hearing: str, **said: str) -> Any:
    return api.get(f"/v1/hearings/{hearing}/notice", params={"language": "en"} | said, headers=who)


def _give(api: TestClient, who: Who, hearing: str, kind: str, **said: Any) -> dict[str, Any]:
    given = {"kind": kind, "language": "en", "method": "by_mail"} | said
    return _post(api, who, f"/{hearing}/notice/given", **given)


def _refused(api: TestClient, who: Who, path: str, **said: Any) -> str:
    response = api.post(f"/v1/hearings{path}", json=said, headers=who)
    assert response.status_code in (409, 422), response.text
    return str(response.json()["detail"][0]["type"])


def _view(api: TestClient, who: Who, hearing: str) -> dict[str, Any]:
    response = api.get(f"/v1/hearings/{hearing}", headers=who)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _held(
    session: Session, hearing: str, *, told: int | None, ago: int = 1, **said: Any
) -> HearingSchedule:
    """A hearing whose day was ``ago`` days ago, set 40 days before it, and the household told
    ``told`` days before it. Written directly: nobody can go back in time through the API."""
    held = today() - ago * DAY

    def at(day: date) -> datetime:
        return datetime.combine(day, time(10), RHODE_ISLAND)

    schedule = HearingSchedule(
        hearing_request_id=uuid.UUID(hearing),
        scheduled_for=at(held),
        location="Synthetic room 2",
        created_at=at(held - 40 * DAY),
        created_by="test-suite",
        **said,
    )
    session.add(schedule)
    session.flush()
    if told is not None:
        session.add(
            HearingNotice(
                hearing_request_id=uuid.UUID(hearing),
                kind=HearingNoticeKind.SCHEDULED,
                hearing_schedule_id=schedule.id,
                language="en",
                wording_version=1,
                method=DeliveryMethod.BY_MAIL,
                given_on=held - told * DAY,
                created_at=at(held - told * DAY),
                created_by="test-suite",
            )
        )
    session.commit()
    return schedule


def _ended(outcome: str, **said: Any) -> dict[str, Any]:
    return {"outcome": outcome, "decided_on": today().isoformat()} | said


# -- the day of the hearing -----------------------------------------------------------------------


def test_the_household_is_told_of_the_day(
    api: TestClient, worker: Who, reviewed: None, db_session: Session
) -> None:
    decided = _decided(api, worker)
    hearing = _asked(api, worker, decided)
    assert _read(api, worker, hearing, kind="scheduled").json()["detail"][0]["type"] == "no_day_set"
    _set(api, worker, hearing, 20, location=None)
    missing = _read(api, worker, hearing, kind="scheduled")
    assert (missing.status_code, missing.json()["detail"][0]["type"]) == (409, "place_missing")
    _set(api, worker, hearing, 20)

    since = db_session.scalar(select(func.max(AuditEvent.seq)))
    shown = _read(api, worker, hearing, kind="scheduled")
    assert shown.status_code == 200, shown.text
    notice = shown.json()
    assert (notice["kind"], notice["draft"], notice["copies"]) == ("scheduled", True, [])
    about = next(s for s in notice["sections"] if s["id"] == "about")
    assert about["passages"][1]["items"]  # the rules the decision used
    events = db_session.scalars(select(AuditEvent).where(AuditEvent.seq > since))
    seen = {e.resource_type for e in events}
    assert {"hearing_request", "hearing_schedule", "person_name"} <= seen
    assert _read(api, worker, hearing, kind="scheduled").json() == notice  # the same each time

    by = today() + 5 * DAY  # 15 days before it
    told = _view(api, worker, hearing)["day_notice"]
    assert told == {"given_on": None, "by": by.isoformat(), "copies_owed": 0, "in_time": None}
    _give(api, worker, hearing, "scheduled")
    told = _view(api, worker, hearing)["day_notice"]
    assert (told["given_on"], told["in_time"]) == (today().isoformat(), True)
    [given] = api.get(f"/v1/hearings/{hearing}/notice/given?kind=scheduled", headers=worker).json()
    assert (given["method"], given["language"]) == ("by_mail", "en")

    _set(api, worker, hearing, 30)  # another day has a notice of its own
    assert _view(api, worker, hearing)["day_notice"]["given_on"] is None
    listed = api.get(f"/v1/hearings/{hearing}/notice/given?kind=scheduled", headers=worker)
    assert listed.json() == []


@pytest.mark.parametrize("expedited", [False, True])
def test_a_day_too_soon_is_told_late_unless_expedited(
    api: TestClient, worker: Who, reviewed: None, expedited: bool
) -> None:
    hearing = _asked(api, worker, _decided(api, worker), expedited=expedited)
    _set(api, worker, hearing, 10)
    _give(api, worker, hearing, "scheduled")  # recorded all the same: it is what happened
    told = _view(api, worker, hearing)["day_notice"]
    assert told["in_time"] is expedited
    ahead = 9 if expedited else -5
    assert told["by"] == (today() + ahead * DAY).isoformat()


@pytest.mark.parametrize("days", [-1, 1])
def test_a_notice_is_given_between_its_day_and_today(
    api: TestClient, worker: Who, reviewed: None, days: int
) -> None:
    hearing = _asked(api, worker, _decided(api, worker))
    _set(api, worker, hearing, 20)
    on = (today() + days * DAY).isoformat()
    said = {"kind": "scheduled", "language": "en", "method": "by_mail", "given_on": on}
    assert _refused(api, worker, f"/{hearing}/notice/given", **said) == "invalid_date"


def test_a_representative_gets_a_copy_and_the_notice_is_in_time_only_with_it(
    api: TestClient, worker: Who, reviewed: None
) -> None:
    """210-RICR-10-05-2 sections 2.3.1(B), 2.3.1(F)(1)."""
    decided = _decided(api, worker)
    hearing = _asked(api, worker, decided)
    person = _view(api, worker, hearing)["request"]["person_id"]
    path = f"/v1/people/{person}/representatives"
    for said in (medicaid(), medicaid(name="Quinn Example", notices=False, sign_application=True)):
        assert api.post(path, json=said, headers=worker).status_code == 201
    _set(api, worker, hearing, 20)
    [copy] = _read(api, worker, hearing, kind="scheduled").json()["copies"]
    assert copy["name"] == "Rowan Example"
    whose = copy["representative"]
    theirs = _read(api, worker, hearing, kind="scheduled", representative=whose).json()
    assert theirs["addressee"] == "Rowan Example, Synthetic Legal Aid"
    assert theirs["sections"][0]["id"] == "copy"
    nobody = _read(api, worker, hearing, kind="scheduled", representative=str(uuid.uuid4()))
    assert nobody.json()["detail"][0]["type"] == "not_a_representative"

    _give(api, worker, hearing, "scheduled")
    told = _view(api, worker, hearing)["day_notice"]
    assert (told["copies_owed"], told["in_time"]) == (1, None)
    assert _waiting(api, worker)[0]["notice_due"] is True
    _give(api, worker, hearing, "scheduled", representative=whose)
    told = _view(api, worker, hearing)["day_notice"]
    assert (told["copies_owed"], told["in_time"]) == (0, True)
    assert _waiting(api, worker)[0]["notice_due"] is False


def test_only_snap_has_less_notice(api: TestClient, worker: Who, reviewed: None) -> None:
    hearing = _asked(api, worker, _decided(api, worker))
    said = {"scheduled_for": f"{today() + 3 * DAY}T10:00", "less_notice": True}
    assert _refused(api, worker, f"/{hearing}/schedule", **said) == "less_notice_not_allowed"


# -- how it ended ---------------------------------------------------------------------------------


def test_a_decision_is_written_in_the_language_of_its_notice(
    api: TestClient, worker: Who, officer: Who, reviewed: None
) -> None:
    """42 CFR 431.244(d), (e); R.I. Gen. Laws 42-35-12. The Spanish is a person's translation."""
    hearing = _asked(api, worker, _decided(api, worker))
    path = f"/{hearing}/decide"
    assert _refused(api, officer, path, **_ended("upheld")) == "written_decision_required"
    part = WRITTEN | {"effect": None}
    assert (
        _refused(api, officer, path, **_ended("upheld", written=part))
        == "written_decision_required"
    )
    undecided = _read(api, worker, hearing, kind="decision").json()
    assert undecided["detail"][0]["type"] == "hearing_not_decided"
    assert _refused(api, officer, f"/{hearing}/decision-text", **WRITTEN) == "not_decided"
    _post(api, officer, path, **_ended("upheld", written=WRITTEN))
    over = _read(api, worker, hearing, kind="scheduled").json()
    assert over["detail"][0]["type"] == "already_decided"

    text = f"/{hearing}/decision-text"
    assert "Synthetic facts." in _read(api, worker, hearing, kind="decision").text
    spanish = _read(api, worker, hearing, kind="decision", language="es")
    assert spanish.json()["detail"][0]["type"] == "not_translated"
    said = {"kind": "decision", "language": "es", "method": "in_person"}
    assert _refused(api, worker, f"/{hearing}/notice/given", **said) == "not_translated"
    assert _refused(api, officer, text, **SPANISH | {"facts": None}) == "written_decision_required"
    assert api.post(f"/v1/hearings{text}", json=SPANISH, headers=worker).status_code == 403
    _post(api, officer, text, **SPANISH)
    _post(api, officer, text, **SPANISH | {"facts": "Corregido."})  # before it is given
    assert "Corregido." in _read(api, worker, hearing, kind="decision", language="es").text
    _give(api, worker, hearing, "decision", language="es", method="in_person")
    assert _refused(api, officer, text, **SPANISH) == "already_given"
    _post(api, officer, text, **WRITTEN)  # nobody was given the English
    view = _view(api, worker, hearing)
    assert [w["language"] for w in view["written"]] == ["en", "es"]
    assert view["decision_notice"]["given_on"] == today().isoformat()
    assert view["decision_notice"]["by"] is None
    assert _waiting(api, worker) == []


def test_a_dismissal_needs_its_reasons(
    api: TestClient, worker: Who, officer: Who, reviewed: None
) -> None:
    hearing = _asked(api, worker, _decided(api, worker))
    assert _refused(api, officer, f"/{hearing}/decide", **_ended("dismissed")) == "reasons_required"
    reasons = {"language": "en", "conclusions": "Synthetic reasons for dismissing it."}
    _post(api, officer, f"/{hearing}/decide", **_ended("dismissed", written=reasons))
    assert reasons["conclusions"] in _read(api, worker, hearing, kind="decision").text
    # It can't be undone as a no-show or a withdrawal can.
    again = {"asked_on": today().isoformat()}
    assert _refused(api, officer, f"/{hearing}/vacate-dismissal", **again) == "cannot_reopen"


# -- a household that did not appear --------------------------------------------------------------


def test_a_no_show_needs_a_notice_given_in_time(
    api: TestClient, worker: Who, officer: Who, reviewed: None, db_session: Session
) -> None:
    """42 CFR 431.223(b), 431.240(a)(2); 7 CFR 273.15(j)(1)(ii), (l) (decision of 2026-12-25)."""
    path = f"/{_asked(api, worker, _decided(api, worker))}/decide"
    hearing = path.split("/")[1]
    assert _refused(api, officer, path, **_ended("no_show")) == "no_day_set"
    _set(api, worker, hearing, 20)
    _give(api, worker, hearing, "scheduled")
    assert _refused(api, officer, path, **_ended("no_show")) == "not_held_yet"

    for told, code in ((None, "not_told_in_time"), (14, "not_told_in_time"), (15, None)):
        hearing = _asked(api, worker, _decided(api, worker))
        _held(db_session, hearing, told=told)
        path = f"/{hearing}/decide"
        if code:
            assert _refused(api, officer, path, **_ended("no_show")) == code
        else:
            assert _post(api, officer, path, **_ended("no_show"))["outcome"] == "no_show"
    assert "Nobody came" in _read(api, worker, hearing, kind="decision").text


def test_good_cause_vacates_a_no_show(
    api: TestClient, worker: Who, officer: Who, reviewed: None, db_session: Session
) -> None:
    """210-RICR-10-05-2 section 2.3.1(E)(3), (4): a new day, and the same time limit."""
    hearing = _asked(api, worker, _decided(api, worker))
    by = _view(api, worker, hearing)["decide_by"]
    _held(db_session, hearing, told=20)
    vacate, asked = f"/{hearing}/vacate-dismissal", {"asked_on": today().isoformat()}
    assert _refused(api, officer, vacate, **asked) == "not_over"
    _post(api, officer, f"/{hearing}/decide", **_ended("no_show"))
    assert api.post(f"/v1/hearings{vacate}", json=asked, headers=worker).status_code == 403
    for day in (today() - DAY, today() + DAY):
        said = {"asked_on": day.isoformat()}
        assert _refused(api, officer, vacate, **said) == "asked_on_out_of_range"
    assert _refused(api, worker, f"/{hearing}/reinstate", **asked) == "cannot_reopen"

    view = _post(api, officer, vacate, **asked)
    assert (view["decision"], view["schedule"], view["decide_by"]) == (None, None, by)
    assert [r["reason"] for r in view["reopenings"]] == ["good_cause"]
    assert [t["step"] for t in _waiting(api, worker)] == ["schedule"]
    _set(api, worker, hearing, 20)
    _post(api, officer, f"/{hearing}/decide", **_ended("upheld", written=WRITTEN))
    assert _view(api, worker, hearing)["decision"]["outcome"] == "upheld"


# -- SNAP: less notice, and taking a withdrawal back ----------------------------------------------


@pytest.fixture
def snap_hearing(family: Family, db_session: Session) -> str:
    """Asked for on a family's SNAP decision, seven days ago."""
    family.file()
    determination = family.determine()["determination_id"]
    said = {"determination_id": determination, "channel": "phone"}
    asked = _post(
        family.api, family.worker, "", requested_on=(today() - 7 * DAY).isoformat(), **said
    )
    return str(asked["id"])


def test_a_snap_household_can_ask_for_less_notice(family: Family, snap_hearing: str) -> None:
    """7 CFR 273.15(l)."""
    api, who = family.api, family.worker
    _set(api, who, snap_hearing, 3, less_notice=True)
    _give(api, who, snap_hearing, "scheduled")
    view = _view(api, who, snap_hearing)
    assert view["schedule"]["less_notice"] is True
    assert view["day_notice"]["in_time"] is True


def test_every_snap_representative_gets_a_copy(
    family: Family, snap_hearing: str, db_session: Session
) -> None:
    person = db_session.scalars(
        select(HearingRequest.person_id).where(HearingRequest.id == uuid.UUID(snap_hearing))
    ).one()
    path = f"/v1/people/{person}/representatives"
    assert family.api.post(path, json=snap(), headers=family.worker).status_code == 201
    _set(family.api, family.worker, snap_hearing, 20)
    shown = _read(family.api, family.worker, snap_hearing, kind="scheduled").json()
    assert [c["name"] for c in shown["copies"]] == ["Sky Example"]


def test_a_snap_withdrawal_by_word_of_mouth_can_be_taken_back(
    family: Family, snap_hearing: str, officer: Who, monkeypatch: pytest.MonkeyPatch
) -> None:
    """7 CFR 273.15(j)(2): a letter within 10 days, 10 more to ask for it back, and the time to
    decide it starts again."""
    api, who = family.api, family.worker
    first = _view(api, who, snap_hearing)["decide_by"]
    path = f"/{snap_hearing}/decide"
    assert _refused(api, officer, path, **_ended("withdrawn")) == "withdrawn_how_required"
    _post(api, officer, path, **_ended("withdrawn", withdrawn_orally=True))
    [task] = _waiting(api, who)
    by = (today() + 10 * DAY).isoformat()
    assert (task["step"], task["notice_due"], task["notice_by"]) == ("notice", True, by)
    assert _view(api, who, snap_hearing)["reinstate_until"] is None
    _give(api, who, snap_hearing, "decision")
    until = (today() + 15 * DAY).isoformat()  # 5 for the mail
    assert _view(api, who, snap_hearing)["reinstate_until"] == until
    assert _waiting(api, who) == []

    view = _post(api, who, f"/{snap_hearing}/reinstate", asked_on=today().isoformat())
    assert (view["decision"], view["reinstate_until"]) == (None, None)
    moved = date.fromisoformat(view["decide_by"]) - date.fromisoformat(first)
    assert moved == timedelta(days=7)
    assert [t["step"] for t in _waiting(api, who)] == ["schedule"]


def test_a_snap_withdrawal_in_writing_cannot(
    family: Family, snap_hearing: str, officer: Who
) -> None:
    said = _ended("withdrawn", withdrawn_orally=False)
    _post(family.api, officer, f"/{snap_hearing}/decide", **said)
    path = f"/{snap_hearing}/reinstate"
    back = {"asked_on": today().isoformat()}
    assert _refused(family.api, family.worker, path, **back) == "cannot_reopen"


# -- decided in DEMO MODE, or before a decision was written ----------------------------------------


def test_a_demo_decision_is_labeled_and_only_in_demo_mode(
    api: TestClient, worker: Who, owner_session: Session, registered: None, demo_mode: DemoMode
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    demo_mode(True)
    hearing = _asked(api, worker, _decided(api, worker))
    _set(api, worker, hearing, 20)
    notice = _read(api, worker, hearing, kind="scheduled").json()
    assert notice["demo"] is True
    assert notice["disclaimers"][0].startswith("DEMO MODE.")
    demo_mode(False)
    refused = _read(api, worker, hearing, kind="scheduled").json()
    assert refused["detail"][0]["type"] == "parameters_not_reviewed"


@pytest.mark.parametrize(
    ("outcome", "code"),
    [(HearingOutcome.UPHELD, "decision_not_written"), (HearingOutcome.NO_SHOW, "no_day_set")],
)
def test_one_decided_before_there_were_notices(
    api: TestClient,
    worker: Who,
    officer: Who,
    reviewed: None,
    db_session: Session,
    outcome: HearingOutcome,
    code: str,
) -> None:
    """It has no words, or no day, until the hearing officer writes them."""
    hearing = _asked(api, worker, _decided(api, worker))
    db_session.add(
        HearingDecision(
            hearing_request_id=uuid.UUID(hearing),
            outcome=outcome,
            decided_on=today(),
            created_by="test-suite",
        )
    )
    db_session.commit()
    missing = _read(api, worker, hearing, kind="decision").json()
    assert missing["detail"][0]["type"] == code
    if outcome is HearingOutcome.UPHELD:
        _post(api, officer, f"/{hearing}/decision-text", **WRITTEN)
        assert _read(api, worker, hearing, kind="decision").status_code == 200


# -- figures nobody reviewed ----------------------------------------------------------------------


def test_without_its_figure_nothing_is_in_time_and_no_notice_is_given(
    api: TestClient,
    worker: Who,
    officer: Who,
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.params import ParameterError
    from app.services import hearing_notices

    held, ahead = (_asked(api, worker, _decided(api, worker)) for _ in range(2))
    _held(db_session, held, told=20)
    _set(api, worker, ahead, 20)

    class Nothing:
        drafts_used: frozenset[str] = frozenset()

        def get(self, *_: object) -> None:
            raise ParameterError("not on record")

    for module in (hearing_service, hearing_notices):
        monkeypatch.setattr(module, "parameter_set", lambda *_, **__: Nothing())
    told = _view(api, worker, held)["day_notice"]
    assert (told["by"], told["in_time"]) == (None, None)
    code = _refused(api, officer, f"/{held}/decide", **_ended("no_show"))
    assert code == "parameters_not_reviewed"
    notice = _read(api, worker, ahead, kind="scheduled").json()
    assert notice["detail"][0]["type"] == "parameters_missing"
