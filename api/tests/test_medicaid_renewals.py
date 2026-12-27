"""Renewing Medicaid (#45): docs/architecture/renewal.md.

A renewal is a decision on the month a period ends (42 CFR 435.916). One that takes something
away is a termination or a reduction with advance notice (42 CFR 431.211), and the period goes on
while the notice could not yet take effect."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.determinations import Determination, EligibilitySegment
from app.models.financial import Income
from app.notices.snap import RHODE_ISLAND
from app.rules import Outcome
from app.services import medicaid_changes
from app.services.determinations import DeterminationError, DeterminationService
from app.services.evidence import EvidenceRepository, Provenance
from app.services.medicaid_renewals import RenewalReader
from tests.db_helpers import verify_all
from tests.test_msp_applications import (
    FILED,
    _raise_income,
    body,
    decide,
    file,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db
__all__ = ["registered", "reviewed", "worker"]  # fixtures, used by name

FIRST = date(2026, 11, 1)  # the month of application (tests.test_msp_applications.FILED)
RENEWAL = date(2027, 11, 1)  # the period granted ends then
NEXT = date(2028, 11, 1)
LATER = date(2027, 12, 1)  # the first month a late notice could take effect
# Monthly wages, before the SSI method's earned income exclusions, in each group with 2026 figures:
# QMB up to 125% of the poverty guideline, with Rhode Island's disregard (SLMB in the month of
# application, which QMB never covers), and nothing above QI's 168%.
QMB, FAILS = "3100.00", "9000.00"


def _wages(amount: str) -> list[dict[str, str]]:
    """Ann works. Wages, not Social Security: a 2027 month with Social Security needs January's
    increase until the 2027 poverty guidelines are on record (msp.coverage_group, #216)."""
    return [{"person": "ann", "type": "wages", "amount": amount, "frequency": "monthly"}]


def _segments(session: Session) -> list[tuple[str | None, date | None, date | None]]:
    rows = session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    return sorted((s.eligibility_group, s.period.lower, s.period.upper) for s in rows)


def _granted(api: TestClient, worker: dict[str, str], session: Session) -> str:
    """Ann's SLMB, from November 2026 until the renewal."""
    application: str = file(api, worker, body(income=_wages(QMB)))["application_id"]
    decide(api, worker, application)
    verify_all(session)
    [approved] = decide(api, worker, application)
    assert approved["values"]["msp_group"] == "slmb"
    assert _segments(session) == [("slmb", FIRST, RENEWAL)]
    return application


def _notice(api: TestClient, worker: dict[str, str], row: dict[str, Any]) -> dict[str, Any]:
    shown = api.get(
        f"/v1/determinations/{row['determination_id']}/notice?language=en", headers=worker
    )
    assert shown.status_code == 200, shown.text
    return shown.json()  # type: ignore[no-any-return]


def _give(api: TestClient, worker: dict[str, str], row: dict[str, Any]) -> dict[str, Any]:
    given = api.post(
        f"/v1/determinations/{row['determination_id']}/notice/given",
        json={"language": "en", "method": "by_mail"},
        headers=worker,
    )
    assert given.status_code == 201, given.text
    return given.json()  # type: ignore[no-any-return]


def test_a_renewal_that_passes_is_an_approval_of_the_next_period_even_in_a_better_group(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    application = _granted(api, worker, db_session)
    [renewed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert renewed["outcome"] == "pass"
    assert _notice(api, worker, renewed)["kind"] == "approval"
    assert _segments(db_session) == [
        ("qmb", RENEWAL, NEXT),
        ("slmb", FIRST, RENEWAL),
    ]


def test_a_renewal_that_fails_ends_coverage_with_the_period_and_advance_notice(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """Decided long before the period ends, the termination takes effect as it ends."""
    application = _granted(api, worker, db_session)
    _raise_income(db_session, FAILS)
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert failed["outcome"] == "fail"
    out = _notice(api, worker, failed)
    assert (out["kind"], out["waits"], out["effective_on"]) == (
        "termination",
        True,
        RENEWAL.isoformat(),
    )
    decision = next(s for s in out["sections"] if s["id"] == "decision")
    assert "no longer qualifies" in decision["passages"][0]["text"]
    assert _give(api, worker, failed)["effective_on"] == RENEWAL.isoformat()
    assert _segments(db_session) == [("slmb", FIRST, RENEWAL)]  # nothing more


def test_a_renewal_decided_too_late_keeps_coverage_until_the_notice_can_take_effect(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 431.211: when the household can't be told 15 days ahead of the period's end, the
    period goes on until the first month the notice can take effect (as if decided in late
    November 2027, so that it can take effect from January 2028)."""
    application = _granted(api, worker, db_session)
    _raise_income(db_session, FAILS)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _: LATER)
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    out = _notice(api, worker, failed)
    assert (out["kind"], out["effective_on"]) == ("termination", LATER.isoformat())
    assert _segments(db_session) == [("slmb", FIRST, RENEWAL)]  # not given yet
    _give(api, worker, failed)
    rows = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert [(s.eligibility_group, s.period.lower, s.period.upper) for s in rows] == [
        ("slmb", FIRST, LATER)
    ]
    assert str(rows[0].ended_by_determination_id) == failed["determination_id"]


def test_what_was_granted_since_starts_once_the_late_notice_allows(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lesser group granted from the month renewed (as a reduction at renewal would be) starts
    where the period renewed now ends, and nothing of it is lost."""
    application = _granted(api, worker, db_session)
    approved = db_session.scalars(
        select(Determination).where(Determination.outcome == Outcome.PASS)
    ).one()
    _raise_income(db_session, FAILS)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _: LATER)
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    DeterminationService(db_session).grant(approved, RENEWAL, date(2028, 1, 1), "qi")
    db_session.commit()
    _give(api, worker, failed)
    assert _segments(db_session) == [
        ("qi", LATER, date(2028, 1, 1)),
        ("slmb", FIRST, LATER),
    ]


def test_only_a_shorter_segment_goes_on(db_session: Session) -> None:
    """Nothing goes on that ends on or after the day, or never ends."""
    service = DeterminationService(db_session)
    row = Determination(outcome=Outcome.FAIL, draft_parameters=[])
    with pytest.raises(DeterminationError, match="only a segment"):
        service.continue_until(
            EligibilitySegment(period=Range(FIRST, RENEWAL, bounds="[)")), FIRST, ended_by=row
        )
    with pytest.raises(DeterminationError, match="only a segment"):
        service.continue_until(
            EligibilitySegment(period=Range(FIRST, None, bounds="[)")), LATER, ended_by=row
        )
    with pytest.raises(DeterminationError, match="DEMO MODE"):
        service.continue_until(
            EligibilitySegment(period=Range(FIRST, RENEWAL, bounds="[)")),
            LATER,
            ended_by=Determination(outcome=Outcome.FAIL, draft_parameters=["federal.fpl"]),
        )
    with pytest.raises(DeterminationError, match="only a decision"):
        service.continue_until(
            EligibilitySegment(period=Range(FIRST, RENEWAL, bounds="[)")),
            LATER,
            ended_by=Determination(outcome=Outcome.UNKNOWN, draft_parameters=[]),
        )


def _report_income(session: Session, amount: str) -> None:
    """Ann says her wages changed, and nothing proves it yet."""
    income = session.scalars(select(Income).where(func.upper_inf(Income.recorded_period))).one()
    said = Provenance(
        source=EvidenceSource.SELF_ATTESTED, verification_status=VerificationStatus.UNVERIFIED
    )
    EvidenceRepository(session, Income).correct(income.fact_id, said, amount=Decimal(amount))
    session.commit()


def _today(session: Session) -> date:
    now = session.scalar(select(func.now()))
    assert now is not None
    return now.astimezone(RHODE_ISLAND).date()


def test_a_renewal_that_cannot_be_decided_asks_for_the_renewal_form(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """42 CFR 435.916(a)(3)(i): what was used the last time, what is needed, and at least 30 days
    from the date of the form; the coverage goes on meanwhile."""
    application = _granted(api, worker, db_session)
    _report_income(db_session, "3300.00")
    [asked] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert asked["outcome"] == "pending_verification"
    assert asked["values"]["renewal_form_asked"] is True
    out = _notice(api, worker, asked)
    assert out["kind"] == "renewal"
    assert out["title"] == "It is time to renew your Medicaid"
    assert [s["id"] for s in out["sections"]] == ["decision", "renewal_form", "help"]
    [decision] = out["sections"][0]["passages"]
    assert ". It runs through October 2027." in decision["text"]
    on_record, needed, respond_by, how, if_not, again = out["sections"][1]["passages"]
    assert [line["label"] for line in on_record["lines"]] == ["Income we counted, a month"]
    assert needed["items"] == ["Income, and proof of it"]
    by = _today(db_session) + timedelta(days=30)
    assert f"by {by:%B} {by.day}, {by.year}. That is 30 days" in respond_by["text"]
    assert "Nobody has to come in for an interview" in how["text"]
    assert if_not["text"].startswith("If we do not get it by then, the Specified Low-Income")
    assert "within 90 days after" in again["text"]
    given = _give(api, worker, asked)
    assert given["kind"] == "renewal"
    # Recorded on a later day, it would not give the 30 days from its date.
    url = f"/v1/determinations/{asked['determination_id']}/notice/given"
    late = api.post(
        url,
        json={"language": "es", "method": "by_mail", "given_on": "2027-01-05"},
        headers=worker,
    )
    assert late.status_code == 422
    assert _segments(db_session) == [("slmb", FIRST, RENEWAL)]  # nothing changes meanwhile


def test_a_renewal_form_not_sent_in_time_ends_coverage_and_can_still_be_sent(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 435.916(a)(3)(iii): decided after the 30 days with the proof still missing, the
    renewal fails, and the coverage ends with advance notice. Sent within 90 days after it ends,
    the renewal is decided again on the same application, and the coverage goes on from the end
    of the period, with no gap."""
    application = _granted(api, worker, db_session)
    _report_income(db_session, "3300.00")
    [asked] = decide(api, worker, application, month=RENEWAL.isoformat())
    _give(api, worker, asked)
    # As if the form had been given 31 days ago.
    long_ago = _today(db_session) - timedelta(days=31)
    monkeypatch.setattr(RenewalReader, "forms_given", lambda *_: [long_ago])
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert (failed["outcome"], failed["reason_codes"]) == (
        "fail",
        ["MEDICAID-RENEWAL-NOT-ANSWERED"],
    )
    out = _notice(api, worker, failed)
    assert (out["kind"], out["effective_on"]) == ("termination", RENEWAL.isoformat())
    reasons = next(s for s in out["sections"] if s["id"] == "reasons")
    assert reasons["passages"][0]["reason_code"] == "MEDICAID-RENEWAL-NOT-ANSWERED"
    after = next(s for s in out["sections"] if s["id"] == "next")
    assert "by January 30, 2028, 90 days after" in after["passages"][0]["text"]  # Nov 1 + 90
    _give(api, worker, failed)
    assert _segments(db_session) == [("slmb", FIRST, RENEWAL)]
    # The proof comes in: decided again on the same application, with no new one.
    verify_all(db_session)
    [renewed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert renewed["outcome"] == "pass"
    assert _segments(db_session) == [("qmb", RENEWAL, NEXT), ("slmb", FIRST, RENEWAL)]


def test_another_month_left_undecided_asks_for_no_renewal_form(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """Only the month a period ends renews it: a month in the middle of it isn't a renewal."""
    application = _granted(api, worker, db_session)
    _report_income(db_session, "3300.00")
    [undecided] = decide(api, worker, application, month="2027-03-01")
    assert undecided["outcome"] == "pending_verification"
    assert "renewal_form_asked" not in undecided["values"]
    response = api.get(
        f"/v1/determinations/{undecided['determination_id']}/notice?language=en", headers=worker
    )
    assert response.status_code == 409


def _failed(
    api: TestClient, worker: dict[str, str], db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> str:
    """Ann's renewal failed because the form was not sent, and she was given the notice."""
    application = _granted(api, worker, db_session)
    _report_income(db_session, "3300.00")
    [asked] = decide(api, worker, application, month=RENEWAL.isoformat())
    _give(api, worker, asked)
    long_ago = _today(db_session) - timedelta(days=31)
    monkeypatch.setattr(RenewalReader, "forms_given", lambda *_: [long_ago])
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert failed["reason_codes"] == ["MEDICAID-RENEWAL-NOT-ANSWERED"]
    reader = RenewalReader(db_session)
    row = db_session.get(Determination, uuid.UUID(failed["determination_id"]))
    assert row is not None
    ann = row.person_id
    assert reader.ended_unanswered(uuid.UUID(application), ann, RENEWAL) is None  # not given yet
    _give(api, worker, failed)
    assert reader.ended_unanswered(uuid.UUID(application), ann, RENEWAL) == RENEWAL
    verify_all(db_session)  # the proof comes in
    return application


def _decide_again(api: TestClient, worker: dict[str, str], application: str, **how: Any) -> Any:
    url = f"/v1/msp/applications/{application}/determine"
    return api.post(url, json={"month": RENEWAL.isoformat(), **how}, headers=worker)


def test_after_the_90_days_a_renewal_is_decided_again_only_if_the_form_came_in_them(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 435.916(a)(3)(iii): the form can be sent within 90 days after the coverage ends.
    What counts is the day it was received, not the day it is decided (#45)."""
    application = _failed(api, worker, db_session, monkeypatch)
    ended = _today(db_session) - timedelta(days=400)  # long before anything on record
    monkeypatch.setattr(RenewalReader, "ended_unanswered", lambda *_: ended)
    send_by = ended + timedelta(days=90)
    refused = _decide_again(api, worker, application)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"][0]["type"] == "reconsideration_over"
    late = _decide_again(api, worker, application, received_on=str(send_by + timedelta(days=1)))
    assert late.status_code == 409
    tomorrow = _today(db_session) + timedelta(days=1)
    ahead = _decide_again(api, worker, application, received_on=str(tomorrow))
    assert ahead.status_code == 422
    in_time = _decide_again(api, worker, application, received_on=str(send_by))
    assert in_time.status_code == 201, in_time.text
    assert in_time.json()["determinations"][0]["outcome"] == "pass"


def test_without_the_day_it_came_anything_recorded_in_the_90_days_will_do(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reading that favors the person (decision of 2026-12-21): with no day given, it is
    refused only if nothing about them was recorded in the 90 days. Here what Ann reported on
    the day she applied falls in them."""
    application = _failed(api, worker, db_session, monkeypatch)
    ended = FILED - timedelta(days=85)  # the 90 days end 5 days after she applied
    assert ended + timedelta(days=90) < _today(db_session)
    monkeypatch.setattr(RenewalReader, "ended_unanswered", lambda *_: ended)
    decided = _decide_again(api, worker, application)
    assert decided.status_code == 201, decided.text
    assert decided.json()["determinations"][0]["outcome"] == "pass"


def _period(db_session: Session) -> EligibilitySegment:
    """Ann's SLMB, from November 2026 until the renewal."""
    return db_session.scalars(
        select(EligibilitySegment).where(
            func.upper_inf(EligibilitySegment.recorded_period),
            EligibilitySegment.period.contains(FIRST),
        )
    ).one()


def test_coverage_goes_on_until_the_renewal_is_decided(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 435.930(b): Medicaid goes on "until they are found to be ineligible": once its
    period is over, while nobody has decided the renewal, while it waits for the form, and while
    the notice of a failure was not given yet (#45, decision of 2026-12-21)."""
    application = _granted(api, worker, db_session)
    reader = RenewalReader(db_session)
    before, after = RENEWAL - timedelta(days=1), RENEWAL + timedelta(days=40)
    assert not reader.goes_on(_period(db_session), before)  # not over yet
    assert reader.goes_on(_period(db_session), after)  # nobody has started the renewal
    _report_income(db_session, "3300.00")
    [asked] = decide(api, worker, application, month=RENEWAL.isoformat())
    _give(api, worker, asked)
    assert reader.goes_on(_period(db_session), after)  # waiting for the form
    monkeypatch.setattr(
        RenewalReader, "forms_given", lambda *_: [_today(db_session) - timedelta(days=31)]
    )
    [failed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert failed["outcome"] == "fail"
    assert reader.goes_on(_period(db_session), after)  # the household has not been told
    _give(api, worker, failed)
    assert not reader.goes_on(_period(db_session), after)  # found ineligible, with notice


def test_coverage_granted_again_from_the_end_does_not_go_on_twice(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """A renewal that passes grants the next period from the day the last one ended."""
    application = _granted(api, worker, db_session)
    [renewed] = decide(api, worker, application, month=RENEWAL.isoformat())
    assert renewed["outcome"] == "pass"
    reader = RenewalReader(db_session)
    assert not reader.goes_on(_period(db_session), RENEWAL + timedelta(days=40))


def test_the_case_view_shows_coverage_that_goes_on(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /v1/people/{id} works it out on each read: nothing is stored."""
    _granted(api, worker, db_session)
    ann = _period(db_session).person_id
    monkeypatch.setattr(RenewalReader, "goes_on", lambda self, s, today: True)
    response = api.get(f"/v1/people/{ann}", headers=worker)
    assert response.status_code == 200, response.text
    [coverage] = response.json()["coverage"]
    assert coverage["goes_on"] is True
    assert coverage["end"] == RENEWAL.isoformat()  # what is on record does not change


def test_a_month_before_the_application_is_no_period_to_renew(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """October approved before November, the month of application, is decided: November is not
    October's renewal. Undecided, it asks for no renewal form; October's coverage doesn't go on
    past it; and a denial takes nothing away."""
    application = file(api, worker, body(income=_wages("3200.00")))["application_id"]
    october, november = date(2026, 10, 1), date(2026, 11, 1)
    verify_all(db_session)
    [retroactive] = decide(api, worker, application, month=october.isoformat())
    assert retroactive["outcome"] == "pass"
    [segment] = db_session.scalars(select(EligibilitySegment)).all()
    assert segment.period.upper == november
    assert not RenewalReader(db_session).goes_on(segment, date(2026, 11, 20))

    _report_income(db_session, "3300.00")
    [undecided] = decide(api, worker, application, month=november.isoformat())
    assert undecided["outcome"] == "pending_verification"
    assert "renewal_form_asked" not in undecided["values"]

    _report_income(db_session, "9000.00")
    verify_all(db_session)
    [denied] = decide(api, worker, application, month=november.isoformat())
    assert denied["outcome"] == "fail"
    assert _notice(api, worker, denied)["kind"] == "denial"
