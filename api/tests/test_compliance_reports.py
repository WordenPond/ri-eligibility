"""How the time limits in the law were kept, CMS Eligibility Processing Data, and line 7 of
FNS-366B (#333): docs/architecture/reports.md. Every record is synthetic, and has no name."""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application, ApplicationPerson
from app.models.determinations import Determination
from app.models.facts import FactTypeRecord
from app.models.hearings import (
    HearingDecision,
    HearingOutcome,
    HearingReopening,
    ReopeningReason,
)
from app.params import ParameterValue
from app.reports.compliance import MEASURES, TEXTS, compliance
from app.reports.eligibility_processing import TITLES
from app.rules import Outcome
from app.schemas.reports import MeasureOut
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
from tests.figures import reviewed_figures
from tests.test_msp_applications import Mint, registered
from tests.test_reports import (
    DAY,
    DEC,
    JAN,
    LATER,
    NOV,
    NOVEMBER,
    Office,
    _engaged,
    _node,
    _trace,
    at,
    blanks,
    figures,
    lines,
    office,
    values,
)

pytestmark = pytest.mark.db

__all__ = ["figures", "office", "registered"]  # fixtures

DECEMBER = (DEC, date(2026, 12, 31))
JANUARY = (JAN, date(2027, 1, 31))
MARCH = (date(2027, 3, 1), date(2027, 3, 31))


def kept(m: MeasureOut) -> tuple[int | None, ...]:
    return m.due, m.in_time, m.late, m.not_done


# -- SNAP applications ----------------------------------------------------------------------------


def test_applications_are_due_on_the_30th_day(office: Office) -> None:
    filed = date(2026, 11, 2)  # due December 2
    for on in (DEC, date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 12)):
        office.decide(office.file("snap", filed), on)
    office.file("snap", filed)
    office.file("snap", date(2026, 12, 2))  # due in January
    found = office.measure("snap_application", period=DECEMBER)
    assert kept(found) == (5, 2, 2, 1)
    assert (found.in_time_rate, found.longest_late_days) == (0.4, 10)
    assert found.parameters == ["snap.application.days"]


def test_something_still_open_on_its_last_day_is_not_late_yet(office: Office) -> None:
    office.file("snap", date(2026, 11, 2))
    until = (DEC, date(2026, 12, 2))
    on_the_day = office.measure("snap_application", period=until, as_of=at(date(2026, 12, 2)))
    assert (kept(on_the_day), on_the_day.in_time_rate) == ((0, 0, 0, 0), None)
    after = office.measure("snap_application", period=until, as_of=at(date(2026, 12, 3)))
    assert kept(after) == (1, 0, 0, 1)


def test_expedited_service_is_due_on_the_seventh_day(office: Office) -> None:
    filed = date(2026, 11, 2)
    for days in (7, 8):
        office.decide(office.file("snap", filed), filed + days * DAY, trace=_trace(expedited=True))
    office.decide(office.file("snap", filed), filed + 9 * DAY, trace=_trace(expedited=False))
    assert kept(office.measure("snap_expedited")) == (2, 1, 1, 0)


def test_recertifications_have_their_own_limit(office: Office) -> None:
    end = date(2026, 11, 30)
    for filed, decided in (
        (date(2026, 11, 15), end),
        (date(2026, 11, 15), DEC),  # by the 15th: before the period ends
        (date(2026, 11, 16), date(2026, 12, 16)),  # later: 30 days
        (date(2026, 11, 16), date(2026, 12, 17)),
    ):
        office.decide(office.file("snap", filed), decided, recertifies=end, month=DEC)
    assert kept(office.measure("snap_recertification")) == (2, 1, 1, 0)
    assert kept(office.measure("snap_recertification", period=DECEMBER)) == (2, 1, 1, 0)
    assert office.measure("snap_application", period=DECEMBER).due == 0


