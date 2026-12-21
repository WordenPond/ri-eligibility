"""Renewing Medicaid (#45): docs/architecture/renewal.md.

A renewal is a decision on the month a period ends (42 CFR 435.916). One that takes something
away is a termination or a reduction with advance notice (42 CFR 431.211), and the period goes on
while the notice could not yet take effect."""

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
