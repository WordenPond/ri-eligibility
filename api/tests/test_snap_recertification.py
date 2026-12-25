"""SNAP recertification (7 CFR 273.14; 218-RICR-20-00-1 section 1.7; #45): an application filed
before the household's certification period ends is decided for the month after that period,
which is not an initial month, and the new period starts then.
docs/architecture/snap-recertification.md
"""

import uuid
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

import pytest
from httpx import Response
from sqlalchemy import func, select

from app.models.determinations import Determination, EligibilitySegment
from app.models.notices import NoticeDelivery
from app.notices import Language, snap_expiration
from app.notices.snap import RHODE_ISLAND
from app.notices.snap_expiration import window
from app.params import ParameterSet
from app.services import notices
from app.services.cases import CaseService
from app.services.snap_clock import SnapClock
from app.services.snap_determinations import SnapDeterminationService
from tests.figures import reviewed_figures
from tests.test_notice_delivery_api import _given, _record
from tests.test_snap_changes import _refused
from tests.test_snap_clock import _today
from tests.test_snap_delay import _asked, _input, _on, _wages_proved
from tests.test_snap_determinations import (
    URL,
    Body,
    Family,
    _again,
    _prove_income,
    _urgent,
    family,
    registered,
    reviewed,
)
from tests.test_snap_notice_api import _notice, _says, _section

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

AGAIN = date(2026, 12, 2)  # Ana applies again while certified until October 31, 2027
ENDS = date(2027, 10, 31)
NEW = date(2027, 11, 1)


def _recertifying(family: Family) -> str:
    """The household is approved from November 2026, then applies again on December 2."""
    first = family.file().complete().determine()
    assert (first["outcome"], first["values"]["certification_end"]) == ("pass", ENDS.isoformat())
    _again(family, AGAIN)
    _prove_income(family, AGAIN)
    return str(first["application_id"])


def _segments(family: Family) -> set[tuple[str, date, date | None]]:
    """Ana's eligibility as recorded now: by which application, from when, until when."""
    people = CaseService(family.session).people.records_of(family.ids["ana"])
    rows = family.session.execute(
        select(Determination.application_id, EligibilitySegment.period)
        .join(Determination, Determination.id == EligibilitySegment.determination_id)
        .where(
            EligibilitySegment.person_id.in_(people),
            func.upper_inf(EligibilitySegment.recorded_period),
        )
    )
    found = {(str(app), period.lower, period.upper) for app, period in rows}
    family.session.commit()
    return found


def test_a_recertification_is_decided_for_the_month_after_the_period_in_full(
    family: Family,
) -> None:
    """RICR 1.7(A)(1)(b)(2): filed before the period ends and eligible for the first month after
    it, that month is not an initial month, so it is not prorated. RICR 1.7(B): it is decided on
    the circumstances expected then, and the new period starts with it."""
    first = _recertifying(family)
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert shown["dates"]["benefit_month"] == NEW.isoformat()
    values = shown["values"]
    assert (values["certification_start"], values["certification_end"]) == (
        NEW.isoformat(),
        "2028-10-31",
    )
    assert "initial_month_allotment" not in values  # not an initial month: nothing prorated
    assert "expedited" not in values  # 273.14(f)
    # The first period is kept as it was; the new one starts when it ends, with no gap.
    found = _segments(family)
    assert any(app == first and upper == NEW for app, _, upper in found)
    assert (family.application, NEW, date(2028, 11, 1)) in found
    case = CaseService(family.session).of_application(
        uuid.UUID(family.application), family.ids["ana"]
    )
    assert case is not None and case.renewal_due_date == date(2028, 10, 31)


def test_a_month_before_the_new_period_is_not_for_a_recertification(family: Family) -> None:
    """The months before it are the period it renews: decided on the application before."""
    _recertifying(family)
    assert _refused(family, date(2026, 12, 1)) == "before_new_period"
    assert _refused(family, date(2027, 10, 1)) == "before_new_period"


def test_its_notice_says_the_benefits_go_on_without_a_break(family: Family) -> None:
    """273.14(d)(2): approved by the end of the period, the household takes part the month
    after. No word of a prorated first month."""
    _recertifying(family)
    shown = family.determine()
    out = _notice(family, shown)
    decision = _section(out, "decision")[0]["text"]
    assert "approved your household again" in decision
    assert "December 2, 2026" in decision and "October 31, 2027" in decision
    benefits = _section(out, "benefits")
    lines = [line["label"] for passage in benefits for line in passage["lines"]]
    assert lines == ["Each month from November 2027 to October 2028"]
    assert not any("applied on" in passage["text"] for passage in benefits)  # nothing prorated


