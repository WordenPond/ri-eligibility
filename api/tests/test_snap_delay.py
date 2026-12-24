"""The month of application after a delay the household caused (#132):
docs/architecture/snap-clock.md."""

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.db.temporal import EvidenceSource, VerificationStatus
from app.reports.records import Late, Records
from app.services.evidence import Provenance
from app.services.snap_clock import SnapClock
from tests.test_snap_determinations import Body, Family, family, registered
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

RHODE_ISLAND = ZoneInfo("America/New_York")


def _today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def _filed(family: Family, days_ago: int, *, bills_proved: bool = True) -> date:
    """An application filed this many days ago, with all but the wages on record and proved
    (and the bills, unless not ``bills_proved``)."""
    filed = _today() - timedelta(days=days_ago)
    family.file(application_date=filed.isoformat()).complete("savings")
    proof = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=filed)
    proved = [family.money.valuations]
    if bills_proved:
        proved.append(family.money.expenses)
    else:  # the wages are proved instead
        proved.append(family.money.income)
    for repository in proved:
        for row in repository.as_of(filed):  # type: ignore[attr-defined]
            repository.correct(row.fact_id, proof)  # type: ignore[attr-defined]
    family.session.commit()
    return filed


def _input(node: Body, name: str) -> Any:
    """The value of an input anywhere in a trace."""
    for used in node.get("inputs", []):
        if used["name"] == name:
            return used["value"]
    for child in node.get("children", []):
        if (found := _input(child, name)) is not None:
            return found
    return None


def _asked(family: Family, waits_for: str = "income") -> Body:
    """Decided, still waiting for proof, and the household given the notice."""
    shown = family.determine()
    assert shown["outcome"] == "pending_verification"
    assert {f["fact"] for f in shown["facts_to_verify"]} == {waits_for}
    url = f"/v1/determinations/{shown['determination_id']}/notice/given"
    body = {"language": "en", "method": "in_person"}
    response = family.api.post(url, json=body, headers=family.worker)
    assert response.status_code == 201, response.text
    return shown


def _wages_proved(family: Family, filed: date, on: date) -> None:
    """A worker records proof of the wages that came on ``on``."""
    proof = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=on)
    for row in family.money.income.as_of(filed):
        family.money.income.correct(row.fact_id, proof)
    family.session.commit()


def _on(monkeypatch: pytest.MonkeyPatch, day: date) -> None:
    monkeypatch.setattr(SnapClock, "today", lambda self: day)


def _first_month(shown: Body) -> Any:
    return shown["values"]["initial_month_allotment"]


def test_proof_that_came_after_day_30_costs_the_month_of_application(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked on day 5, due on day 20, and the proof came on day 35: the household is approved
    from the next month, and its certification period starts then (7 CFR 273.2(h)(2)(ii),
    273.10(f))."""
    filed = _filed(family, 5)
    _asked(family)
    _wages_proved(family, filed, filed + timedelta(days=35))
    _on(monkeypatch, filed + timedelta(days=40))
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert _first_month(shown) == "0"
    assert shown["values"]["issued_with_next_month"] is False
    next_month = (filed.replace(day=1) + timedelta(days=32)).replace(day=1)
    assert shown["values"]["certification_start"] == next_month.isoformat()
    (late,) = _input(shown["trace"], "late_on_day_30")
    assert (late["fact"], late["person"]) == ("income", str(family.ids["ana"]))
    assert late["asked_on"] == _today().isoformat()
    assert late["due_on"] == (_today() + timedelta(days=15)).isoformat()
    assert late["given_on"] == (filed + timedelta(days=35)).isoformat()
    # The compliance report excuses the delay by it (#367).
    decided = Records(family.session, datetime.now(RHODE_ISLAND)).decisions[-1]
    assert decided.late == (Late("income", filed + timedelta(days=35)),)


def test_proof_that_came_by_day_30_costs_nothing_even_if_recorded_later(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recorded on day 40, but it came on day 25: the delay was the agency's."""
    filed = _filed(family, 5)
    _asked(family)
    _wages_proved(family, filed, filed + timedelta(days=25))
    _on(monkeypatch, filed + timedelta(days=40))
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert _first_month(shown) != "0"
    assert shown["values"]["certification_start"] == filed.replace(day=1).isoformat()


def test_a_request_not_due_before_day_30_is_never_the_households_delay(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked on day 20, it had until day 35 (RICR 1.3.8(B)(1)(c)(2))."""
    filed = _filed(family, 20)
    _asked(family)
    _wages_proved(family, filed, filed + timedelta(days=45))
    _on(monkeypatch, filed + timedelta(days=50))
    assert _first_month(family.determine()) != "0"


def test_decided_by_day_30_it_keeps_the_month(family: Family) -> None:
    filed = _filed(family, 5)
    _asked(family)
    _wages_proved(family, filed, _today())
    assert _first_month(family.determine()) != "0"


def test_a_bill_it_could_have_been_decided_without_is_never_the_households_delay(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It would have got something without the bills, so it could have been decided on day 30
    (RICR 1.4.2(D)(6)(b)). That it wasn't is the agency's delay."""
    filed = _filed(family, 5, bills_proved=False)
    shown = _asked(family, "expense")
    assert float(shown["values"]["monthly_allotment_without_unverified"]) > 0
    proof = Provenance(
        EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=filed + timedelta(days=35)
    )
    for row in family.money.expenses.as_of(filed):
        family.money.expenses.correct(row.fact_id, proof)
    family.session.commit()
    _on(monkeypatch, filed + timedelta(days=40))
    assert _first_month(family.determine()) != "0"
