"""Restoring SNAP benefits lost in a past month (7 CFR 273.17; 218-RICR-20-00-1 section 1.19,
#171), through the API as its own role: docs/architecture/snap-restoration.md.

The decisions are made today, so a date worked out from today is used where a reduction's notice
period matters (as in test_snap_changes.py).
"""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.restoration import RestorationRecord
from app.rules.programs.snap.certification import add_months
from app.services.evidence import Provenance
from app.services.parameters import load_parameters
from app.services.snap_changes import month_after
from tests.db_helpers import DemoMode
from tests.figures import draft_figures, reviewed_figures
from tests.test_notice_delivery_api import _record
from tests.test_snap_determinations import FILED, Body, Family, Mint, family, registered
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

URL = "/v1/snap/applications/{application_id}/restoration"
TODAY = datetime.now(ZoneInfo("America/New_York")).date()
AFTER_NOTICE = month_after(TODAY + timedelta(days=10))


def _as_json(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


def _body(benefit_month: date, extra: dict[str, Any]) -> Body:
    return {"benefit_month": benefit_month.isoformat()} | {k: _as_json(v) for k, v in extra.items()}


def _check(family: Family, benefit_month: date, **extra: Any) -> Body:
    url = URL.format(application_id=family.application)
    response = family.api.post(url, json=_body(benefit_month, extra), headers=family.worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _check_rejected(family: Family, benefit_month: date, **extra: Any) -> Any:
    url = URL.format(application_id=family.application)
    return family.api.post(url, json=_body(benefit_month, extra), headers=family.worker)


def _lower_income(family: Family, *, amount: str, reported_on: date, valid_from: date) -> None:
    """Ana's wages are corrected to ``amount``, true from ``valid_from``, as the record now says
    she told the agency on ``reported_on``."""
    (wages,) = family.money.income.as_of(FILED)
    proof = Provenance(
        EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=reported_on
    )
    family.money.income.correct(wages.fact_id, proof, valid_from=valid_from, amount=Decimal(amount))
    family.session.commit()


def _row(family: Family, restoration_id: str) -> RestorationRecord:
    row = family.session.get(RestorationRecord, uuid.UUID(restoration_id))
    assert row is not None
    family.session.commit()
    return row


def test_benefits_lost_to_the_agencys_own_error_are_restored(family: Family) -> None:
    """Ana told the agency about lower wages before it decided, on the same day she applied,
    but the decision used the higher figure anyway: the agency's error (273.17(a)(1), (d))."""
    first = family.file().complete().determine()
    assert first["outcome"] == "pass"
    before = Decimal(first["values"]["monthly_allotment"])
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)

    shown = _check(family, FILED.replace(day=1))
    assert shown["reason"] == "agency_error"
    assert shown["restorable"] is True
    assert Decimal(shown["actual_amount"]) == before
    assert Decimal(shown["correct_amount"]) > before
    assert Decimal(shown["restored_amount"]) == Decimal(shown["correct_amount"]) - before
    assert shown["original_determination_id"] == first["determination_id"]
    assert shown["correct_determination_id"] != first["determination_id"]
    assert shown["lookback_months"] == 12

    row = _row(family, shown["restoration_id"])
    assert row.reason == "agency_error"
    assert row.application_id == uuid.UUID(family.application)
    assert row.person_id == family.ids["ana"]


def test_a_month_before_the_application_is_never_restored(family: Family) -> None:
    """An application covers its month of application and the months after it. Nobody decided
    an earlier month on it, which once read as the agency's error and restored it (#45)."""
    first = family.file().complete().determine()
    assert first["outcome"] == "pass"
    before = add_months(FILED.replace(day=1), -1)
    response = _check_rejected(family, before)
    assert response.status_code == 409, response.text
    assert response.json()["detail"][0]["type"] == "before_application"


def test_a_month_the_household_was_never_eligible_for_restores_nothing(family: Family) -> None:
    """Correcting a bill downward doesn't help a household that was already approved for the
    most it could get: there is nothing more to restore."""
    first = family.file().complete().determine()
    assert first["outcome"] == "pass"
    shown = _check(family, FILED.replace(day=1))
    assert shown["reason"] == "no_difference"
    assert shown["restorable"] is False
    assert Decimal(shown["restored_amount"]) == 0


def test_a_household_underpaid_through_its_own_fault_is_not_restored(family: Family) -> None:
    """Ana only told the agency about the lower wages well after the month in question, and
    more than the agency's 10 days before it began: her own delay (218-RICR-20-00-1 section
    1.19(D))."""
    first = family.file().complete().determine()
    before = Decimal(first["values"]["monthly_allotment"])
    reported = TODAY + timedelta(days=1)  # after the decision, which is made today
    _lower_income(family, amount="500.00", reported_on=reported, valid_from=FILED)

    shown = _check(family, FILED.replace(day=1), requested_on=(reported + timedelta(days=1)))
    assert shown["reason"] == "household_fault"
    assert shown["restorable"] is False
    assert Decimal(shown["restored_amount"]) == 0
    assert Decimal(shown["correct_amount"]) > before  # she would have gotten more


def test_a_change_the_agency_was_too_slow_to_act_on_is_restored(family: Family) -> None:
    """Ana reports lower wages, true from a later month, in writing on the 1st. The agency has
    10 days to act (7 CFR 273.12(c)(1)(i)) and never does, so the next month is underpaid too."""
    family.file().complete().determine()
    changed_from = add_months(FILED.replace(day=1), 1)  # December
    reported = changed_from  # reported the first of the month it became true
    _lower_income(family, amount="500.00", reported_on=reported, valid_from=changed_from)
    later_month = add_months(changed_from, 1)  # January: more than 10 days after the report

    shown = _check(family, later_month, requested_on=later_month)
    assert shown["reason"] == "late_on_reported_change"
    assert shown["restorable"] is True
    assert Decimal(shown["restored_amount"]) > 0


def test_benefits_lost_outside_the_lookback_are_not_restored(family: Family) -> None:
    """More than 12 months before the request: 7 CFR 273.17(a)(1)."""
    first = family.file().complete().determine()
    before = Decimal(first["values"]["monthly_allotment"])
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)
    requested_on = add_months(FILED.replace(day=1), 13)

    shown = _check(family, FILED.replace(day=1), requested_on=requested_on.isoformat())
    assert shown["reason"] == "outside_lookback"
    assert shown["restorable"] is False
    assert Decimal(shown["restored_amount"]) == 0
    assert Decimal(shown["correct_amount"]) > before  # it really was underpaid