def test_interviews_held_missed_and_told_of(office: Office, registered: None) -> None:
    filed = date(2026, 11, 2)
    held, missed, later, told = (office.file("snap", filed) for _ in range(4))
    office.interview(held, "held", date(2026, 12, 2))
    office.interview(missed, "missed", date(2026, 11, 12))
    office.interview(later, "missed", date(2026, 11, 12))
    office.interview(later, "contacted", date(2026, 11, 13))
    office.interview(later, "held", date(2026, 12, 3))
    row = office.decide(told, date(2026, 11, 9), outcome=Outcome.UNKNOWN)
    office.notify(row, date(2026, 11, 11), "missed_interview")  # of an earlier one
    office.interview(told, "missed", date(2026, 11, 10))
    office.interview(told, "missed", date(2026, 11, 12))
    assert kept(office.measure("snap_interview", period=DECEMBER)) == (4, 1, 1, 2)
    # The law sets no days for the notice, so nothing here is in time or late.
    notice = office.measure("snap_missed_interview_notice")
    assert (kept(notice), notice.in_time_rate) == ((4, None, None, 3), None)
    assert (notice.blank, notice.note, notice.parameters) == (None, "no_number_of_days", [])


def _certified(office: Office, months: int, kind: str = "standard") -> Determination:
    """A household whose period ends on December 31."""
    said = _trace(certification_months=months, certification_type=kind)
    return office.decide(
        office.file("snap", date(2026, 7, 6)), date(2026, 7, 9), until=JAN, trace=said
    )


def test_the_notice_of_expiration_is_due_before_the_last_month(office: Office) -> None:
    for on in (NOV, date(2026, 11, 30), DEC, date(2026, 10, 31)):  # the last: before its window
        office.notify(_certified(office, 6), on, "expiration")
    _certified(office, 6)
    _certified(office, 2)  # told with its approval
    _certified(office, 1)
    found = office.measure("snap_expiration_notice")
    assert (kept(found), found.longest_late_days) == ((5, 2, 1, 2), 1)


def test_an_esap_households_notice_has_a_later_window(office: Office) -> None:
    """No earlier than 60 days before the end: November 1 is 60 days before December 31, and
    October 31 is in the ordinary window of a period that ends on November 30 only."""
    said = _trace(certification_months=36, certification_type="esap")
    row = office.decide(
        office.file("snap", date(2026, 7, 6)), date(2026, 7, 9), until=date(2027, 2, 1), trace=said
    )
    office.notify(row, DEC, "expiration")  # January 31 less 60 days is December 2
    assert kept(office.measure("snap_expiration_notice", period=DECEMBER)) == (1, 0, 0, 1)
    office.notify(row, date(2026, 12, 2), "expiration")
    assert kept(office.measure("snap_expiration_notice", period=DECEMBER)) == (1, 1, 0, 0)


# -- Medicaid -------------------------------------------------------------------------------------


def _told(office: Office, kind: str, days: int, born: date) -> None:
    filed = date(2026, 12, 2)
    application = office.file(kind, filed, office.person(born))
    row = office.decide(application, filed + DAY, kind=kind)
    office.notify(row, filed + days * DAY)


def test_medicaid_applicants_are_told_within_45_or_90_days(office: Office) -> None:
    old, young = date(1961, 12, 2), date(1961, 12, 3)  # 65 on the day of filing, or the next
    for days in (45, 46):
        _told(office, "msp", days, young)
        _told(office, "magi", days, young)
        _told(office, "ead", days, old)
    for days in (90, 91):
        _told(office, "ead", days, young)
    for kind in ("msp", "magi", "ead"):  # due January 16
        assert kept(office.measure("medicaid_application", kind, JANUARY)) == (2, 1, 1, 0), kind
    assert kept(office.measure("medicaid_application", "ead", MARCH)) == (2, 1, 1, 0)


def test_the_clock_runs_until_the_notice_not_the_decision(office: Office) -> None:
    """42 CFR 435.912(c)(1): to the date the agency notifies the applicant."""
    filed = date(2026, 12, 2)
    application = office.file("magi", filed)
    row = office.decide(application, filed + DAY)
    office.notify(row, filed + DAY, representative=uuid.uuid4())
    office.decide(application, filed + DAY, who=office.person())
    office.file("magi", filed)  # nobody decided yet: once, for the applicant
    assert kept(office.measure("medicaid_application", "magi", JANUARY)) == (3, 0, 0, 3)


def test_without_a_birth_date_the_limit_is_not_guessed(office: Office) -> None:
    office.decide(office.file("ead", date(2026, 12, 2)), date(2026, 12, 3))
    found = office.measure("medicaid_application", "ead", JANUARY)
    assert (kept(found), found.blank) == ((None,) * 4, "limit_not_known")
    # Whichever limit applied, it isn't due before it was filed or after 90 days.
    assert kept(office.measure("medicaid_application", "ead", NOVEMBER)) == (0, 0, 0, 0)
    assert kept(office.measure("medicaid_application", "ead", (date(2027, 3, 3), MARCH[1])))[0] == 0


