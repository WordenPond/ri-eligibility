"""Why a deadline was missed, when the law excuses it (#367): docs/architecture/delays.md. How the
reports count an excused delay, and the endpoints that record one."""

import uuid
from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource
from app.facts.types import DeadlineDelayV1
from app.models.audit import AuditEvent
from app.models.facts import PersonFact
from app.notices.snap import RHODE_ISLAND
from app.reports import limits
from app.reports.records import Delay
from app.rules import Outcome
from app.schemas.reports import MeasureOut
from app.services.delays import EXCUSES
from app.services.evidence import EvidenceRepository
from app.services.medicaid_renewals import RenewalReader
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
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
from tests.test_reports import (
    DAY,
    DEC,
    JAN,
    Office,
    _trace,
    at,
    blanks,
    figures,
    lines,
    office,
)

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("registered")]
__all__ = ["figures", "office", "registered", "reviewed", "worker"]  # fixtures, used by name

FILED = date(2026, 11, 2)  # SNAP: due December 2, day 60 is January 1; Medicaid: December 17
DECEMBER = (DEC, date(2026, 12, 31))
QUARTER = (JAN, date(2027, 3, 31))


def counted(m: MeasureOut) -> tuple[int | None, ...]:
    return m.due, m.in_time, m.excused, m.late, m.not_done


def span(began: date, ended: date | None) -> Delay:
    return Delay(None, began, ended)


# -- how long a delay extends a limit -------------------------------------------------------------


def test_a_limit_is_extended_by_each_day_of_a_delay_once() -> None:
    due = date(2026, 12, 17)
    ten = span(date(2026, 12, 1), date(2026, 12, 11))
    assert limits.excused(due, []) == due
    assert limits.excused(due, [ten]) == due + 10 * DAY
    # Two at once: the days they share count once, whichever comes first.
    other = span(date(2026, 12, 6), date(2026, 12, 14))
    inside = span(date(2026, 12, 3), date(2026, 12, 5))
    assert limits.excused(due, [other, ten]) == due + 13 * DAY
    assert limits.excused(due, [inside, ten]) == due + 10 * DAY
    assert limits.excused(due, [span(date(2026, 12, 1), None)]) == date.max


def test_a_delay_that_begins_after_the_time_is_up_excuses_nothing() -> None:
    due = date(2026, 12, 17)
    assert limits.excused(due, [span(due, due + 5 * DAY)]) == due + 5 * DAY
    assert limits.excused(due, [span(due + DAY, due + 5 * DAY)]) == due
    # Unless an earlier one had put that day off.
    first = span(date(2026, 12, 10), date(2026, 12, 13))
    assert limits.excused(due, [span(due + DAY, due + 5 * DAY), first]) == due + 7 * DAY


# -- SNAP applications: worked out, never recorded ----------------------------------------------


def test_a_households_own_delay_is_excused_until_day_60(office: Office) -> None:
    came = [("income", date(2026, 12, 10))]
    for on, late in (
        (date(2026, 12, 2), []),
        (date(2026, 12, 14), []),
        (date(2026, 12, 14), came),
        (JAN, came),  # day 60
        (date(2027, 1, 2), came),
        # Still not given by day 60: the household's delay then too.
        (date(2027, 1, 5), [*came, ("identity", None)]),
        (date(2027, 1, 5), [("income", date(2027, 1, 2))]),
    ):
        office.decide(office.file("snap", FILED), on, late=late)
    found = office.measure("snap_application", period=DECEMBER)
    assert counted(found) == (7, 1, 4, 2, 0)
    # Of the three not excused, one was in time. The late day counts from day 60.
    assert (found.in_time_rate, found.longest_late_days) == (0.333, 12)


def test_an_application_not_decided_is_excused_as_its_last_decision_found(office: Office) -> None:
    waiting, given, forgotten = (office.file("snap", FILED) for _ in range(3))
    for application, late in (
        (waiting, [("income", None)]),
        (given, [("income", date(2026, 12, 4))]),
        (forgotten, []),
    ):
        office.decide(application, date(2026, 12, 5), outcome=Outcome.UNKNOWN, late=late)
    by_60 = office.measure("snap_application", period=DECEMBER, as_of=at(JAN))
    assert counted(by_60) == (3, 0, 2, 0, 1)
    after = office.measure("snap_application", period=DECEMBER, as_of=at(date(2027, 1, 2)))
    assert counted(after) == (3, 0, 1, 0, 2)