def test_an_application_filed_after_the_period_is_an_application_of_its_own(
    family: Family,
) -> None:
    """RICR 1.7(A)(2): no grace period. Someone else's period is no recertification either."""
    family.file().complete().determine()
    family.file(application_date=AGAIN.isoformat())  # records of other people: not recognized
    response = family.api.post(f"{URL}/{family.application}/determine", headers=family.worker)
    shown: Body = response.json()
    assert shown["dates"]["benefit_month"] == "2026-12-01"


# -- the notice that the certification period ends -------------------------------------------


def _expiration(family: Family, language: str = "en") -> Response:
    url = f"{URL}/{family.application}/expiration-notice"
    return family.api.get(url, params={"language": language}, headers=family.worker)


def _give_expiration(family: Family, **extra: Any) -> Response:
    url = f"{URL}/{family.application}/expiration-notice/given"
    body = {"language": "en", "method": "by_mail", **extra}
    return family.api.post(url, json=body, headers=family.worker)


def _expirations_given(family: Family) -> list[Body]:
    url = f"{URL}/{family.application}/expiration-notice/given"
    response = family.api.get(url, headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _problem(response: Response) -> str:
    return str(response.json()["detail"][0]["type"])


@pytest.fixture
def open_window(monkeypatch: pytest.MonkeyPatch) -> date:
    """As if the period ended at the end of next month: its notice can be given today."""
    today = datetime.now(RHODE_ISLAND).date()
    monkeypatch.setattr(notices, "window", lambda *_, **__: (today.replace(day=1), today))
    return today


def test_the_window_is_the_next_to_last_month() -> None:
    """273.14(b)(1)(i): before the first day of the last month, not before the first day of the
    next-to-the-last month."""
    params = ParameterSet(reviewed_figures())
    assert window(params, ENDS, ENDS) == (date(2027, 9, 1), date(2027, 9, 30))
    assert window(params, date(2028, 2, 29), ENDS) == (date(2028, 1, 1), date(2028, 1, 31))


def test_an_esap_window_opens_no_earlier_than_sixty_days_before_the_end() -> None:
    """RICR 1.24.9(A): sixty days before the end, and still in 273.14(b)(1)(i)'s window: a notice
    counts as in time only where both allow it."""
    params = ParameterSet(reviewed_figures())
    assert window(params, ENDS, ENDS, esap=True) == (date(2027, 9, 1), date(2027, 9, 30))
    jan = date(2028, 1, 31)  # sixty days before is December 2
    assert window(params, jan, ENDS, esap=True) == (date(2027, 12, 2), date(2027, 12, 31))
    assert window(params, jan, ENDS) == (date(2027, 12, 1), date(2027, 12, 31))
    leap = date(2028, 2, 29)  # sixty days before is December 31: January 1 is later
    assert window(params, leap, ENDS, esap=True) == (date(2028, 1, 1), date(2028, 1, 31))


def test_an_esap_household_gets_the_combined_notice_and_renewal_form(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RICR 1.7(C)(4), 1.24.9(A): the renewal form, the benefits ending without it, no interview
    unless one of 1.24.4(A)'s reasons applies, and changes reported meanwhile (1.24.7)."""
    family.file().complete().determine()
    monkeypatch.setattr(snap_expiration, "esap", lambda _: True)
    response = _expiration(family)
    assert response.status_code == 200, response.text
    out = response.json()
    assert out["kind"] == "expiration"
    assert out["title"] == "Your SNAP benefits end soon. Fill in the renewal form to keep them."
    assert [s["id"] for s in out["sections"]] == [
        "expiration",
        "expiration_how",
        "expiration_interview",
        "expiration_changes",
        "hearing",
        "help",
    ]
    said = " ".join(p["text"] for s in out["sections"] for p in s["passages"])
    assert "unless you send back the renewal form" in said
    assert "send it back to us by October 15, 2027" in said
    assert "You do not need an interview this time" in said
    assert "If you miss the interview" not in said
    assert "within 10 days of learning of them" in said


def test_an_esap_notice_is_not_given_before_its_sixty_days(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its window is passed on: given before it opens, the notice is refused."""
    family.file().complete().determine()
    asked: list[bool] = []

    def spy(params: ParameterSet, end: date, on: date, *, esap: bool = False) -> Any:
        asked.append(esap)
        return window(params, end, on, esap=esap)

    monkeypatch.setattr(notices, "esap", lambda _: True)
    monkeypatch.setattr(notices, "window", spy)
    response = _give_expiration(family)
    assert response.status_code == 422, response.text
    assert asked == [True]


def test_the_notice_says_everything_273_14_asks(family: Family) -> None:
    """273.14(b)(1)(ii)(A)-(J): when the period ends, by when to apply to keep the benefits, what
    follows from applying late, the form, how and where to apply, the hearing, SSI households, the
    interview and the proof."""
    family.file().complete().determine()
    response = _expiration(family)
    assert response.status_code == 200, response.text
    out = response.json()
    assert (out["kind"], out["effective_on"], out["waits"]) == ("expiration", None, False)
    assert out["dated"] == datetime.now(RHODE_ISLAND).date().isoformat()
    assert [s["id"] for s in out["sections"]] == [
        "expiration",
        "expiration_how",
        "expiration_interview",
        "hearing",
        "help",
    ]
    said = " ".join(p["text"] for s in out["sections"] for p in s["passages"])
    assert "ends on October 31, 2027" in said  # (A)
    assert "Apply again by October 15, 2027" in said  # (B)
    assert "it is a new application" in said  # (C)
    assert "your name, your address and your signature" in said  # (D)
    assert "1 Example Way, Providence" in said  # (E), (F)
    assert "fair hearing" in said  # (G)
    assert "Social Security office" in said  # (H)
    assert "If you miss the interview" in said and "proof" in said  # (I), (J)
    cited = {c["source"] for s in out["sections"] for p in s["passages"] for c in p["sources"]}
    assert "(b)(1)(ii)(A)" in " ".join(cited)
    spanish = _expiration(family, "es").json()
    assert "31 de octubre de 2027" in " ".join(
        p["text"] for p in spanish["sections"][0]["passages"]
    )


def test_it_is_given_only_in_the_next_to_last_month(family: Family) -> None:
    """Today is long before September 2027, when this household's notice is due."""
    family.file().complete().determine()
    response = _give_expiration(family)
    assert response.status_code == 422, response.text
    assert (
        "from September 1, 2027 through September 30, 2027" in response.json()["detail"][0]["msg"]
    )
    future = (datetime.now(RHODE_ISLAND).date() + timedelta(days=1)).isoformat()
    assert _give_expiration(family, given_on=future).status_code == 422
    assert _expirations_given(family) == []


def test_given_in_time_it_is_recorded_apart_from_the_decisions_own_notice(
    family: Family, open_window: date
) -> None:
    shown = family.file().complete().determine()
    response = _give_expiration(family)
    assert response.status_code == 201, response.text
    given = response.json()
    assert (given["kind"], given["given_on"]) == ("expiration", open_window.isoformat())
    assert [g["kind"] for g in _expirations_given(family)] == ["expiration"]
    # The approval's own notice still has to be given: this was not it.
    assert _given(family, shown) == []
    assert _record(family, shown).status_code == 201


def test_without_a_period_there_is_nothing_to_end(family: Family) -> None:
    family.file()
    assert _problem(_expiration(family)) == "not_certified"
    response = family.api.get(
        f"{URL}/{uuid.uuid4()}/expiration-notice", params={"language": "en"}, headers=family.worker
    )
    assert response.status_code == 404


def test_a_household_certified_for_a_month_or_two_was_told_with_its_approval(
    family: Family,
) -> None:
    """273.14(b)(1)(i): it gets the notice of expiration at the time of certification."""
    _urgent(family)
    shown = family.determine()  # expedited, before the proof: November only
    assert shown["values"]["certification_months"] == 1
    service = notices.NoticeService(family.session)
    with pytest.raises(notices.NoNoticeError) as during:
        service.expiration(uuid.UUID(family.application), Language.EN, date(2026, 11, 20))
    assert during.value.code == "given_with_approval"
    family.session.rollback()
    assert _problem(_expiration(family)) == "not_certified"  # and it is over now


# -- the renewals queue ------------------------------------------------------------------------


def _renewals(family: Family) -> list[Body]:
    response = family.api.get("/v1/tasks", headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()["renewals"]  # type: ignore[no-any-return]


def test_a_snap_period_shows_once_its_notice_of_expiration_can_be_given(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """From the first day of the next-to-last month (273.14(b)(1)(i)), with the day the notice
    was given once it was."""
    family.file().complete().determine()
    assert _renewals(family) == []  # real today: the period ends in October 2027
    monkeypatch.setattr(SnapClock, "today", lambda self: date(2027, 8, 31))
    assert _renewals(family) == []  # its window opens in September
    monkeypatch.setattr(SnapClock, "today", lambda self: date(2027, 9, 1))
    [renewal] = _renewals(family)
    assert (renewal["kind"], renewal["program"]) == ("snap", "snap")
    assert (renewal["renewal_due_date"], renewal["application_id"]) == (
        ENDS.isoformat(),
        family.application,
    )
    assert renewal["expiration_notice_given_on"] is None
    today = datetime.now(RHODE_ISLAND).date()
    monkeypatch.setattr(notices, "window", lambda *_, **__: (today.replace(day=1), today))
    assert _give_expiration(family).status_code == 201
    [renewal] = _renewals(family)
    assert renewal["expiration_notice_given_on"] == today.isoformat()


def test_a_snap_period_is_renewed_only_while_it_lasts(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the applicant's case view, and not once it is over: then the household files a new
    application (218-RICR-20-00-1 section 1.7(A)(2))."""
    family.file().complete().determine()

    def shown(person: uuid.UUID) -> Any:
        case = family.api.get(f"/v1/people/{person}", headers=family.worker)
        return case.json()["renewals"]

    assert shown(family.ids["ana"]) == [
        {"program": "snap", "last_day": ENDS.isoformat(), "application_id": family.application}
    ]
    assert all(shown(p) == [] for name, p in family.ids.items() if name != "ana")
    monkeypatch.setattr(SnapClock, "today", lambda self: ENDS)
    assert len(_renewals(family)) == 1
    monkeypatch.setattr(SnapClock, "today", lambda self: NEW)
    assert _renewals(family) == []


def _asked_again(family: Family) -> Body:
    """Ana is approved until October 31, 2027, applies again on December 2, and is asked in
    writing today for proof of her wages."""
    first = family.file().complete().determine()
    assert first["values"]["certification_end"] == ENDS.isoformat()
    _again(family, AGAIN)
    return _asked(family)


def test_proof_given_after_the_period_pays_its_first_month_from_that_day(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """7 CFR 273.14(e)(2); RICR 1.7(D)(3)(c): applied in time, asked in writing, and the proof
    came on November 10, after the period ended: November is paid from that day (#45)."""
    _asked_again(family)
    came = ENDS + timedelta(days=10)
    _wages_proved(family, AGAIN, came)
    _on(monkeypatch, came + timedelta(days=2))
    shown = family.determine()
    assert shown["outcome"] == "pass"
    values = shown["values"]
    assert values["certification_start"] == NEW.isoformat()  # the period is not moved
    monthly = Decimal(values["monthly_allotment"])
    share = (monthly * 21 / 30).quantize(Decimal(1), rounding=ROUND_DOWN)  # November 10 to 30
    assert Decimal(values["initial_month_allotment"]) == share
    (late,) = _input(shown["trace"], "late_after_period")
    assert (late["fact"], late["given_on"]) == ("income", came.isoformat())
    assert late["asked_on"] == _today().isoformat()
    said = _notice(family, shown)
    assert "They start again from November 10, 2027" in _says(said, "decision")
    assert "what we asked you to do was not done until" in _says(said, "benefits")


def test_proof_given_by_the_end_of_the_period_keeps_the_first_month_whole(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RICR 1.7(D)(3)(b): what was asked for came before the period ended, even if it was
    recorded after: a full month."""
    _asked_again(family)
    _wages_proved(family, AGAIN, ENDS - timedelta(days=5))
    _on(monkeypatch, ENDS + timedelta(days=12))
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert "initial_month_allotment" not in shown["values"]
    assert _input(shown["trace"], "late_after_period") is None


def test_without_a_request_in_writing_the_delay_is_the_agencys(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """273.14(e)(1): never asked in writing, the household did not cause the delay, so the
    first month is paid in full however late the proof came."""
    first = family.file().complete().determine()
    assert first["outcome"] == "pass"
    _again(family, AGAIN)
    assert family.determine()["outcome"] == "pending_verification"  # nobody told the household
    _wages_proved(family, AGAIN, ENDS + timedelta(days=10))
    _on(monkeypatch, ENDS + timedelta(days=12))
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert "initial_month_allotment" not in shown["values"]


def _ended_before(
    family: Family, monkeypatch: pytest.MonkeyPatch, days: int = 3, again: date = AGAIN
) -> tuple[str, date]:
    """Ana's household was certified for twelve months by its first application, and applies
    again on ``again``. As if that period had ended ``days`` before: SNAP's rules start in
    October 2026, so no real period has ended yet."""
    first = family.file().complete().determine()
    assert first["values"]["certification_months"] == 12
    end = again - timedelta(days=days)

    def periods(
        self: SnapDeterminationService, application: Any, known_at: Any, day: date
    ) -> list[tuple[uuid.UUID, date, bool]]:
        if day <= end and day < application.application_date:  # in the period on that day
            return [(uuid.UUID(first["application_id"]), end, False)]
        return []

    monkeypatch.setattr(SnapDeterminationService, "_periods", periods)
    _again(family, again)
    _prove_income(family, again)
    return str(first["determination_id"]), end


def test_filed_late_without_the_notice_of_expiration_the_month_is_paid_in_full(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """7 CFR 273.14(e)(3); RICR 1.7(D)(3)(d): filed after the period ended, it is an initial
    application (RICR 1.7(A)(2)), but the household was never given the notice of expiration,
    so the delay was the agency's and it is paid back to the day its new period should have
    begun: all of December, not from December 2 (#45)."""
    _, end = _ended_before(family, monkeypatch)
    shown = family.determine()
    assert shown["outcome"] == "pass"
    values = shown["values"]
    assert "recertified" not in values and shown["dates"]["benefit_month"] == "2026-12-01"
    assert values["initial_month_allotment"] == values["monthly_allotment"]
    assert _input(shown["trace"], "restored_from") == (end + timedelta(days=1)).isoformat()
    said = _says(_notice(family, shown), "benefits")
    assert "We did not give you the notice that it was ending in time" in said


def test_filed_late_after_the_notice_of_expiration_it_is_prorated(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Told in the notice's window, the household's late filing is its own: prorated from the
    day it applied (RICR 1.7(A)(2))."""
    decision, end = _ended_before(family, monkeypatch)
    first, _ = window(ParameterSet(reviewed_figures()), end, end)
    row = family.session.get(Determination, uuid.UUID(decision))
    assert row is not None
    family.session.add(
        NoticeDelivery(
            determination_id=row.id,
            person_id=row.person_id,
            other_person_ids=list(row.other_person_ids),
            language="en",
            wording_version=1,
            kind="expiration",
            method="by_mail",
            given_on=first,
            effective_on=None,
            created_by="test",
        )
    )
    family.session.commit()
    shown = family.determine()
    assert shown["outcome"] == "pass"
    assert Decimal(shown["values"]["initial_month_allotment"]) < Decimal(
        shown["values"]["monthly_allotment"]
    )
    assert _input(shown["trace"], "restored_from") is None


def test_filed_more_than_30_days_late_it_is_prorated(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """273.14(e)(3) is for an application filed within 30 days after the period ended."""
    _ended_before(family, monkeypatch, days=31)
    shown = family.determine()
    assert _input(shown["trace"], "restored_from") is None


def test_filed_late_without_the_notice_a_month_before_it_is_restored(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A period ending January 31 and a filing on March 2, within the 30 days, without the notice
    of expiration: the new period should have begun a month before the month of application.
    That month is paid in full, the notice says the month before is owed too, and a restoration
    restores that month as the agency's error, while the one before it stays outside the
    application (7 CFR 273.14(e)(3); RICR 1.7(D)(3)(d); #45). Here, as if Ana's household's
    period had ended October 31, 2026 and she applied on December 2: an application can't be
    dated ahead of today, and SNAP's rules start in October 2026."""
    assert family.file().complete().determine()["outcome"] == "pass"
    monkeypatch.setattr(SnapDeterminationService, "_periods", lambda *_: [])
    monkeypatch.setattr(SnapDeterminationService, "restored_from", lambda *_: date(2026, 11, 1))
    _again(family, AGAIN)
    _prove_income(family, AGAIN)
    shown = family.determine()
    assert shown["outcome"] == "pass" and shown["dates"]["benefit_month"] == "2026-12-01"
    values = shown["values"]
    assert values["initial_month_allotment"] == values["monthly_allotment"]
    said = _says(_notice(family, shown), "benefits")
    assert "should have begun in November 2026, so we also owe you the benefits" in said

    url = f"/v1/snap/applications/{family.application}/restoration"
    restored = family.api.post(url, json={"benefit_month": "2026-11-01"}, headers=family.worker)
    assert restored.status_code == 201, restored.text
    body = restored.json()
    assert body["reason"] == "agency_error" and body["restorable"] is True
    assert Decimal(body["correct_amount"]) == Decimal(values["monthly_allotment"])
    earlier = family.api.post(url, json={"benefit_month": "2026-10-01"}, headers=family.worker)
    assert earlier.status_code == 409, earlier.text
    assert earlier.json()["detail"][0]["type"] == "before_application"