def _renewing(office: Office, kind: str, end: date) -> Application:
    application = office.file(kind, date(2025, 12, 4))
    office.decide(application, date(2025, 12, 10), kind=kind, until=end)
    return application


@pytest.mark.parametrize(("kind", "days"), [("msp", 30), ("ead", 30), ("magi", 60)])
def test_renewal_forms_go_out_in_time(office: Office, kind: str, days: int) -> None:
    due = JAN - days * DAY
    for given in (due, due + DAY):
        row = office.decide(
            _renewing(office, kind, JAN), given, kind=kind, month=JAN, outcome=Outcome.UNKNOWN
        )
        office.notify(row, given, "renewal")
    ex_parte = _renewing(office, kind, JAN)
    office.decide(ex_parte, date(2026, 12, 20), month=JAN)  # decided on what was on record
    _renewing(office, kind, JAN)
    found = office.measure("medicaid_renewal_form", kind, (due, due))
    assert kept(found) == (3, 1, 1, 1)
    assert len(found.parameters) == 1


# -- notices of a reduction or an end, and hearings ----------------------------------------------


@pytest.mark.parametrize(("kind", "days"), [("snap", 10), ("msp", 15), ("magi", 15)])
def test_notice_ahead_of_a_reduction_or_an_end(office: Office, kind: str, days: int) -> None:
    due = DEC - days * DAY
    name = "snap_adverse_action" if kind == "snap" else "medicaid_adverse_action"
    for notice, given in (("reduction", due), ("termination", due + DAY)):
        row = office.decide(office.file(kind, NOV), date(2026, 11, 3), "TEST")
        office.notify(row, given, notice, effective=DEC)
    office.notify(row, date(2026, 11, 29), notice, effective=DEC)  # given again: the first counts
    office.notify(office.decide(office.file(kind, NOV), NOV), due, "change", effective=DEC)
    found = office.measure(name, kind)
    assert (kept(found), found.longest_late_days) == ((2, 1, 1, 0), 1)


def test_a_representatives_copy_is_part_of_the_notice(office: Office) -> None:
    row = office.decide(office.file("msp", NOV), date(2026, 11, 3), "MSP-INCOME-OVER")
    office.notify(row, date(2026, 11, 4), "termination", effective=DEC)
    office.notify(row, date(2026, 11, 17), "termination", uuid.uuid4(), effective=DEC)
    assert kept(office.measure("medicaid_adverse_action", "msp")) == (1, 0, 1, 0)


def test_hearings_are_due_60_or_90_days_after_the_request(office: Office) -> None:
    asked = date(2026, 12, 14)
    for kind, days in (("snap", 60), ("msp", 90)):
        for late in (0, 1):
            office.hearing(kind, asked, "upheld", asked + (days + late) * DAY)
        office.hearing(kind, asked, "dismissed", asked + 5 * DAY)
        office.hearing(kind, asked, "withdrawn", asked + 100 * DAY)
        office.hearing(kind, asked)
        name = "snap_hearing" if kind == "snap" else "medicaid_hearing"
        due = asked + days * DAY
        assert kept(office.measure(name, kind, (due, due), LATER)) == (4, 2, 1, 1)


def test_a_withdrawn_hearing_asked_back_counts_from_that_day(office: Office) -> None:
    """7 CFR 273.15(j)(2): 60 more days, counted once, by the decision that stands."""
    asked, back = date(2026, 12, 14), date(2026, 12, 30)
    row = office.hearing("snap", asked, "withdrawn", asked + 10 * DAY)
    first = office.session.scalars(select(HearingDecision)).one()
    about = {"hearing_request_id": row.id, "created_by": "test"}
    office.session.add(
        HearingReopening(
            hearing_decision_id=first.id,
            reason=ReopeningReason.REINSTATED,
            asked_on=back,
            created_at=at(back),
            **about,
        )
    )
    decided = back + 60 * DAY
    office.session.add(
        HearingDecision(
            round=2,
            outcome=HearingOutcome.UPHELD,
            decided_on=decided,
            created_at=at(decided),
            **about,
        )
    )
    office.session.commit()
    due = back + 60 * DAY
    assert kept(office.measure("snap_hearing", "snap", (due, due), LATER)) == (1, 1, 0, 0)