def test_a_reversed_disqualification_is_restored_whatever_the_evidence_trail_says(
    family: Family,
) -> None:
    """Ben barred for an intentional program violation partway through the certification period,
    with the notice given so the reduction actually takes effect; later reversed by a hearing:
    restored for the month it stood, whatever was reported and when (273.17(e); section 1.19(G))."""
    low_wages = {"person": "ana", "type": "wages", "amount": "1500.00", "frequency": "monthly"}
    family.file(income=[low_wages]).complete().determine()
    family.answer(
        "snap_disqualification", {"disqualifications": ["intentional_program_violation"]}, "ben"
    )
    barred = family.determine()
    assert barred["outcome"] == "pass"  # the remaining household of three still passes
    reduced = Decimal(barred["values"]["monthly_allotment"])
    given = _record(family, barred)
    assert given.status_code == 201, given.text
    assert given.json()["effective_on"] == AFTER_NOTICE.isoformat()

    # Reversed just now: on its own, reported this late would be the household's fault, but a
    # reversed IPV disqualification is never that.
    reversed_proof = Provenance(
        EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED, reported_on=date.today()
    )
    family.answer("snap_disqualification", {"disqualifications": []}, "ben", source=reversed_proof)

    shown = _check(family, AFTER_NOTICE)
    assert shown["reason"] == "reversed_disqualification"
    assert shown["restorable"] is True
    assert shown["original_determination_id"] == barred["determination_id"]
    assert Decimal(shown["actual_amount"]) == reduced
    assert Decimal(shown["restored_amount"]) > 0


def test_checking_twice_records_two_rows(family: Family) -> None:
    family.file().complete().determine()
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)
    first = _check(family, FILED.replace(day=1))
    second = _check(family, FILED.replace(day=1))
    assert first["restoration_id"] != second["restoration_id"]
    count = family.session.scalar(
        select(func.count())
        .select_from(RestorationRecord)
        .where(RestorationRecord.application_id == uuid.UUID(family.application))
    )
    family.session.commit()
    assert count == 2


# -- DEMO MODE (#136) -------------------------------------------------------------------------