def test_a_recertification_is_excused_for_30_days_after_its_period(office: Office) -> None:
    end = date(2026, 12, 31)
    early, later = date(2026, 12, 10), date(2026, 12, 20)
    came = [("income", date(2027, 1, 5))]
    for filed, on, late in (
        (early, date(2027, 1, 30), came),
        (early, date(2027, 1, 31), came),
        (early, date(2027, 1, 30), []),
        (later, date(2027, 1, 25), came),  # due January 19: what came by then delayed nothing
        (later, date(2027, 1, 25), [("income", date(2027, 1, 20))]),
    ):
        office.decide(office.file("snap", filed), on, recertifies=end, month=JAN, late=late)
    found = office.measure("snap_recertification", period=DECEMBER)
    assert counted(found) == (3, 0, 1, 2, 0)
    january = office.measure("snap_recertification", period=(JAN, date(2027, 1, 31)))
    assert counted(january) == (2, 0, 1, 1, 0)


def test_an_interview_is_excused_only_for_the_one_the_household_missed(office: Office) -> None:
    held = date(2026, 12, 10)
    for fact in ("interview", "income"):
        application = office.file("snap", FILED)
        office.interview(application, "missed", date(2026, 11, 10))
        office.interview(application, "held", held)
        office.decide(application, held, late=[(fact, held)])
    found = office.measure("snap_interview", period=DECEMBER)
    assert counted(found) == (2, 0, 1, 1, 0)


# -- Medicaid applications ------------------------------------------------------------------------


def test_a_recorded_delay_excuses_a_medicaid_decision_day_for_day(office: Office) -> None:
    due = date(2026, 12, 17)
    for told, delays in (
        (due + 10 * DAY, [(FILED, FILED + 10 * DAY)]),
        (due + 11 * DAY, [(FILED, FILED + 10 * DAY)]),
        (due + 40 * DAY, [(FILED + DAY, None)]),
        (due + DAY, []),
    ):
        application = office.file("msp", FILED)
        for began, ended in delays:
            office.delay(application, "applicant_action", began, ended)
        office.notify(office.decide(application, told), told)
    open_still = office.file("msp", FILED)
    office.delay(open_still, "emergency", FILED, None)
    found = office.measure("medicaid_application", "msp", DECEMBER)
    assert counted(found) == (5, 0, 3, 2, 0)
    assert found.longest_late_days == 1  # from the extended day


def test_a_delay_concerns_the_person_it_was_recorded_about(office: Office) -> None:
    ann, bo = office.person(), office.person()
    told = date(2026, 12, 20)
    for about in (ann, None):
        application = office.file("msp", FILED, who=ann)
        for who in (ann, bo):
            office.notify(office.decide(application, told, who=who), told)
        office.delay(application, "physician_action", FILED, FILED + 5 * DAY, who=about)
    found = office.measure("medicaid_application", "msp", DECEMBER)
    assert counted(found) == (4, 0, 3, 1, 0)


def test_a_report_counts_only_the_delays_recorded_by_then(office: Office) -> None:
    application = office.file("msp", FILED)
    recorded = date(2026, 12, 28)
    office.delay(application, "emergency", FILED, FILED + 60 * DAY, recorded=recorded)
    before = office.measure("medicaid_application", "msp", DECEMBER, at(recorded - DAY))
    assert counted(before) == (1, 0, 0, 0, 1)
    since = office.measure("medicaid_application", "msp", DECEMBER, at(recorded))
    assert counted(since) == (1, 0, 1, 0, 0)


def test_the_days_to_answer_a_notice_of_noncompliance_excuse_a_decision(office: Office) -> None:
    """42 CFR 435.912(e)(3): 30 days from receiving it, taken to be five days after it was given."""
    due = date(2026, 12, 17)
    for told, asked in ((35, True), (36, True), (35, False)):
        application = office.file("magi", FILED)
        waits = office.decide(
            application,
            date(2026, 11, 20),
            outcome=Outcome.UNKNOWN,
            trace=_trace(community_engagement_asked=asked),
        )
        office.notify(waits, date(2026, 11, 21), "pending")
        office.notify(office.decide(application, due + told * DAY), due + told * DAY)
    found = office.measure("medicaid_application", "magi", DECEMBER)
    assert counted(found) == (3, 0, 1, 2, 0)
    assert "magi.community_engagement.noncompliance_days" in found.parameters
    ours = office.measure("medicaid_application", "msp", DECEMBER)
    assert ours.parameters == ["medicaid.application_days"]


