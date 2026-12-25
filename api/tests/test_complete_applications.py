"""When a Medicaid application is complete, and Rhode Island's own time to decide it (#366):
docs/architecture/complete-applications.md."""

import uuid
from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationPerson
from app.models.facts import PersonFact
from app.notices.snap import RHODE_ISLAND
from app.reports import limits
from app.reports.compliance import MEASURES
from app.reports.records import Asked, Delay
from app.rules import Outcome, Program
from app.schemas.reports import MeasureOut
from app.services.evidence import EvidenceRepository
from app.services.medicaid_renewals import RenewalReader
from tests.auth_helpers import bearer
from tests.test_msp_applications import Mint, registered, worker
from tests.test_reports import DAY, DEC, JAN, Office, _trace, at, figures, office

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("registered")]
__all__ = ["figures", "office", "registered", "worker"]  # fixtures, used by name

FILED = date(2026, 11, 2)
BY_30 = date(2026, 12, 2)
BY_90 = date(2027, 1, 31)
OLD, YOUNG = date(1950, 1, 1), date(1980, 1, 1)
DECEMBER = (DEC, date(2026, 12, 31))
JANUARY = (JAN, BY_90)
STATE = "medicaid_complete_application"


def counted(m: MeasureOut) -> tuple[int | None, ...]:
    return m.due, m.in_time, m.excused, m.late, m.not_done, m.not_complete, m.asked_late


def ask(asked: date, received: date | None) -> Asked:
    return Asked(None, asked, received)


def listed(session: Session, application: Application) -> None:
    """The applicant, on the application's list of people."""
    who = application.applicant_person_id
    session.add(
        ApplicationPerson(application_id=application.id, person_id=who, ref="ann", position=0)
    )
    session.commit()


# -- when it is complete --------------------------------------------------------------------------


def test_an_application_is_complete_when_the_last_thing_asked_for_came() -> None:
    first, second = FILED + 3 * DAY, FILED + 10 * DAY
    for asked, since, still_open in (
        ([], FILED, False),
        ([ask(FILED, second), ask(first, first)], second, False),
        ([ask(first, second), ask(first, None)], second, True),
    ):
        found = limits.completed(FILED, asked, 30, None)
        assert (found.since, found.open, found.asked_late) == (since, still_open, False)


def test_asking_when_the_time_was_up_is_told_apart() -> None:
    came = FILED + 10 * DAY
    for day, late in ((40, False), (41, True)):
        asked = [ask(FILED + day * DAY, None), ask(FILED, came)]
        found = limits.completed(FILED, asked, 30, None)
        assert (found.since, found.open, found.asked_late) == (came, True, late)
    # The time had not begun: something else was still to come.
    waiting = [ask(FILED, None), ask(FILED + 60 * DAY, None)]
    assert not limits.completed(FILED, waiting, 30, None).asked_late


def test_what_came_after_the_notice_had_no_part_in_the_decision() -> None:
    told = FILED + 20 * DAY
    after = limits.completed(FILED, [ask(told + DAY, told + 5 * DAY)], 30, told)
    assert (after.since, after.open) == (FILED, False)
    never = limits.completed(FILED, [ask(FILED, told + DAY)], 30, told)
    assert (never.since, never.open) == (FILED, True)
    same_day = limits.completed(FILED, [ask(FILED, told)], 30, told)
    assert (same_day.since, same_day.open) == (told, False)


def test_a_delay_before_the_application_was_complete_does_not_count_again() -> None:
    since = FILED + 10 * DAY
    before, across, open_ = (
        Delay(None, FILED, FILED + 10 * DAY),
        Delay(None, FILED, FILED + 14 * DAY),
        Delay(None, FILED, None),
    )
    left = limits.since_complete([before, across, open_], since)
    assert left == [Delay(None, since, FILED + 14 * DAY), Delay(None, since, None)]


# -- the State's limits ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "born", "due"),
    [
        ("magi", None, BY_30),
        ("ead", OLD, BY_30),
        ("ead", YOUNG, BY_90),
        ("ltss", OLD, BY_90),
        ("ltss", YOUNG, BY_90),
        ("ltss", None, BY_90),  # the same at any age
    ],
)
def test_the_states_limit_for_each_group(
    office: Office, kind: str, born: date | None, due: date
) -> None:
    for told in (due, due + DAY):
        application = office.file(kind, FILED, who=office.person(born))
        if kind == "ltss":
            # Recorded with it, at 9 o'clock: what tells it from an EAD one.
            who = application.applicant_person_id
            listed(office.session, application)
            office._fact(who, "ltss_answers", {"applying": True}, FILED, hour=9)
        office.notify(office.decide(application, told, kind=kind), told)
    found = office.measure(STATE, kind, (due, due))
    assert counted(found) == (2, 1, 0, 1, 0, 0, 0)
    assert (found.in_time_rate, found.longest_late_days) == (0.5, 1)


