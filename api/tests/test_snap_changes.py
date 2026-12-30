"""What a later decision on a SNAP application changes, and from when (#131, #157): nothing is
reduced or ended before the household was told in time, through the API as its own role. What the
notices say is tested in test_notices.py.

The decisions are made today, so every date here is worked out from today.
"""

import itertools
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.determinations import Determination, EligibilitySegment
from app.models.hearings import HearingChannel
from app.models.notices import NoticeDelivery
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.rules.programs.snap.certification import add_months
from app.services import snap_changes
from app.services.determinations import DeterminationError, DeterminationService
from app.services.hearings import HearingService
from app.services.parameters import load_parameters
from app.services.snap_changes import SnapChanges, month_after
from tests.clock import after_notice, next_month, today
from tests.db_helpers import DemoMode
from tests.figures import as_draft, draft_figures, reviewed_figures
from tests.test_determinations import _determine, _limit, _registry
from tests.test_notice_delivery_api import _given, _record
from tests.test_snap_determinations import (
    FILED,
    PROVED,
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
from tests.test_snap_notice_api import _earns, _load, _notice, _section, _values, _why_none

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

END = date(2027, 11, 1)  # the day after the certification period of an application of FILED
Period = tuple[str, date, date, str]


# Worked out when a test runs, not when it is loaded: a run may go past midnight.
def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def next_month() -> date:
    return month_after(today())


def after_notice() -> date:
    return month_after(today() + timedelta(days=10))


def _id(shown: Body) -> uuid.UUID:
    return uuid.UUID(shown["determination_id"])


def _periods(family: Family, **decisions: Body) -> set[Period]:
    """Who is eligible for what time as recorded now, and by which of ``decisions``."""
    people = {i: ref for ref, i in family.ids.items()}
    names = {_id(shown): name for name, shown in decisions.items()}
    rows = family.session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    family.session.commit()
    return {
        (people[r.person_id], r.period.lower, r.period.upper, names[r.determination_id])  # type: ignore[arg-type]
        for r in rows
    }


def _everyone(family: Family, start: date, end: date, decision: str) -> set[Period]:
    return {(ref, start, end, decision) for ref in family.ids}


def _bar(family: Family, ref: str) -> None:
    """A disqualification of this person was verified."""
    family.answer(
        "snap_disqualification", {"disqualifications": ["intentional_program_violation"]}, ref
    )


# -- nothing gets worse without notice -----------------------------------------------------------


def test_benefits_go_on_until_the_household_was_told_that_they_end(family: Family) -> None:
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    assert ended["outcome"] == "fail"
    granted = _everyone(family, FILED, END, "first")
    assert _periods(family, first=first) == granted  # the decision alone ends nothing

    notice = _notice(family, ended)
    assert (notice["kind"], notice["effective_on"]) == ("termination", after_notice().isoformat())
    assert _values(_section(notice, "benefits")[0]) == ["$668"]
    assert _periods(family, first=first) == granted  # nor does reading the notice

    given = _record(family, ended)
    assert given.status_code == 201, given.text
    assert given.json()["kind"] == "termination"
    assert given.json()["effective_on"] == after_notice().isoformat()
    assert _periods(family, first=first) == _everyone(family, FILED, after_notice(), "first")


def test_a_period_cut_short_is_not_to_be_renewed(family: Family) -> None:
    """The case keeps the date its period was to end (#48): what is on record now decides."""

    def renewals() -> Any:
        case = family.api.get(f"/v1/people/{family.ids['ana']}", headers=family.worker)
        return case.json()["renewals"]

    family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    assert len(renewals()) == 1  # nobody was told, so it goes on
    assert _record(family, ended).status_code == 201
    assert renewals() == []


def test_a_timely_hearing_request_keeps_the_termination_from_taking_effect(
    family: Family,
) -> None:
    """7 CFR 273.15(k): benefits continue past the notice if a hearing is asked for within the
    notice period. Recording the notice as given still succeeds, but take_effect does nothing for
    that person while the hearing is pending (#47); other members a hearing wasn't asked for are
    unaffected and are still ended on schedule."""
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()

    row = family.session.get(Determination, _id(ended))
    assert row is not None
    HearingService(family.session).request(
        row,
        person_id=family.ids["ana"],
        requested_on=today(),
        channel=HearingChannel.IN_PERSON,
        reason="disagree with the income used",
    )
    family.session.commit()

    given = _record(family, ended)
    assert given.status_code == 201, given.text  # the notice is still recorded as given
    assert _periods(family, first=first) == {
        ("ana", FILED, END, "first"),  # Ana's hearing is pending: nothing taken away from her yet
        *((ref, FILED, after_notice(), "first") for ref in family.ids if ref != "ana"),
    }


def test_a_smaller_amount_starts_on_the_day_the_notice_names(family: Family) -> None:
    first = family.file().complete().determine()
    _earns(family, "3400.00")
    second = family.determine()
    assert second["outcome"] == "pass"
    assert _periods(family, first=first) == _everyone(family, FILED, END, "first")
    assert _notice(family, second)["kind"] == "reduction"
    assert _record(family, second).status_code == 201
    assert _periods(family, first=first, second=second) == (
        _everyone(family, FILED, after_notice(), "first")
        | _everyone(family, after_notice(), END, "second")
    )


def test_someone_left_out_stays_eligible_until_then_and_no_longer(family: Family) -> None:
    """The case of #157."""
    family.file().complete()
    _earns(family, "2600.00")
    first = family.determine()
    _bar(family, "ben")
    second = family.determine()
    assert str(family.ids["ben"]) in second["values"]["ineligible_members"]
    assert _notice(family, second)["kind"] == "reduction"
    assert ("ben", FILED, END, "first") in _periods(family, first=first)
    _record(family, second)
    periods = _periods(family, first=first, second=second)
    assert {p for p in periods if p[0] == "ben"} == {("ben", FILED, after_notice(), "first")}
    assert {p for p in periods if p[0] == "ana"} == {
        ("ana", FILED, after_notice(), "first"),
        ("ana", after_notice(), END, "second"),
    }
    cut = family.session.scalars(
        select(EligibilitySegment).where(
            EligibilitySegment.person_id == family.ids["ben"],
            func.upper_inf(EligibilitySegment.recorded_period),
        )
    ).one()
    assert cut.ended_by_determination_id == _id(second)


def test_what_was_on_record_before_stays_on_record(family: Family) -> None:
    family.file().complete().determine()
    before = family.session.scalars(select(func.now())).one()
    family.session.commit()
    _earns(family, "9000.00")
    _record(family, family.determine())
    service = DeterminationService(family.session)
    (then,) = service.segments(family.ids["ana"], Program.SNAP, as_of=before)
    (now,) = service.segments(family.ids["ana"], Program.SNAP)
    assert (then.period.upper, now.period.upper) == (END, after_notice())


def test_telling_the_household_twice_changes_nothing_more(family: Family) -> None:
    family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    _record(family, ended)
    count = select(func.count()).select_from(EligibilitySegment)
    rows = family.session.scalar(count)
    family.session.commit()
    assert _record(family, ended, "by_mail", "es").status_code == 201
    assert family.session.scalar(count) == rows
    assert [d["effective_on"] for d in _given(family, ended)] == [after_notice().isoformat()] * 2


# -- in time -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("decided", "effective"),
    [
        ("2026-12-20", "2027-01-01"),  # 10 days later is the 30th
        ("2026-12-21", "2027-01-01"),
        ("2026-12-22", "2027-02-01"),  # 10 days later is January
        ("2027-02-18", "2027-03-01"),
        ("2027-02-19", "2027-04-01"),
    ],
)
def test_the_notice_period_runs_out_the_month_before(decided: str, effective: str) -> None:
    day = date.fromisoformat(decided)
    assert month_after(day + timedelta(days=10)) == date.fromisoformat(effective)