def test_an_expedited_medicaid_hearing_has_7_working_days(office: Office) -> None:
    asked = date(2026, 12, 14)  # a Monday; the seventh working day is Wednesday of the next week
    for decided in (date(2026, 12, 23), date(2026, 12, 24)):
        office.hearing("magi", asked, "reversed", decided, expedited=True)
    assert kept(office.measure("medicaid_hearing", "magi", DECEMBER)) == (2, 1, 1, 0)


@pytest.mark.usefixtures("empty_stores")
def test_a_limit_that_is_not_on_record_leaves_the_measure_blank(db_session: Session) -> None:
    office = Office(db_session)  # no figures at all
    office.file("snap", date(2026, 11, 2))
    _certified(office, 6)
    office.hearing("msp", date(2026, 11, 2))
    for name, kind in (
        ("snap_application", "snap"),
        ("snap_expiration_notice", "snap"),
        ("medicaid_hearing", "msp"),
    ):
        found = office.measure(name, kind, DECEMBER)
        assert (kept(found), found.in_time_rate) == ((None,) * 4, None), name
        assert found.blank == "limit_not_known"
    # What couldn't have been due then isn't unknown.
    assert office.measure("snap_application", period=(date(2026, 10, 10), NOV)).due == 0


def test_every_measure_cites_the_law_and_figures_on_record(office: Office) -> None:
    on_record = {v.parameter_id for v in reviewed_figures()}
    for m in MEASURES:
        assert "CFR" in m.source or "RICR" in m.source, m.id
        assert set(m.parameters) <= on_record, m.id
        assert m.note in TEXTS
        assert bool(m.parameters) is m.limited, m.id
    found = compliance(office.session, *NOVEMBER, LATER)
    assert {m.note for m in found.measures} == set(found.explanations)


# -- FNS-366B line 7 ------------------------------------------------------------------------------


def test_fair_hearings_on_the_program_activity_statement(office: Office) -> None:
    quarter = (JAN, date(2027, 3, 31))
    asked = date(2026, 12, 14)  # 60 days: February 12
    office.hearing("snap", asked, "upheld", date(2027, 2, 12), date(2026, 12, 30))  # held before
    office.hearing("snap", asked, "upheld", date(2027, 2, 13), date(2026, 12, 30), JAN)
    office.hearing("snap", asked, "reversed", date(2027, 2, 13))
    office.hearing("snap", asked, "modified", date(2027, 2, 1), JAN, conference=True)
    office.hearing("snap", JAN, "withdrawn", date(2027, 3, 31))
    office.hearing("snap", JAN, "dismissed", date(2027, 1, 20), date(2027, 1, 19))
    office.hearing("snap", JAN)
    office.hearing("msp", JAN, "upheld", date(2027, 1, 20))
    form = office.fns(quarter)
    assert lines(form, *(f"7({c})" for c in "abcdef")) == [3, 3, 1, 1, 2, 1]
    assert lines(office.fns((date(2026, 10, 1), date(2026, 12, 31))), "7(a)", "7(b)") == [4, 1]


@pytest.mark.usefixtures("empty_stores")
def test_overdue_hearings_need_the_limit(db_session: Session) -> None:
    office = Office(db_session)
    office.hearing("snap", date(2026, 11, 2), "upheld", date(2026, 11, 20))
    form = office.fns()
    assert lines(form, "7(a)", "7(b)", "7(e)") == [1, 1, None]
    assert "7(e)" in blanks(form)


# -- CMS Eligibility Processing Data --------------------------------------------------------------


def _renewed(
    office: Office, on: date | None, *codes: str, form: date | None = None
) -> Determination | None:
    """Someone whose Medicaid period ends on November 30."""
    application = _renewing(office, "msp", DEC)
    if form is not None:
        asked = office.decide(application, form, month=DEC, outcome=Outcome.UNKNOWN)
        office.notify(asked, form, "renewal")
    return office.decide(application, on, *codes, month=DEC) if on else None