# -- hearings -------------------------------------------------------------------------------------


def test_a_postponement_extends_a_snap_hearing_by_30_days_at_most(office: Office) -> None:
    asked = date(2026, 12, 14)
    due = asked + 60 * DAY  # February 12
    for postponed, decided in ((None, 1), (10, 10), (10, 11), (45, 30), (45, 31)):
        hearing = office.hearing("snap", asked, "upheld", due + decided * DAY)
        if postponed is not None:
            office.delay(hearing, "postponement", JAN, JAN + postponed * DAY)
    found = office.measure("snap_hearing", period=(due, due))
    assert counted(found) == (5, 0, 2, 3, 0)
    assert lines(office.fns(QUARTER), "7(e)") == [3]


def test_a_medicaid_hearing_is_excused_for_what_the_appellant_asked(office: Office) -> None:
    asked = date(2026, 12, 14)
    due = asked + 90 * DAY
    for decided in (45, 46):
        hearing = office.hearing("msp", asked, "upheld", due + decided * DAY)
        office.delay(hearing, "delay_requested", JAN, JAN + 45 * DAY)
    assert counted(office.measure("medicaid_hearing", "msp", (due, due))) == (2, 0, 1, 1, 0)


def test_a_no_show_is_counted_with_withdrawn_requests(office: Office) -> None:
    asked = date(2026, 12, 14)
    for outcome in ("no_show", "withdrawn", "dismissed"):
        office.hearing("snap", asked, outcome, date(2027, 3, 1), date(2027, 1, 19))
    assert lines(office.fns(QUARTER), "7(b)", "7(e)", "7(f)") == [0, 1, 2]
    # Our own measure still says that the no-show was settled late.
    due = asked + 60 * DAY
    assert counted(office.measure("snap_hearing", period=(due, due))) == (2, 0, 0, 2, 0)


def test_without_its_figure_a_postponed_hearing_has_no_known_limit(
    db_session: Session, owner_session: Session, figures: list[Any]
) -> None:
    most = "snap.hearing.postponement_days"
    load_parameters(owner_session, [f for f in figures if f.parameter_id != most])
    owner_session.commit()
    office = Office(db_session)
    asked = date(2026, 12, 14)
    due = asked + 60 * DAY
    hearing = office.hearing("snap", asked, "upheld", due + 5 * DAY)
    assert counted(office.measure("snap_hearing", period=(due, due))) == (1, 0, 0, 1, 0)
    office.delay(hearing, "postponement", JAN, JAN + 10 * DAY)
    assert office.measure("snap_hearing", period=(due, due)).blank == "limit_not_known"
    assert "7(e)" in blanks(office.fns(QUARTER))


# -- recording one --------------------------------------------------------------------------------


def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


@pytest.fixture
def officer(mint: Mint) -> dict[str, str]:
    return bearer(
        mint(sub="officer-0001", roles=("hearing_officer",)), **{"X-Purpose-Of-Use": "appeal"}
    )


def _filed(api: TestClient, worker: dict[str, str], said: dict[str, Any]) -> dict[str, Any]:
    long_ago = (today() - 40 * DAY).isoformat()
    return file(api, worker, said | {"application_date": long_ago})


def _at(created: dict[str, Any]) -> str:
    return f"/v1/medicaid/applications/{created['application_id']}/delays"