def test_no_state_limit_names_the_medicare_savings_programs(office: Office) -> None:
    [ours] = [m for m in MEASURES if m.id == STATE]
    assert ours.kinds == ("magi", "ead", "ltss")
    # Only this measure can wait for a complete application.
    assert [m.id for m in MEASURES if m.from_complete] == [STATE]
    federal = office.measure("medicaid_application", "msp", DECEMBER)
    assert (federal.not_complete, federal.asked_late) == (None, None)


def test_the_time_runs_from_the_day_the_last_thing_came(office: Office) -> None:
    came = FILED + 10 * DAY
    due = came + 30 * DAY
    for told in (due, due + DAY):
        application = office.file("ead", FILED, who=office.person(OLD))
        office.ask(application, FILED + DAY, came)
        office.ask(application, FILED + DAY, FILED + 5 * DAY)
        office.notify(office.decide(application, told), told)
    assert counted(office.measure(STATE, "ead", (due, due))) == (2, 1, 0, 1, 0, 0, 0)
    # The federal limit still runs from the filing.
    federal = office.measure("medicaid_application", "ead", DECEMBER)
    assert (federal.due, federal.in_time) == (2, 2)


def test_one_still_waiting_is_not_complete_and_never_in_time(office: Office) -> None:
    waiting, denied = (office.file("ead", FILED, who=office.person(OLD)) for _ in range(2))
    for application in (waiting, denied):
        office.ask(application, FILED + DAY)
    told = FILED + 20 * DAY
    office.notify(office.decide(denied, told, "EAD-TEST"), told, "denial")
    found = office.measure(STATE, "ead", DECEMBER)
    assert counted(found) == (0, 0, 0, 0, 0, 2, 0)
    assert found.in_time_rate is None
    # On the day it would be due, only the one already decided can be counted.
    early = office.measure(STATE, "ead", DECEMBER, at(BY_30))
    assert early.not_complete == 1


def test_asking_late_moves_the_day_and_is_shown(office: Office) -> None:
    asked = BY_30 + DAY
    came = asked + 5 * DAY
    due = came + 30 * DAY
    application = office.file("ead", FILED, who=office.person(OLD))
    office.ask(application, asked, came)
    office.notify(office.decide(application, due), due)
    found = office.measure(STATE, "ead", (due, due))
    assert counted(found) == (1, 1, 0, 0, 0, 0, 1)
    waits = office.file("ead", FILED, who=office.person(OLD))
    office.ask(waits, asked)
    assert counted(office.measure(STATE, "ead", (BY_30, BY_30))) == (0, 0, 0, 0, 0, 1, 1)


def test_a_request_concerns_the_person_it_was_recorded_about(office: Office) -> None:
    ann, bo = office.person(OLD), office.person(OLD)
    application = office.file("ead", FILED, who=ann)
    for who in (ann, bo):
        office.decide(application, FILED + DAY, who=who, outcome=Outcome.UNKNOWN)
    office.ask(application, FILED + DAY, who=bo)
    assert counted(office.measure(STATE, "ead", DECEMBER)) == (1, 0, 0, 0, 1, 1, 0)


def test_a_report_counts_only_the_requests_recorded_by_then(office: Office) -> None:
    application = office.file("ead", FILED, who=office.person(OLD))
    recorded = date(2026, 12, 20)
    office.ask(application, FILED + DAY, recorded=recorded)
    before = office.measure(STATE, "ead", DECEMBER, at(recorded - DAY))
    assert counted(before) == (1, 0, 0, 0, 1, 0, 0)
    since = office.measure(STATE, "ead", DECEMBER, at(recorded))
    assert counted(since) == (0, 0, 0, 0, 0, 1, 0)


def test_a_delay_is_excused_from_the_states_limit_too_but_not_twice(office: Office) -> None:
    """42 CFR 435.912(e): "within the standards", those of the State under (b) included."""
    came = FILED + 10 * DAY
    due = came + 30 * DAY
    for ended, told in ((came, due + DAY), (came + 4 * DAY, due + 4 * DAY)):
        application = office.file("ead", FILED, who=office.person(OLD))
        office.ask(application, FILED, came)
        office.delay(application, "applicant_action", FILED, ended)
        office.notify(office.decide(application, told), told)
    assert counted(office.measure(STATE, "ead", (due, due))) == (2, 0, 1, 1, 0, 0, 0)


def test_the_days_to_answer_a_notice_of_noncompliance_excuse_it(office: Office) -> None:
    for told in (35, 36):
        application = office.file("magi", FILED)
        waits = office.decide(
            application,
            date(2026, 11, 20),
            outcome=Outcome.UNKNOWN,
            trace=_trace(community_engagement_asked=True),
        )
        office.notify(waits, date(2026, 11, 21), "pending")
        office.notify(office.decide(application, BY_30 + told * DAY), BY_30 + told * DAY)
    found = office.measure(STATE, "magi", DECEMBER)
    assert counted(found) == (2, 0, 1, 1, 0, 0, 0)
    assert "magi.community_engagement.noncompliance_days" in found.parameters