def test_what_became_of_the_renewals_due_in_the_month(office: Office) -> None:
    _renewed(office, date(2026, 11, 30))
    _renewed(office, DEC, form=date(2026, 11, 20))  # after the month: still pending here
    _renewed(office, DEC)  # begun after the month
    _renewed(office, None)  # never begun
    _renewed(office, date(2026, 11, 12), "MSP-INCOME-OVER")
    _renewing(office, "msp", JAN)  # due in December
    form = office.ep()
    names = ("5", "5a", "5a(1)", "5a(2)", "5b", "5c", "5d")
    assert lines(form, *names) == [3, 1, 1, 0, 1, 0, 1]
    assert lines(form, "4", "6", "7") == [3, "2026-11", 1]
    assert set(values(form)) == set(TITLES)
    assert blanks(form) == {
        **dict.fromkeys(("1", "2", "3"), "no_unwinding_applications"),
        **dict.fromkeys(("9", "10", "11", "12", "13"), "ce_not_in_effect"),
    }


@pytest.fixture
def recording(empty_stores: None, owner_session: Session, figures: list[ParameterValue]) -> None:
    """It is recorded which renewal a check was for, since November 10, 2026.

    A fact type is never updated, so the stores start empty, that one goes in with its date and the
    rest, and the figures the office loaded, go in again after it.
    """
    kind = FACT_TYPES.get("renewal_check", 1)
    owner_session.add(
        FactTypeRecord(
            code=kind.code,
            version=kind.version,
            description=kind.description,
            json_schema=kind.json_schema,
            data_classes=sorted(c.value for c in kind.data_classes),
            created_at=at(date(2026, 11, 10)),
        )
    )
    owner_session.flush()
    sync_registry(owner_session, FACT_TYPES)
    load_parameters(owner_session, figures)
    owner_session.commit()


OCTOBER = (date(2026, 10, 1), date(2026, 10, 31))


def test_a_renewal_is_initiated_by_its_first_check_or_decision(
    office: Office, recording: None
) -> None:
    """Metric 4 counts in the month it began, whenever it is due."""
    checked, both, decided = (_renewing(office, "msp", JAN) for _ in range(3))
    office.check(checked, date(2026, 11, 12), JAN)
    office.check(checked, date(2026, 12, 14), JAN)
    office.check(both, date(2026, 12, 2), JAN)
    office.decide(both, date(2026, 11, 30), month=JAN, outcome=Outcome.UNKNOWN)
    office.decide(decided, date(2026, 12, 20), month=JAN)
    office.decide(decided, date(2026, 11, 20), month=date(2026, 11, 1))  # of a month in the period
    office.decide(_renewing(office, "msp", JAN), date(2026, 11, 20), month=JAN, demo=True)
    _renewing(office, "snap", JAN)
    assert lines(office.ep(), "4", "5", "7") == [2, 0, 0]
    form = office.ep(DECEMBER)
    assert lines(form, "4", "5", "5a", "5d", "6", "7") == [1, 3, 1, 2, "2026-11", 2]
    six = next(f for f in form.figures if f.line == "6")
    assert six.note == "several_months"
    assert "2026-11 (2), 2026-12 (1)" in form.explanations["several_months"]


def test_someone_with_two_renewals_begun_in_a_month_is_one(office: Office, recording: None) -> None:
    who = office.person()
    for kind in ("msp", "ead"):
        application = office.file(kind, date(2025, 12, 4), who)
        office.decide(application, date(2025, 12, 10), kind=kind, until=JAN)
        office.check(application, date(2026, 11, 12), JAN)
    assert lines(office.ep(), "4") == [1]
    assert lines(office.ep(DECEMBER), "5", "7") == [1, 1]


def test_the_backlog_is_every_renewal_begun_and_due_and_not_completed(
    office: Office, recording: None
) -> None:
    """Metric 7 is cumulative; 5d is only of the month."""
    code = "MEDICAID-RENEWAL-NOT-ANSWERED"
    waiting, ended, late, covered = (_renewing(office, "msp", DEC) for _ in range(4))
    _renewing(office, "msp", DEC)  # nobody began it
    for application in (waiting, ended, late, covered):
        office.check(application, date(2026, 11, 12), DEC)
    for application, effective in ((ended, DEC), (late, JAN)):
        row = office.decide(application, date(2026, 11, 13), code, month=DEC)
        office.notify(row, date(2026, 11, 14), "termination", effective=effective)
    # Covered from then on by a decision on another month.
    row = office.decide(covered, date(2026, 12, 3), month=NOV)
    office.grant(row, DEC, date(2027, 11, 1))
    assert lines(office.ep(), "5", "5c", "5d", "7") == [4, 1, 3, 3]
    assert lines(office.ep(DECEMBER), "5", "5d", "7") == [0, 0, 1]  # the late one has ended too
    assert blanks(office.ep(DECEMBER))["6"] == "no_renewals_due"
    office.decide(waiting, date(2027, 1, 5), month=DEC)
    assert lines(office.ep(JANUARY), "7") == [0]