def test_a_check_made_with_unreviewed_figures_is_refused_outside_demo_mode(
    api: TestClient, db_session: Session, mint: Mint, owner_session: Session, registered: None
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    family = Family(api, db_session, mint).file().complete()
    response = _check_rejected(family, FILED.replace(day=1))
    assert response.status_code == 409
    assert response.json()["detail"][0]["type"] == "parameters_not_reviewed"


def test_demo_mode_checks_with_them_and_restores_nothing_for_real(
    api: TestClient,
    db_session: Session,
    owner_session: Session,
    mint: Mint,
    registered: None,
    demo_mode: DemoMode,
) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()
    demo_mode(True)
    family = Family(api, db_session, mint).file().complete()
    first = family.determine()
    assert first["demo"] is True
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)

    shown = _check(family, FILED.replace(day=1))
    assert shown["demo"] is True
    assert shown["reason"] == "agency_error"
    assert shown["restorable"] is True  # worked out, but never real
    row = _row(family, shown["restoration_id"])
    assert row.demo is True

    notice = _notice(family, shown["restoration_id"])
    assert any("DEMO MODE" in d for d in notice["disclaimers"])

    # Once a person has reviewed them, a check is real. The earlier one never becomes so.
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()
    demo_mode(False)
    real = _check(family, FILED.replace(day=1))
    assert real["demo"] is False


def test_the_benefit_month_must_be_the_first_of_a_month(family: Family) -> None:
    family.file().complete().determine()
    response = _check_rejected(family, FILED)
    assert response.status_code == 422


def test_checking_an_unknown_application_is_404(family: Family) -> None:
    url = URL.format(application_id=uuid.uuid4())
    response = family.api.post(
        url, json={"benefit_month": FILED.replace(day=1).isoformat()}, headers=family.worker
    )
    assert response.status_code == 404


# -- the notice ------------------------------------------------------------------------------


def _notice(family: Family, restoration_id: str, language: str = "en") -> Body:
    url = (
        f"/v1/snap/applications/{family.application}/restoration/{restoration_id}/notice"
        f"?language={language}"
    )
    response = family.api.get(url, headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_the_notice_of_a_restored_month_names_the_amount(family: Family) -> None:
    family.file().complete().determine()
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)
    shown = _check(family, FILED.replace(day=1))
    notice = _notice(family, shown["restoration_id"])
    assert notice["title"] == "We are restoring SNAP benefits you lost"
    body = " ".join(p["text"] for s in notice["sections"] for p in s["passages"])
    assert "restoring" in body.lower()
    sources = [src for s in notice["sections"] for p in s["passages"] for src in p["sources"]]
    assert any("273.17" in src["source"] for src in sources)


def test_the_notice_in_spanish_says_the_same_thing(family: Family) -> None:
    family.file().complete().determine()
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)
    shown = _check(family, FILED.replace(day=1))
    notice = _notice(family, shown["restoration_id"], "es")
    assert notice["title"] == "Le vamos a restituir beneficios de SNAP que perdió"


def test_the_notice_of_a_not_restored_month_says_why_not(family: Family) -> None:
    family.file().complete().determine()
    reported = TODAY + timedelta(days=1)  # after the decision, which is made today
    _lower_income(family, amount="500.00", reported_on=reported, valid_from=FILED)
    shown = _check(family, FILED.replace(day=1), requested_on=(reported + timedelta(days=1)))
    assert shown["reason"] == "household_fault"
    notice = _notice(family, shown["restoration_id"])
    assert notice["title"] == "We checked a past month of your SNAP benefits"
    body = " ".join(p["text"] for s in notice["sections"] for p in s["passages"])
    assert "nothing to restore" in body.lower()


def test_the_notice_of_an_unknown_check_is_404(family: Family) -> None:
    family.file().complete().determine()
    url = (
        f"/v1/snap/applications/{family.application}/restoration/{uuid.uuid4()}/notice?language=en"
    )
    response = family.api.get(url, headers=family.worker)
    assert response.status_code == 404


# -- the record is insert-only -----------------------------------------------------------------


def test_a_restoration_row_is_immutable(family: Family, owner_session: Session) -> None:
    family.file().complete().determine()
    _lower_income(family, amount="500.00", reported_on=FILED, valid_from=FILED)
    _check(family, FILED.replace(day=1))
    for statement in (
        "UPDATE restoration SET restorable = false",
        "DELETE FROM restoration",
    ):
        with pytest.raises(DBAPIError, match="rows are immutable"):
            owner_session.execute(text(statement))
        owner_session.rollback()
    # The API role has no UPDATE or DELETE right at all.
    with pytest.raises(DBAPIError, match="permission denied"):
        family.session.execute(text("UPDATE restoration SET restorable = false"))
    family.session.rollback()