def test_a_notice_given_too_late_is_refused(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The household would have less than 10 days to ask that its benefits go on."""
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    # As if it had been decided long ago, and the day of the change were near.
    for days, status in ((10, 422), (11, 201)):
        soon = today() + timedelta(days=days)
        monkeypatch.setattr(snap_changes, "month_after", lambda _, soon=soon: soon)
        answer = _record(family, ended)
        assert answer.status_code == status, answer.text
        if status == 422:
            (problem,) = answer.json()["detail"]
            assert (problem["type"], problem["loc"]) == ("invalid_date", ["body", "given_on"])
            assert "needs 10 days" in problem["msg"]
            assert _given(family, ended) == []
            assert _periods(family, first=first) == _everyone(family, FILED, END, "first")


def test_only_the_notice_of_the_latest_decision_makes_a_change(family: Family) -> None:
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    _earns(family, "3400.00")
    family.determine()
    refused = _record(family, ended)
    assert refused.status_code == 409
    assert refused.json()["detail"][0]["type"] == "decided_again"
    assert _periods(family, first=first) == _everyone(family, FILED, END, "first")


def test_a_change_that_would_come_after_the_certification_period(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = family.file().complete().determine()
    monkeypatch.setattr(snap_changes, "month_after", lambda _: END)
    for amount in ("9000.00", "2600.00"):
        _earns(family, amount)
        late = family.determine()
        assert _why_none(family, late) == "period_over"
        assert _record(family, late).status_code == 409
    assert _periods(family, first=first) == _everyone(family, FILED, END, "first")


def test_nothing_is_recorded_while_the_application_is_being_decided(
    family: Family, owner_session: Session
) -> None:
    shown = family.file().complete().determine()
    owner_session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))"), {"id": family.application}
    )
    refused = _record(family, shown)
    assert refused.status_code == 409
    assert refused.json()["detail"][0]["type"] == "already_being_decided"
    owner_session.rollback()
    assert _record(family, shown).status_code == 201


# -- changes that take nothing away --------------------------------------------------------------


def test_more_benefits_start_the_next_month_without_waiting(family: Family) -> None:
    first = family.file().complete().determine()
    _earns(family, "2600.00")
    second = family.determine()
    assert _periods(family, first=first, second=second) == (
        _everyone(family, FILED, next_month(), "first")
        | _everyone(family, next_month(), END, "second")
    )
    notice = _notice(family, second)
    assert (notice["kind"], notice["effective_on"]) == ("change", next_month().isoformat())
    rows = family.session.scalar(select(func.count()).select_from(EligibilitySegment))
    family.session.commit()
    assert _record(family, second).status_code == 201  # it has taken effect already
    assert family.session.scalar(select(func.count()).select_from(EligibilitySegment)) == rows


def test_the_same_decision_again_takes_the_place_of_the_first(family: Family) -> None:
    family.file().complete().determine()
    again = family.determine()
    assert _periods(family, again=again) == _everyone(family, FILED, END, "again")


def test_a_second_identical_change_changes_nothing(family: Family) -> None:
    first = family.file().complete().determine()
    _earns(family, "2600.00")
    second = family.determine()
    periods = _periods(family, first=first, second=second)
    third = family.determine()
    assert _why_none(family, third) == "same_as_before"
    assert _periods(family, first=first, second=second) == periods


def test_a_reduction_is_measured_against_what_the_household_gets_now(family: Family) -> None:
    """After a raise, going back to the first amount takes something away."""
    family.file().complete().determine()
    _earns(family, "2600.00")
    family.determine()
    _earns(family, "3100.00")
    assert _notice(family, family.determine())["kind"] == "reduction"


def test_a_decision_the_household_was_not_told_of_is_no_measure(family: Family) -> None:
    """Benefits never ended, so deciding as at first is no change."""
    family.file().complete().determine()
    _earns(family, "9000.00")
    family.determine()
    _earns(family, "3100.00")
    back = family.determine()
    assert _notice(family, back)["kind"] == "approval"
    assert _periods(family, back=back) == _everyone(family, FILED, END, "back")


def test_an_end_that_is_taken_back_in_time_leaves_no_gap(family: Family) -> None:
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    _record(family, family.determine())
    _earns(family, "3100.00")
    back = family.determine()
    notice = _notice(family, back)
    assert (notice["kind"], _values(_section(notice, "benefits")[0])) == ("change", ["$0", "$668"])
    periods = _periods(family, first=first, back=back)
    for ref in family.ids:
        mine = sorted(p[1:3] for p in periods if p[0] == ref)
        assert mine[0][0] == FILED and mine[-1][1] == END
        assert all(a[1] == b[0] for a, b in itertools.pairwise(mine))


def test_a_smaller_reduction_does_not_start_before_the_one_it_replaces(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The household was told that it gets less from a later month on. A decision in between that
    gives more than that, but less than now, must not take effect sooner."""
    first = family.file().complete().determine()
    _earns(family, "3500.00")
    second = family.determine()
    far = add_months(next_month(), 3)
    with monkeypatch.context() as patched:
        patched.setattr(snap_changes, "month_after", lambda _: far)
        assert _record(family, second).status_code == 201
    _earns(family, "3300.00")
    third = family.determine()
    notice = _notice(family, third)
    assert (notice["kind"], notice["effective_on"]) == ("change", far.isoformat())
    assert _periods(family, first=first, third=third) == (
        _everyone(family, FILED, far, "first") | _everyone(family, far, END, "third")
    )

    # One that gives more than the first starts at once.
    _earns(family, "2600.00")
    fourth = family.determine()
    assert _notice(family, fourth)["effective_on"] == next_month().isoformat()


def test_a_notice_stays_what_it_was_after_later_decisions_and_notices(family: Family) -> None:
    family.file().complete().determine()
    _earns(family, "3400.00")
    second = family.determine()
    at_first = _notice(family, second)
    _record(family, second)
    _earns(family, "9000.00")
    third = family.determine()
    _record(family, third)
    assert _notice(family, second) == at_first
    assert _notice(family, third)["kind"] == "termination"
    benefits = _section(_notice(family, third), "benefits")[0]
    assert _values(benefits) == [_values(_section(at_first, "benefits")[0])[1]]


# -- after an approval before everything is verified (#154) ---------------------------------------


@pytest.mark.parametrize("earns", [None, "2600.00"])
def test_what_follows_an_early_approval_starts_the_day_after_it(
    family: Family, earns: str | None
) -> None:
    """Approved for November. However late it is decided on the proof, and also if that gives
    less, December is not left out, and nothing waits for the notice."""
    early = _urgent(family).determine()
    assert _periods(family, early=early) == _everyone(family, FILED, date(2026, 12, 1), "early")
    _earns(family, earns) if earns else _prove_income(family)
    proved = family.determine()
    assert proved["outcome"] == "pass"
    assert _periods(family, early=early, proved=proved) == (
        _everyone(family, FILED, date(2026, 12, 1), "early")
        | _everyone(family, date(2026, 12, 1), END, "proved")
    )
    notice = _notice(family, proved)
    assert (notice["kind"], notice["effective_on"], notice["waits"]) == (
        "reduction" if earns else "change",
        "2026-12-01",
        False,
    )
    assert "will stay at" not in " ".join(p["text"] for p in _section(notice, "hearing"))
    assert _record(family, proved).status_code == 201
    # It is what the next decision is measured against, though nobody had to be told first.
    _earns(family, "9000.00")
    ended = _notice(family, family.determine())
    assert (ended["kind"], ended["waits"]) == ("termination", True)
    assert ended["effective_on"] == after_notice().isoformat()


def test_a_denial_after_an_early_approval_takes_nothing_back(family: Family) -> None:
    early = _urgent(family).determine()
    _earns(family, "9000.00")
    denied = family.determine()
    assert denied["outcome"] == "fail"
    granted = _everyone(family, FILED, date(2026, 12, 1), "early")
    assert _periods(family, early=early, denied=denied) == granted
    notice = _notice(family, denied)
    assert (notice["kind"], notice["effective_on"], notice["waits"]) == (
        "termination",
        "2026-12-01",
        False,
    )
    assert _record(family, denied).status_code == 201  # at any time: nobody has to be warned
    assert _periods(family, early=early, denied=denied) == granted
    assert _why_none(family, family.determine()) == "same_as_before"


@pytest.mark.parametrize(
    ("earns", "start"), [(None, date(2026, 12, 1)), ("2600.00", date(2027, 1, 1))]
)
def test_a_smaller_amount_never_cuts_an_early_approval_short(
    family: Family, monkeypatch: pytest.MonkeyPatch, earns: str | None, start: date
) -> None:
    """Approved for November and December, as they applied after the 15th. As if it had been
    decided on the proof in November."""
    day = date(2026, 11, 20)
    early = _urgent(family, day).determine()
    assert early["values"]["certification_end"] == "2026-12-31"
    monkeypatch.setattr(snap_changes, "month_after", lambda _: date(2026, 12, 1))
    if earns:
        (wages,) = family.money.income.as_of(day)
        family.money.income.correct(wages.fact_id, PROVED, amount=Decimal(earns))
        family.session.commit()
    else:
        _prove_income(family, day)
    proved = family.determine()
    assert _periods(family, early=early, proved=proved) == (
        _everyone(family, day, start, "early") | _everyone(family, start, END, "proved")
    )


def test_a_month_after_an_early_approval_needs_the_proof_first(family: Family) -> None:
    """The household doesn't have to apply again: the month of application is decided again."""
    _urgent(family).determine()
    assert _refused(family, add_months(next_month(), 1)) == "proof_first"
    _prove_income(family)
    assert family.determine()["outcome"] == "pass"
    assert family.determine(month=add_months(next_month(), 1).isoformat())["outcome"] == "pass"


def test_a_later_month_is_never_approved_before_everything_is_verified(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expedited service is for the month of application. As if December was decided in November."""
    day = date(2026, 11, 20)
    early = _urgent(family, day).determine()
    monkeypatch.setattr(snap_changes, "decided_on", lambda _: day)
    later = family.determine(month="2026-12-01")
    assert later["outcome"] == "pending_verification"
    assert _periods(family, early=early) == _everyone(family, day, date(2027, 1, 1), "early")


# -- the certification period --------------------------------------------------------------------


def test_the_certification_period_never_gets_shorter(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """7 CFR 273.10(f)(4). As if the household had been given more time than this decision gives,
    such as the 36 months of one without earnings whose adults are elderly or disabled."""
    longer = date(2029, 10, 31)
    family.file().complete()
    real = snap_changes.last_day
    first = family.determine()

    def last_day(row: Determination) -> date:
        return longer if row.id == _id(first) else real(row)

    monkeypatch.setattr(snap_changes, "last_day", last_day)
    _earns(family, "2600.00")
    second = family.determine()
    assert {p[2] for p in _periods(family, first=first, second=second) if p[3] == "second"} == {
        longer + timedelta(days=1)
    }
    (passage,) = _section(_notice(family, second), "apply_again")
    assert "October 31, 2029" in passage["text"]


# -- whose eligibility ---------------------------------------------------------------------------


def test_a_denial_of_what_was_never_approved_is_a_denial(family: Family) -> None:
    family.file().complete()
    _earns(family, "9000.00")
    denied = family.determine()
    assert _record(family, denied).json()["effective_on"] is None
    assert _periods(family) == set()


def test_eligibility_from_another_application_is_left_alone(
    family: Family, owner_session: Session
) -> None:
    """Ana applied again in the meantime and is approved for the year after."""
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    ana, mine = family.ids["ana"], (dict(family.ids), family.application)
    family.file()
    other, stranger = uuid.UUID(family.application), family.ids["ana"]
    family.ids, family.application = mine
    load_parameters(owner_session, [*reviewed_figures(), _limit("1000")])
    owner_session.commit()
    toy = DeterminationService(family.session, _registry())
    again = _determine(toy, ana, application=other)
    toy.grant(again, END, date(2028, 11, 1))
    family.session.commit()

    assert _record(family, ended).status_code == 201
    rows = toy.segments(ana, Program.SNAP)
    assert [(r.period.lower, r.period.upper, r.determination_id) for r in rows] == [
        (FILED, after_notice(), _id(first)),
        (END, date(2028, 11, 1), again.id),
    ]
    for row, person, problem in (
        (again, stranger, "not about this person"),
        (_determine(toy, ana), ana, "not about an application"),
    ):
        with pytest.raises(DeterminationError, match=problem):
            toy.end(row, next_month(), person_id=person)


# -- a later month of the certification period (#149) ----------------------------------------------


def _earns_from(family: Family, start: date, amount: str) -> None:
    """Ana's pay changes on that day, as a worker has seen proof of."""
    (wages,) = family.money.income.as_of(FILED)
    family.money.income.change(wages.lineage_id, start, PROVED, amount=Decimal(amount))
    family.session.commit()


def _refused(family: Family, month: date | None = None) -> str:
    """Why nothing can be decided for that month. Then nothing is recorded either."""
    count = select(func.count()).select_from(Determination)
    before = family.session.scalar(count)
    family.session.commit()
    response = family.api.post(
        f"{URL}/{family.application}/determine",
        json={"month": month.isoformat()} if month else None,
        headers=family.worker,
    )
    assert response.status_code == 409, response.text
    assert family.session.scalar(count) == before
    family.session.commit()
    return str(response.json()["detail"][0]["type"])


def test_a_raise_next_month_counts_from_then_and_not_for_today(family: Family) -> None:
    first = family.file().complete().determine()
    later = add_months(after_notice(), 1)
    _earns_from(family, later, "3400.00")
    second = family.determine(month=later.isoformat())
    assert second["dates"]["benefit_month"] == later.isoformat()
    assert second["dates"]["application_date"] == FILED.isoformat()
    assert Decimal(second["values"]["gross_income"]) == 3400
    assert second["values"]["certification_end"] == first["values"]["certification_end"]
    for only_at_first in ("initial_month_allotment", "expedited"):
        assert only_at_first in first["values"]
        assert only_at_first not in second["values"]

    notice = _notice(family, second)
    assert (notice["kind"], notice["effective_on"]) == ("reduction", later.isoformat())
    assert _record(family, second).status_code == 201
    assert _periods(family, first=first, second=second) == (
        _everyone(family, FILED, later, "first") | _everyone(family, later, END, "second")
    )


def test_a_pay_cut_in_a_later_month_raises_benefits_from_that_month(family: Family) -> None:
    first = family.file().complete().determine()
    later = add_months(next_month(), 1)
    _earns_from(family, later, "2000.00")
    second = family.determine(month=later.isoformat())
    assert _notice(family, second)["kind"] == "change"
    assert _periods(family, first=first, second=second) == (
        _everyone(family, FILED, later, "first") | _everyone(family, later, END, "second")
    )


def test_a_later_month_still_waits_for_the_notice_period(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Less next month, but the household can only be told in time for the month after."""
    family.file().complete().determine()
    _earns_from(family, next_month(), "3400.00")
    monkeypatch.setattr(SnapChanges, "notice_days", lambda *_: 40)
    second = family.determine(month=next_month().isoformat())
    expected = month_after(today() + timedelta(days=40))
    assert expected > next_month()
    assert _notice(family, second)["effective_on"] == expected.isoformat()


def test_a_later_month_in_which_nothing_changes(family: Family) -> None:
    first = family.file().complete().determine()
    second = family.determine(month=next_month().isoformat())
    assert second["outcome"] == "pass"
    assert _why_none(family, second) == "same_as_before"
    assert _periods(family, first=first) == _everyone(family, FILED, END, "first")


def test_which_months_can_be_decided(family: Family) -> None:
    family.file().complete()
    assert _refused(family, next_month()) == "not_approved_yet"
    family.determine()
    this_month = today().replace(day=1)
    if this_month > FILED:
        assert _refused(family, this_month) == "month_has_begun"
    assert _refused(family, END) == "period_over"
    assert family.determine(month=add_months(END, -1).isoformat())["outcome"] == "pass"


def test_an_earlier_month_cannot_undo_a_later_one(family: Family) -> None:
    """What changes by the later month would be lost."""
    family.file().complete().determine()
    later = add_months(next_month(), 2)
    _earns_from(family, later, "2000.00")
    family.determine(month=later.isoformat())
    assert _refused(family, next_month()) == "later_month_decided"
    assert _refused(family) == "later_month_decided"
    _earns_from(family, later, "1900.00")
    assert family.determine(month=later.isoformat())["outcome"] == "pass"


def test_a_month_is_given_by_its_first_day(family: Family) -> None:
    family.file()
    for wrong in ("2027-02-02", "9999-12-01", "2027-02"):
        response = family.api.post(
            f"{URL}/{family.application}/determine", json={"month": wrong}, headers=family.worker
        )
        assert response.status_code == 422, wrong


# -- DEMO MODE and figures -----------------------------------------------------------------------


def test_a_demo_tells_the_change_and_changes_nobodys_eligibility(
    family: Family, owner_session: Session, demo_mode: DemoMode
) -> None:
    _load(owner_session, draft_figures())
    family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    assert _notice(family, ended)["demo"] is True
    assert _record(family, ended).json()["effective_on"] == after_notice().isoformat()
    assert _periods(family) == set()
    service = DeterminationService(family.session)
    with pytest.raises(DeterminationError, match="DEMO MODE ends no eligibility"):
        service.end(service.get(_id(ended)), next_month(), person_id=family.ids["ana"])


@pytest.mark.parametrize("missing", [True, False])
def test_nobody_is_told_of_a_reduction_without_a_reviewed_notice_period(
    family: Family, owner_session: Session, missing: bool
) -> None:
    figure = "snap.adverse_action.days"
    values = [v for v in reviewed_figures() if v.parameter_id != figure]
    if not missing:
        values += [as_draft(v) for v in reviewed_figures() if v.parameter_id == figure]
    _load(owner_session, values)
    first = family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    why = "parameters_missing" if missing else "parameters_not_reviewed"
    assert _why_none(family, ended) == why
    assert _record(family, ended).status_code == 409
    assert _periods(family, first=first) == _everyone(family, FILED, END, "first")


def test_the_kinds_fit_the_column(family: Family) -> None:
    kinds: Any = NoticeDelivery.__table__.c.kind.type
    assert max(map(len, ("approval", "denial", "reduction", "termination", "change"))) <= (
        kinds.length
    )


def test_only_a_decision_on_an_application_can_end_eligibility(family: Family) -> None:
    waiting = family.file().determine()
    service = DeterminationService(family.session)
    row = service.get(_id(waiting))
    with pytest.raises(DeterminationError, match="only a decision can end eligibility"):
        service.end(row, next_month(), person_id=family.ids["ana"])


# -- applying again before the certification period ends (#186) ---------------------------------

ELIGIBILITY = "snap.eligibility"


def _certified(family: Family, application: str, day: date) -> date | None:
    now = datetime.now(ZoneInfo("UTC"))
    return SnapChanges(family.session).certified(
        uuid.UUID(application), ELIGIBILITY, False, day, now
    )


def test_a_household_still_certified_is_recertified_without_expedited_service(
    family: Family,
) -> None:
    """7 CFR 273.2(i)(4)(iv): no expedited service at recertification, also not under the
    applicant's merged record. The day after the period it can have it again."""
    _urgent(family)
    _prove_income(family)
    assert family.determine()["values"]["certification_end"] == "2027-10-31"
    first = family.application
    assert _certified(family, first, END - timedelta(days=1)) == END - timedelta(days=1)
    assert _certified(family, first, END) is None
    _again(family, date(2026, 12, 2))
    assert family.read().certified_until == END - timedelta(days=1)
    shown = family.determine()
    assert shown["outcome"] == "pending_verification"
    assert "expedited" not in shown["values"]
    assert "postponed_proof_due_by" not in shown["values"]


def test_someone_elses_certification_period_does_not_count(family: Family) -> None:
    _urgent(family)
    _prove_income(family)
    family.determine()
    assert _urgent(family, date(2026, 12, 2), number=False).read().certified_until is None


def test_a_termination_ends_the_period_once_it_takes_effect(family: Family) -> None:
    family.file().complete().determine()
    _earns(family, "9000.00")
    ended = family.determine()
    before = after_notice() - timedelta(days=1)
    assert _certified(family, family.application, after_notice()) == END - timedelta(days=1)
    assert _record(family, ended).status_code == 201
    assert _certified(family, family.application, before) == END - timedelta(days=1)
    assert _certified(family, family.application, after_notice()) is None