def test_a_check_from_before_it_was_recorded_what_it_was_for_leaves_it_unknown(
    office: Office, recording: None
) -> None:
    """Never a guess, and never zero."""
    application = _renewing(office, "msp", DEC)
    who = application.applicant_person_id
    office.found(who, date(2025, 12, 5))  # before the period was granted: not for its renewal
    office.found(who, date(2026, 11, 11))  # since then a check says so itself, and this doesn't
    assert lines(office.ep(), "4", "5", "5d", "7") == [0, 0, 0, 0]
    office.found(who, date(2026, 10, 9))
    assert blanks(office.ep(OCTOBER))["4"] == "initiation_not_recorded"
    form = office.ep()
    assert lines(form, "4", "5", "5d", "6", "7") == [0, 1, 1, None, 1]
    assert blanks(form)["6"] == "initiation_not_recorded"
    notes = {f.line: f.note for f in form.figures if f.note == "initiation_not_known"}
    assert set(notes) == {"5", "5d", "7"}
    # Decided in November: begun by then for certain, but in which month still isn't known.
    office.decide(application, date(2026, 11, 20), month=DEC)
    form = office.ep()
    assert lines(form, "4", "5", "5a", "6", "7") == [None, 1, 1, None, 0]
    assert "initiation_not_known" not in form.explanations


def test_a_check_from_before_in_the_same_month_changes_nothing(
    office: Office, recording: None
) -> None:
    application = _renewing(office, "msp", DEC)
    office.found(application.applicant_person_id, date(2026, 11, 3))
    office.decide(application, date(2026, 11, 20), month=DEC)
    assert lines(office.ep(), "4", "6") == [1, "2026-11"]


def test_a_check_of_someone_else_on_the_application_may_have_begun_it(
    office: Office, recording: None
) -> None:
    application = _renewing(office, "msp", DEC)
    spouse = office.person()
    office.session.add(
        ApplicationPerson(application_id=application.id, person_id=spouse, ref="spouse", position=1)
    )
    office.found(spouse, date(2026, 10, 9))
    assert blanks(office.ep(OCTOBER))["4"] == "initiation_not_recorded"


def test_renewed_with_a_form_or_without_one(office: Office) -> None:
    _renewed(office, date(2026, 11, 20), form=date(2026, 10, 28))
    _renewed(office, date(2026, 11, 20))
    assert lines(office.ep(), "5a", "5a(1)", "5a(2)") == [2, 1, 1]


def test_disenrolled_for_want_of_the_form_once_the_coverage_ends(office: Office) -> None:
    code, asked, failed = "MEDICAID-RENEWAL-NOT-ANSWERED", date(2026, 10, 10), date(2026, 11, 10)
    for given, effective in (
        (date(2026, 11, 11), DEC),
        (date(2026, 11, 20), JAN),  # too late for the period's end: the coverage goes on
        (DEC, DEC),  # given after the month
        (None, None),
    ):
        row = _renewed(office, failed, code, form=asked)
        assert row is not None
        if given is not None:
            office.notify(row, given, "termination", effective=effective)
    # Sent the form back before the coverage ended, and was decided again: renewed.
    again = _renewed(office, failed, code, form=asked)
    assert again is not None and again.application_id is not None
    application = office.session.get(Application, again.application_id)
    assert application is not None
    office.decide(application, date(2026, 11, 25), month=DEC)
    assert lines(office.ep(), "5", "5a", "5a(2)", "5b", "5c", "5d") == [5, 1, 1, 0, 1, 3]


def test_a_beneficiary_with_two_kinds_of_medicaid_is_one(office: Office) -> None:
    who = office.person()
    for kind in ("msp", "ead"):
        application = office.file(kind, date(2025, 12, 4), who)
        office.decide(application, date(2025, 12, 10), kind=kind, until=DEC)
        codes = ("MSP-INCOME-OVER",) if kind == "msp" else ()
        office.decide(application, date(2026, 11, 12), *codes, kind=kind, month=DEC)
    assert lines(office.ep(), "5", "5a", "5b") == [1, 1, 0]