def test_without_an_age_or_a_figure_the_limit_is_not_known(office: Office) -> None:
    office.file("ead", FILED)  # no birth date
    assert office.measure(STATE, "ead", DECEMBER).blank == "limit_not_known"
    # Only while it could be due: 90 days is the longest it could take.
    assert office.measure(STATE, "ead", (date(2027, 2, 1), date(2027, 2, 28))).due == 0
    # Before the State's figure is on record.
    long_ago = date(2025, 6, 2)
    office.file("magi", long_ago)
    period = (date(2025, 7, 1), date(2025, 7, 31))
    assert office.measure(STATE, "magi", period).blank == "limit_not_known"


# -- recording one --------------------------------------------------------------------------------


def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


@pytest.fixture
def filed(db_session: Session) -> tuple[str, str]:
    """An EAD application filed 40 days ago: its requests, and its applicant."""
    application = Office(db_session).file("ead", today() - 40 * DAY)
    who = application.applicant_person_id
    listed(db_session, application)
    assert application.program is Program.NON_MAGI_MEDICAID
    return f"/v1/medicaid/applications/{application.id}/requests", str(who)


def _why(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["detail"][0]["type"]


def test_a_worker_records_what_was_asked_for_and_the_day_it_came(
    api: TestClient, worker: dict[str, str], filed: tuple[str, str], db_session: Session
) -> None:
    url, ann = filed
    assert api.get(url, headers=worker).json() == {"requests": []}
    asked = (today() - 20 * DAY).isoformat()
    said = {"item": "resources", "asked_on": asked}
    response = api.post(url, json=said, headers=worker)
    assert response.status_code == 201, response.text
    [request] = response.json()["requests"]
    assert request == {**said, "id": request["id"], "person_id": None, "received_on": None}
    came = {"received_on": (today() - 5 * DAY).isoformat()}
    path = f"{url}/{request['id']}"
    done = api.post(f"{path}/received", json=came, headers=worker)
    assert done.json()["requests"] == [request | came]
    assert _why(api.post(f"{path}/received", json=came, headers=worker)) == (
        409,
        "already_received",
    )
    only = {"item": "health", "asked_on": asked, "person_id": ann}
    both = api.post(url, json=only | {"received_on": asked}, headers=worker).json()["requests"]
    assert [(r["item"], r["person_id"]) for r in both] == [("resources", None), ("health", ann)]
    gone = api.post(f"{path}/retraction", headers=worker)
    assert [r["item"] for r in gone.json()["requests"]] == ["health"]
    assert api.post(f"{path}/retraction", headers=worker).status_code == 404
    history = EvidenceRepository(db_session, PersonFact).history(uuid.UUID(request["id"]))
    received = came["received_on"]
    assert [r.attributes["received_on"] for r in history] == [None, received, received]
    assert {r.source for r in history} == {EvidenceSource.CASEWORKER}


def test_what_cannot_be_recorded(
    api: TestClient, worker: dict[str, str], filed: tuple[str, str]
) -> None:
    url, _ = filed
    day = today() - 10 * DAY
    good = {"item": "form", "asked_on": day.isoformat()}
    tomorrow = (today() + DAY).isoformat()
    for change, why in (
        ({"person_id": str(uuid.uuid4())}, "not_about_person"),
        ({"asked_on": (today() - 41 * DAY).isoformat()}, "before_start"),
        ({"received_on": (day - DAY).isoformat()}, "received_before_asked"),
        ({"asked_on": tomorrow}, "future_date"),
        ({"received_on": tomorrow}, "future_date"),
    ):
        assert _why(api.post(url, json=good | change, headers=worker)) == (422, why)
    for change in ({"item": "diary"}, {"note": "the statement of her account"}):
        assert api.post(url, json=good | change, headers=worker).status_code == 422
    assert api.get(url, headers=worker).json()["requests"] == []


def test_who_may_record_it_and_on_which_applications(
    api: TestClient, worker: dict[str, str], filed: tuple[str, str], mint: Mint, db_session: Session
) -> None:
    url, _ = filed
    good = {"item": "income", "asked_on": today().isoformat()}
    officer = bearer(
        mint(sub="officer-0001", roles=("hearing_officer",)), **{"X-Purpose-Of-Use": "appeal"}
    )
    assert api.get(url, headers=officer).status_code == 200
    assert api.post(url, json=good, headers=officer).status_code == 403
    # Nothing else is complete only once what was asked for came.
    for kind in ("snap", "msp", "magi"):
        other = Office(db_session).file(kind, today())
        path = f"/v1/medicaid/applications/{other.id}/requests"
        assert api.get(path, headers=worker).status_code == 404
        assert api.post(path, json=good, headers=worker).status_code == 404


def test_a_request_is_nothing_the_person_sent(office: Office) -> None:
    application = office.file("ead", FILED)
    who = application.applicant_person_id
    day = date(2026, 12, 9)
    office.ask(application, day, day)
    assert not RenewalReader(office.session).recorded_between([who], day, day)
