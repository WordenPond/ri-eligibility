"""Renewing Medicaid (#45): docs/architecture/renewal.md.

A renewal is a decision on the month a period ends (42 CFR 435.916). One that takes something
away is a termination or a reduction with advance notice (42 CFR 431.211), and the period goes on
while the notice could not yet take effect."""

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.models.determinations import Determination, EligibilitySegment
from app.rules import Outcome
from app.services import medicaid_changes
from app.services.determinations import DeterminationError, DeterminationService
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