def _why(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["detail"][0]["type"]


def test_a_worker_records_ends_and_retracts_a_delay(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = _filed(api, worker, couple())
    url = _at(created)
    empty = api.get(url, headers=worker).json()
    assert (empty["deadline"], empty["delays"]) == ("medicaid_application", [])
    assert empty["reasons"] == [
        {"reason": r, "citation": c} for r, c in EXCUSES["medicaid_application"].items()
    ]
    began = today() - 20 * DAY
    said = {"reason": "applicant_action", "began_on": began.isoformat()}
    response = api.post(url, json=said, headers=worker)
    assert response.status_code == 201, response.text
    [delay] = response.json()["delays"]
    assert delay == {**said, "id": delay["id"], "person_id": None, "ended_on": None}

    ended = (today() - 5 * DAY).isoformat()
    done = api.post(f"{url}/{delay['id']}/end", json={"ended_on": ended}, headers=worker)
    assert done.json()["delays"] == [delay | {"ended_on": ended}]
    again = api.post(f"{url}/{delay['id']}/end", json={"ended_on": ended}, headers=worker)
    assert _why(again) == (409, "already_ended")

    bo = next(p["person_id"] for p in created["people"] if p["ref"] == "bo")
    only = said | {"reason": "physician_action", "person_id": bo}
    assert [d["person_id"] for d in api.post(url, json=only, headers=worker).json()["delays"]] == [
        None,
        bo,
    ]
    gone = api.post(f"{url}/{delay['id']}/retraction", headers=worker)
    assert [d["person_id"] for d in gone.json()["delays"]] == [bo]
    assert api.post(f"{url}/{delay['id']}/retraction", headers=worker).status_code == 404
    # Nothing is written over: both versions stay, and so does the retraction.
    history = EvidenceRepository(db_session, PersonFact).history(uuid.UUID(delay["id"]))
    assert [r.attributes["ended_on"] for r in history] == [None, ended, ended]
    assert {r.source for r in history} == {EvidenceSource.CASEWORKER}


def test_only_a_reason_the_law_names_can_be_recorded(
    api: TestClient, worker: dict[str, str], reviewed: None
) -> None:
    created = _filed(api, worker, body())
    url, day = _at(created), today() - 10 * DAY
    good = {"reason": "emergency", "began_on": day.isoformat()}
    for change, why in (
        ({"reason": "postponement"}, "reason_not_allowed"),
        ({"reason": "delay_requested"}, "reason_not_allowed"),
        ({"person_id": str(uuid.uuid4())}, "not_about_person"),
        ({"began_on": (today() - 41 * DAY).isoformat()}, "before_start"),
        ({"ended_on": day.isoformat()}, "ends_before_it_begins"),
        ({"began_on": (today() + DAY).isoformat()}, "future_date"),
        ({"ended_on": (today() + DAY).isoformat()}, "future_date"),
    ):
        assert _why(api.post(url, json=good | change, headers=worker)) == (422, why)
    # No words of anyone's own: a short staff is no reason, and there is nowhere to write it.
    for change in ({"reason": "short_staffed"}, {"note": "her doctor is on leave"}):
        assert api.post(url, json=good | change, headers=worker).status_code == 422
    assert api.get(url, headers=worker).json()["delays"] == []
    assert api.post(url, json=good, headers=worker).status_code == 201


def test_every_reason_has_a_place_and_a_citation() -> None:
    allowed = set(DeadlineDelayV1.model_json_schema()["properties"]["reason"]["enum"])
    assert allowed == {r for reasons in EXCUSES.values() for r in reasons}
    assert all("CFR" in c for reasons in EXCUSES.values() for c in reasons.values())


def test_a_snap_application_takes_no_recorded_delay(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """Whose delay it was is worked out from the notices given and the days things came."""
    application = Office(db_session).file("snap", FILED)
    for found in (application.id, uuid.uuid4()):
        url = f"/v1/medicaid/applications/{found}/delays"
        said = {"reason": "emergency", "began_on": FILED.isoformat()}
        assert api.get(url, headers=worker).status_code == 404
        assert api.post(url, json=said, headers=worker).status_code == 404


def _asked(api: TestClient, worker: dict[str, str]) -> str:
    created = _filed(api, worker, body())
    [decided] = decide(api, worker, created["application_id"])
    said = {
        "determination_id": decided["determination_id"],
        "requested_on": today().isoformat(),
        "channel": "phone",
    }
    response = api.post("/v1/hearings", json=said, headers=worker)
    assert response.status_code == 201, response.text
    return f"/v1/hearings/{response.json()['id']}"


def test_who_schedules_hearings_records_why_one_was_late(
    api: TestClient,
    worker: dict[str, str],
    officer: dict[str, str],
    mint: Mint,
    reviewed: None,
) -> None:
    hearing = _asked(api, worker)
    # Put off from one day ahead to another.
    said = {
        "reason": "delay_requested",
        "began_on": (today() + 7 * DAY).isoformat(),
        "ended_on": (today() + 21 * DAY).isoformat(),
    }
    assert api.post(f"{hearing}/delays", json=said, headers=officer).status_code == 403
    assert api.post(f"{hearing}/delays", json=said, headers=worker).status_code == 201
    shown = api.get(f"{hearing}/delays", headers=officer).json()
    assert shown["deadline"] == "medicaid_hearing"
    assert [d["reason"] for d in shown["delays"]] == ["delay_requested"]
    wrong = said | {"reason": "applicant_action"}
    assert _why(api.post(f"{hearing}/delays", json=wrong, headers=worker)) == (
        422,
        "reason_not_allowed",
    )
    assister = bearer(mint(sub="assister-0001", roles=("assister",)))
    assert api.get(f"{hearing}/delays", headers=assister).status_code == 403
    assert api.get(f"/v1/hearings/{uuid.uuid4()}/delays", headers=worker).status_code == 404
    [delay] = shown["delays"]
    path = f"{hearing}/delays/{delay['id']}"
    later = {"ended_on": (today() + 30 * DAY).isoformat()}
    assert _why(api.post(f"{path}/end", json=later, headers=worker)) == (409, "already_ended")
    assert api.post(f"{path}/retraction", headers=worker).json()["delays"] == []


def test_a_snap_household_has_one_postponement(
    api: TestClient, worker: dict[str, str], registered: None, db_session: Session
) -> None:
    """210-RICR-10-05-2 section 2.3.1(E)(1)(b); 7 CFR 273.15(c)(4)."""
    asked = today() - 20 * DAY
    office = Office(db_session)
    url = f"/v1/hearings/{office.hearing('snap', asked, None, None, today() + DAY).id}/delays"
    moved = {
        "reason": "postponement",
        "began_on": (today() + DAY).isoformat(),
        "ended_on": (today() + 11 * DAY).isoformat(),
    }
    for change, why in (
        ({"reason": "emergency"}, "reason_not_allowed"),
        ({"ended_on": None}, "new_day_needed"),
        ({"began_on": today().isoformat()}, "not_scheduled"),
    ):
        assert _why(api.post(url, json=moved | change, headers=worker)) == (422, why)
    first = api.post(url, json=moved, headers=worker)
    assert first.status_code == 201, first.text
    assert _why(api.post(url, json=moved, headers=worker)) == (409, "already_postponed")
    # Recorded in error, it can be recorded again.
    [delay] = first.json()["delays"]
    assert api.post(f"{url}/{delay['id']}/retraction", headers=worker).status_code == 200
    assert api.post(url, json=moved, headers=worker).status_code == 201
    # Nobody has recorded for when this one was set: the worker's word stands.
    unset = f"/v1/hearings/{office.hearing('snap', asked).id}/delays"
    assert api.post(unset, json=moved, headers=worker).status_code == 201


def test_a_delay_is_audited_without_its_reason(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = _filed(api, worker, body())
    said = {"reason": "physician_action", "began_on": (today() - DAY).isoformat()}
    assert api.post(_at(created), json=said, headers=worker).status_code == 201
    assert api.get(_at(created), headers=worker).status_code == 200
    who = uuid.UUID(created["people"][0]["person_id"])
    events = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.resource_type == "person_fact")
        .order_by(AuditEvent.seq.desc())
        .limit(3)
    ).all()
    assert [e.action for e in events] == [
        AuditAction.READ,
        AuditAction.READ,
        AuditAction.CREATE,
    ]
    assert all(e.subject_person_ids == [who] for e in events)
    assert "physician_action" not in str([vars(e) for e in events])


def test_a_delay_is_nothing_the_person_sent(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = _filed(api, worker, body())
    who = uuid.UUID(created["people"][0]["person_id"])
    office = Office(db_session)
    application = office.file("msp", FILED, who=who)
    day = date(2026, 12, 9)
    office.delay(application, "applicant_action", day)
    assert not RenewalReader(db_session).recorded_between([who], day, day)
    office.found(who, day)
    assert RenewalReader(db_session).recorded_between([who], day, day)