def test_moved_to_another_kind_of_medicaid_is_retained(office: Office) -> None:
    who = office.person()
    magi = office.file("magi", date(2025, 12, 4), who)
    office.decide(magi, date(2025, 12, 10), until=DEC)
    office.decide(magi, date(2026, 11, 12), "MAGI-INCOME-OVER", month=DEC)
    office.decide(office.file("ead", date(2026, 11, 2), who), date(2026, 11, 13), month=DEC)
    assert lines(office.ep(), "5", "5a", "5b") == [1, 0, 1]  # approved, but nothing granted
    ead = office.file("ead", date(2026, 11, 3), who)
    office.decide(ead, date(2026, 11, 14), month=DEC, until=date(2027, 12, 1))
    assert lines(office.ep(), "5", "5a", "5b") == [1, 1, 0]


def test_hearings_pending_more_than_90_days(office: Office) -> None:
    """By CMS's count of days, expedited ones too; day 90 itself is not "more than"."""
    last = NOVEMBER[1]
    office.hearing("msp", last - 90 * DAY)
    office.hearing("msp", last - 91 * DAY)
    office.hearing("magi", last - 91 * DAY, expedited=True)
    office.hearing("ead", last - 91 * DAY, "upheld", DEC)  # pending then
    office.hearing("ead", last - 91 * DAY, "dismissed", last)
    office.hearing("snap", last - 91 * DAY)
    assert lines(office.ep(), "8") == [3]


def test_community_engagement_at_renewal(office: Office) -> None:
    """Metrics 9 to 13, for periods that end on January 31, 2027."""
    february = date(2027, 2, 1)

    def renew(*codes: str, **said: object) -> Determination:
        application = office.file("magi", date(2026, 8, 4))
        office.decide(application, date(2026, 8, 10), until=february)
        return office.decide(application, date(2027, 1, 12), *codes, month=february, **said)  # type: ignore[arg-type]

    renew(trace=_engaged("excluded"))
    for way in ("hours_of_engagement", "hours_of_engagement", "hardship_offered"):
        renew(trace=_engaged("shown", _node("Month 2026-12", _node(way))))
    renew("MAGI-INCOME-OVER")
    names = ("9", "10", "11", "12", "13")
    assert lines(office.ep(JANUARY), *names) == [1, 2, 1, 0, 0]
    renew("MAGI-CE-NOT-MET")
    late = renew("MAGI-CE-NOT-ANSWERED")
    assert lines(office.ep(JANUARY), *names) == [1, 2, 1, 1, 0]  # not answered: still pending
    office.notify(late, date(2027, 1, 13), "termination", effective=february)
    assert lines(office.ep(JANUARY), "5b", "5c", *names) == [2, 1, 1, 2, 1, 1, 1]
    row = renew("MAGI-CE-NOT-SHOWN")
    assert lines(office.ep(JANUARY), *names) == [1, 2, 1, 1, 1]  # still pending: coverage goes on
    office.notify(row, date(2027, 1, 13), "termination", effective=february)
    form = office.ep(JANUARY)
    assert lines(form, *names) == [1, 2, 1, None, None]
    assert blanks(form)["12"] == "ce_reason_not_recorded"
    renew(fti=True)
    form = office.ep(JANUARY)
    assert lines(form, "5", "5a", *names) == [9, 5, *(None,) * 5]
    assert blanks(form)["9"] == "ce_not_readable"


# -- through the API ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        ("compliance?since=2026-01-01&until=2026-06-30", "period_too_long"),
        ("compliance?since=2026-02-01&until=2026-01-01", "since_after_until"),
        ("compliance?since=2099-01-01&until=2099-01-02", "period_not_over"),
        ("eligibility-processing?year=2099&month=1", "period_not_over"),
    ],
)
def test_a_period_that_cannot_be_reported_is_refused(
    api: TestClient, mint: Mint, asked: str, why: str
) -> None:
    supervisor = bearer(mint(sub="supervisor-0001", roles=("supervisor",)))
    for method in (api.get, api.post):
        refused = method(f"/v1/reports/{asked}", headers=supervisor)
        assert (refused.status_code, refused.json()["detail"]) == (422, why)
