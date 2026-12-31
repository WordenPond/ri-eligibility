"""Reports run to be submitted, CMS's three-month update, and copies that hide small counts (#334):
docs/architecture/reports.md. Every record is synthetic, and has no name."""

import csv
import io
import itertools
import uuid
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Purpose, acting_as
from app.core.auth import Role
from app.models.application import Application
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.report_run import ReportRun
from app.params import ParameterValue
from app.reports.eligibility_processing import eligibility_processing_update, outcomes_day
from app.reports.forms import FORMS
from app.reports.small_counts import Sum, hidden
from app.reports.worksheet import NOT_SHOWN, worksheet
from app.rules import Outcome
from app.schemas.reports import FigureOut, FormOut
from app.services.parameters import load_parameters
from app.services.report_requests import WORKER, ReportRequests
from tests.auth_helpers import bearer
from tests.db_helpers import DemoMode
from tests.figures import reviewed_figures
from tests.test_compliance_reports import JANUARY, _renewed
from tests.test_msp_applications import Mint
from tests.test_reports import (
    DEC,
    FIRST_QUARTER,
    JAN,
    LATER,
    NOVEMBER,
    Office,
    _engaged,
    at,
    counted,
    figures,
    lines,
    office,
    values,
    worked,
)

__all__ = ["figures", "office"]  # fixtures

NOT_ANSWERED = "MEDICAID-RENEWAL-NOT-ANSWERED"
FEBRUARY = date(2027, 2, 28)  # the last day of the third month after November


# -- which counts to hide -------------------------------------------------------------------------


def test_zero_and_large_counts_are_shown() -> None:
    sums = [Sum(("t",), ("a", "b"))]
    assert hidden({"t": 50, "a": 50, "b": 0}, sums, 10) == set()
    assert hidden({"t": 22, "a": 11, "b": 11}, sums, 10) == set()


def test_a_small_count_takes_another_with_it() -> None:
    """Alone, it is the total less the others. The smallest other goes, so the largest stay."""
    sums = [Sum(("t",), ("a", "b", "c"))]
    assert hidden({"t": 110, "a": 10, "b": 40, "c": 60}, sums, 10) == {"a", "b"}
    # Two small ones that add up to 10 or less are one small group.
    assert hidden({"t": 105, "a": 2, "b": 3, "c": 100}, sums, 10) == {"a", "b", "c"}


def test_what_no_line_counts_is_protected_too() -> None:
    """On time: 40 approved less 33 late is 7 people."""
    sums = [Sum(("approved",), ("late",), rest=True)]
    assert hidden({"approved": 40, "late": 33}, sums, 10) == {"late"}
    assert hidden({"approved": 40, "late": 20}, sums, 10) == set()


def test_what_several_sums_settle_together() -> None:
    """No single sum gives x away (each has two hidden), but the three together do."""
    sums = [Sum(("p",), ("x", "y")), Sum(("q",), ("y", "z")), Sum(("r",), ("x", "z"))]
    counts = {"p": 24, "q": 40, "r": 24, "x": 4, "y": 20, "z": 20}
    assert hidden(counts, sums, 10) == {"x", "y", "z", "p"}


def test_a_sum_with_a_blank_line_gives_nothing_away() -> None:
    assert hidden({"t": 50, "a": 5}, [Sum(("t",), ("a", "blank"))], 10) == {"a"}


@pytest.mark.parametrize("rest", [False, True])
def test_a_sum_that_does_not_hold_makes_no_copy(rest: bool) -> None:
    with pytest.raises(ValueError, match="is not the sum of"):
        hidden({"t": 50, "a": 60}, [Sum(("t",), ("a",), rest)], 10)


@settings(max_examples=150, deadline=None)
@given(st.lists(st.integers(0, 5), min_size=6, max_size=6))
def test_a_reader_cannot_work_out_a_small_count(cells: list[int]) -> None:
    """By trying tables: two rows of three with all their totals, small being 1 or 2. For each
    small count, another table fits what is shown and has another number there."""

    def table(inner: tuple[int, ...]) -> dict[str, int]:
        rows = {f"r{r}": sum(inner[3 * r : 3 * r + 3]) for r in range(2)}
        columns = {f"c{c}": inner[c] + inner[c + 3] for c in range(3)}
        return {f"x{i}": n for i, n in enumerate(inner)} | rows | columns | {"t": sum(inner)}

    sums = [Sum((f"r{r}",), tuple(f"x{3 * r + c}" for c in range(3))) for r in range(2)]
    sums += [Sum((f"c{c}",), (f"x{c}", f"x{c + 3}")) for c in range(3)]
    sums += [Sum(("t",), ("r0", "r1")), Sum(("t",), ("c0", "c1", "c2"))]
    true = table(tuple(cells))
    out = hidden(true, sums, 2)
    small = {line for line, n in true.items() if 1 <= n <= 2}
    assert small <= out
    unsettled = set(small)
    # Any other table that fits is proof, so it is enough to look near the true one.
    for change in itertools.product((0, -1, 1, -2, 2), repeat=6):
        inner = tuple(n + d for n, d in zip(cells, change, strict=True))
        if not unsettled:
            break
        if min(inner) >= 0:
            other = table(inner)
            if all(other[line] == n for line, n in true.items() if line not in out):
                unsettled -= {line for line in small if other[line] != true[line]}
    assert not unsettled, (true, out)


# -- the three-month update -----------------------------------------------------------------------


def _update(office: Office, period: tuple[date, date] = NOVEMBER) -> FormOut:
    return eligibility_processing_update(office.session, *period, LATER)


METRIC_5 = ("5", "5a", "5a(1)", "5a(2)", "5b", "5c", "5d")


def test_the_day_an_update_is_as_of() -> None:
    """CMS's own examples (specifications version 5, table 15)."""
    assert outcomes_day(date(2027, 6, 1)) == date(2027, 9, 30)
    assert outcomes_day(date(2027, 8, 1)) == date(2027, 11, 30)


@pytest.mark.db
def test_an_update_adds_the_outcomes_of_what_was_pending(office: Office) -> None:
    form = date(2026, 11, 20)
    _renewed(office, date(2026, 11, 30))  # ex parte, in the month
    _renewed(office, date(2026, 12, 20), form=form)
    _renewed(office, FEBRUARY, form=form)  # on the last day that counts
    _renewed(office, date(2027, 3, 1), form=form)  # the day after
    _renewed(office, date(2027, 1, 5), "MSP-INCOME-OVER", form=form)
    ended = _renewed(office, date(2026, 12, 28), NOT_ANSWERED, form=form)
    assert ended is not None
    office.notify(ended, date(2026, 12, 29), "termination", effective=JAN)
    _renewed(office, DEC)  # not begun by the end of the month: in neither report
    assert lines(office.ep(), *METRIC_5) == [6, 1, 1, 0, 0, 0, 5]
    updated = _update(office)
    assert lines(updated, *METRIC_5) == [6, 3, 1, 2, 1, 1, 1]
    assert (updated.report, updated.since, updated.until) == (
        "eligibility_processing_update",
        *NOVEMBER,
    )
    # The rest of the report is as of the end of the month, as it was.
    rest = ("1", "4", "6", "7", "8")
    assert lines(updated, *rest) == lines(office.ep(), *rest)


@pytest.mark.db
def test_an_update_keeps_the_first_outcome(office: Office) -> None:
    """Neither a form sent back once the coverage ended, nor a later change, is an update."""
    form = date(2026, 11, 20)

    def again(row: Determination | None, on: date, *codes: str) -> None:
        assert row is not None
        application = office.session.get_one(Application, row.application_id)
        office.decide(application, on, *codes, month=DEC)

    ended = _renewed(office, date(2026, 12, 10), NOT_ANSWERED, form=form)
    assert ended is not None
    office.notify(ended, date(2026, 12, 11), "termination", effective=JAN)
    again(ended, date(2027, 1, 20))  # reconsidered
    again(_renewed(office, date(2026, 12, 10), form=form), date(2027, 1, 20), "MSP-INCOME-OVER")
    # Final in the month itself, and changed after it.
    again(_renewed(office, date(2026, 11, 25)), date(2027, 1, 20), "MSP-INCOME-OVER")
    assert lines(_update(office), *METRIC_5) == [3, 2, 1, 1, 0, 1, 0]


@pytest.mark.db
def test_an_update_of_community_engagement(office: Office) -> None:
    """Metrics 9 to 13 follow the outcomes, for periods that end on January 31, 2027."""
    february = date(2027, 2, 1)
    for codes, trace in (((), _engaged("excluded")), (("MAGI-CE-NOT-MET",), None)):
        application = office.file("magi", date(2026, 8, 4))
        office.decide(application, date(2026, 8, 10), until=february)
        office.decide(application, date(2027, 1, 12), month=february, outcome=Outcome.UNKNOWN)
        office.decide(application, date(2027, 2, 12), *codes, month=february, trace=trace)
    names = ("5a", "5b", "5d", "9", "10", "11", "12", "13")
    assert lines(office.ep(JANUARY), *names) == [0, 0, 2, 0, 0, 0, 0, 0]
    assert lines(_update(office, JANUARY), *names) == [1, 1, 0, 1, 0, 0, 1, 0]


# -- every form's sums hold -----------------------------------------------------------------------


@pytest.mark.db
def test_the_sums_of_every_form_hold(office: Office) -> None:
    """On a busy month: a sum that didn't hold would refuse the copy (``hidden`` raises)."""
    for n, kind in enumerate(("snap", "magi", "ead", "msp") * 4):
        application = office.file(kind, date(2026, 11, 1 + n))
        codes = ("SNAP-GROSS-INCOME-OVER",) if kind == "snap" else ("MSP-INCOME-OVER",)
        granted = office.decide(application, date(2026, 11, 28), *(codes if n % 3 == 0 else ()))
        assert granted.outcome in (Outcome.PASS, Outcome.FAIL)
    late = office.file("snap", date(2026, 10, 1))
    office.decide(late, date(2026, 11, 28))
    for outcome in ("upheld", "reversed", "modified"):
        office.hearing("snap", date(2026, 11, 3), outcome, date(2026, 11, 20))
    _renewed(office, date(2026, 11, 20))
    _renewed(office, date(2026, 11, 20), "MSP-INCOME-OVER")
    _renewed(office, date(2026, 12, 20), form=date(2026, 11, 20))
    for name, form in FORMS.items():
        period = FIRST_QUARTER if name == "fns_366b" else NOVEMBER
        out = form.make(office.session, *period, LATER)
        found = values(out)
        checked = 0
        for s in form.sums:
            assert set(s.whole + s.parts) <= set(found), s
            told = [[found[x] for x in side] for side in (s.whole, s.parts)]
            if None in told[0] + told[1]:
                continue
            whole, parts = sum(told[0]), sum(told[1])
            assert whole >= parts if s.rest else whole == parts, (name, s)
            checked += whole > 0
        assert checked >= 2, name
        assert set(form.medians) | form.not_counts <= set(found)
        assert set(form.notes) <= set(out.explanations) | {"several_months"}
        shown = _rows(worksheet(_kept(out), 10))
        assert not [v for line, v in shown.items() if v.isdigit() and 1 <= int(v) <= 10], name


def _kept(out: FormOut) -> ReportRun:
    return ReportRun(
        id=uuid.uuid4(),
        report=out.report,
        demo=out.demo,
        content=out.model_dump(mode="json"),
        created_at=at(DEC),
    )


def _rows(written: str) -> dict[str, str]:
    rows = list(csv.reader(io.StringIO(written)))
    start = rows.index(["Line", "Title", "Value", "Note"])
    return {row[0]: row[2] for row in rows[start + 1 :]}


# -- worksheets -----------------------------------------------------------------------------------


def _form(report: str, **counts: Any) -> FormOut:
    return FormOut(
        report=report,
        since=NOVEMBER[0],
        until=NOVEMBER[1],
        as_of=at(DEC),
        demo=False,
        demo_decisions_left_out=3,
        disclaimer="Not a filing.",
        edition="E",
        source="https://example.gov",
        version=1,
        figures=[
            FigureOut(line=line, title=f"Title of {line}", value=value, note=note)
            for line, (value, note) in counts.items()
        ],
        explanations={"several_months": "Begun in 2026-10 (3), 2026-11 (40)."},
    )


def test_a_median_of_a_few_is_hidden_with_their_count() -> None:
    few = {"12a": (7.0, None), "9d": (4, None), "10d": (0, None), "11b": ("A", None)}
    written = _rows(worksheet(_kept(_form("performance_indicators", **few)), 10))
    assert written == {"12a": NOT_SHOWN, "9d": NOT_SHOWN, "10d": "0", "11b": "A"}
    many = few | {"9d": (30, None)}
    written = _rows(worksheet(_kept(_form("performance_indicators", **many)), 10))
    assert (written["12a"], written["9d"]) == ("7.0", "30")


def test_a_note_with_counts_is_only_in_the_agencys_copy() -> None:
    kept = _kept(_form("eligibility_processing", **{"6": ("2026-11", "several_months")}))
    assert "2026-10 (3)" in worksheet(kept, None)
    others = worksheet(kept, 10)
    assert "2026-10" not in others
    assert "begun in more than one month" in others
    assert _rows(others) == {"6": "2026-11"}


def test_a_line_the_form_does_not_describe_makes_no_copy() -> None:
    kept = _kept(_form("eligibility_processing", **{"5": (1.5, None)}))
    with pytest.raises(ValueError, match="line 5 is not a count"):
        worksheet(kept, 10)


# -- through the API ------------------------------------------------------------------------------

RUNS = "/v1/reports/runs"


@pytest.fixture
def supervisor(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="supervisor-0001", roles=("supervisor",)))


@pytest.fixture
def small(owner_session: Session, figures: list[ParameterValue]) -> None:
    """The largest count not to show, reviewed, beside the figures ``office`` loads."""
    load_parameters(
        owner_session, [*figures, *(v for v in reviewed_figures() if v.parameter_id == SMALL)]
    )
    owner_session.commit()


SMALL = "reporting.small_count"


def _ran(api: TestClient, who: dict[str, str], said: dict[str, Any]) -> dict[str, Any]:
    """Ask for a run, let the worker count and keep it, and read it."""
    made = api.post(RUNS, headers=who, json=said)
    assert made.status_code == 202, made.text
    request = made.json()
    assert (request["state"], request["run"]) == ("preparing", None)
    assert worked() == 1
    done = api.get(f"/v1/reports/requests/{request['id']}", headers=who).json()
    assert done["state"] == "counted", done
    found: dict[str, Any] = api.get(f"{RUNS}/{done['run']}", headers=who).json()
    return found


def _run(api: TestClient, who: dict[str, str], **asked: Any) -> dict[str, Any]:
    return _ran(api, who, {"report": "fns_366b", "fiscal_year": 2026} | asked)


def _past(api: TestClient, who: dict[str, str], month: int = 1, **asked: Any) -> dict[str, Any]:
    return _ran(
        api, who, {"report": "eligibility_processing", "year": 2026, "month": month} | asked
    )


@pytest.mark.db
def test_only_supervisors_run_and_read_them(
    api: TestClient, mint: Mint, supervisor: dict[str, str], small: None, db_session: Session
) -> None:
    made = _run(api, supervisor, quarter=1)
    asked = {"report": "fns_366b", "fiscal_year": 2026, "quarter": 1}
    urls = (RUNS, f"{RUNS}/{made['id']}", f"{RUNS}/{made['id']}/worksheet")
    assert api.post(RUNS, json=asked).status_code == 401
    for role in Role:
        who = bearer(mint(sub=f"{role}-0001", roles=(role.value,)))
        ok = role is Role.SUPERVISOR
        assert api.post(RUNS, headers=who, json=asked).status_code == (202 if ok else 403), role
        for url in urls:
            assert api.get(url, headers=who).status_code == (200 if ok else 403), (role, url)


@pytest.mark.db
def test_a_run_stays_as_it_was(
    api: TestClient, supervisor: dict[str, str], office: Office, small: None, db_session: Session
) -> None:
    """What is recorded later changes the live report, never the one that was submitted."""
    application = office.file("snap", date(2025, 11, 3))
    made = _run(api, supervisor, quarter=1)
    assert (made["since"], made["until"]) == ("2025-10-01", "2025-12-31")
    assert (made["run_by"], made["demo"], made["updates"]) == ("supervisor-0001", False, None)
    office.decide(application, date(2025, 11, 5))
    live = counted(api, supervisor, "/v1/reports/fns-366b?fiscal_year=2026&quarter=1").json()
    kept = api.get(f"{RUNS}/{made['id']}", headers=supervisor).json()
    assert kept == made

    def first(form: dict[str, Any]) -> Any:
        return next(f["value"] for f in form["figures"] if f["line"] == "3(a)")

    assert (first(live), first(kept["form"])) == (1, 0)
    for change in ("UPDATE report_run SET demo = true", "DELETE FROM report_run"):
        with pytest.raises(DBAPIError):
            db_session.execute(text(change))
        db_session.rollback()


@pytest.mark.db
def test_the_owner_cannot_change_a_run_either(
    api: TestClient, supervisor: dict[str, str], owner_session: Session, db_session: Session
) -> None:
    _run(api, supervisor, quarter=1)
    for change in ("UPDATE report_run SET demo = true", "DELETE FROM report_run"):
        with pytest.raises(DBAPIError, match=r"immutable|insert-only|append-only"):
            owner_session.execute(text(change))
        owner_session.rollback()


@pytest.mark.db
def test_the_update_takes_the_place_of_the_months_report(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    month = _past(api, supervisor)
    updated = _past(api, supervisor, report="eligibility_processing_update", updates=month["id"])
    assert updated["updates"] == month["id"]
    written = api.get(f"{RUNS}/{updated['id']}/worksheet?copy=agency", headers=supervisor).text
    assert ["In place of run", month["id"]] in list(csv.reader(io.StringIO(written)))
    corrected = _past(api, supervisor, updates=month["id"])
    assert corrected["updates"] == month["id"]
    for wrong in (
        {"report": "eligibility_processing", "month": 2, "updates": month["id"]},
        {"report": "performance_indicators", "month": 1, "updates": month["id"]},
        {"report": "eligibility_processing", "month": 1, "updates": updated["id"]},
    ):
        refused = api.post(RUNS, headers=supervisor, json={"year": 2026} | wrong)
        assert (refused.status_code, refused.json()["detail"]) == (422, "updates_another_report")
    assert len(db_session.scalars(select(ReportRun)).all()) == 3


@pytest.mark.db
def test_the_worker_checks_again_what_a_run_takes_the_place_of(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    """The API refuses at once what it can see is wrong. The worker keeps what it counted, so it
    checks again: a run it would keep in place of another report is refused, and nothing kept."""
    month = _past(api, supervisor)
    with acting_as(replace(WORKER, actor_id="supervisor-0001")):
        asked = ReportRequests(db_session).ask(
            "eligibility_processing",
            date(2026, 2, 1),
            date(2026, 2, 28),
            "supervisor-0001",
            keep=True,
            updates=uuid.UUID(month["id"]),
        )
    db_session.commit()
    assert worked() == 1
    done = api.get(f"/v1/reports/requests/{asked.id}", headers=supervisor).json()
    assert (done["state"], done["refused"], done["run"]) == (
        "refused",
        "updates_another_report",
        None,
    )
    assert len(db_session.scalars(select(ReportRun)).all()) == 1


@pytest.mark.db
def test_the_list_is_newest_first_in_pages(
    api: TestClient,
    supervisor: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.routes.reports.PAGE", 2)
    made = [_past(api, supervisor, month)["id"] for month in (1, 2, 3)]
    first = api.get(RUNS, headers=supervisor).json()
    assert ([r["id"] for r in first["runs"]], first["more"]) == ([made[2], made[1]], True)
    assert "form" not in first["runs"][0]
    rest = api.get(f"{RUNS}?before={made[1]}", headers=supervisor).json()
    assert ([r["id"] for r in rest["runs"]], rest["more"]) == ([made[0]], False)


@pytest.mark.db
def test_what_is_not_there_or_not_over_is_refused(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    nobody = uuid.uuid4()
    for url in (f"{RUNS}/{nobody}", f"{RUNS}/{nobody}/worksheet", f"{RUNS}?before={nobody}"):
        assert api.get(url, headers=supervisor).status_code == 404
    january = {"report": "eligibility_processing", "year": 2026, "month": 1}
    for asked, code, why in (
        (january | {"updates": str(nobody)}, 404, "run_not_found"),
        (january | {"year": 2099}, 422, "period_not_over"),
        ({"report": "fns_366b", "fiscal_year": 2099, "quarter": 1}, 422, "period_not_over"),
        (january | {"as_of": "2026-03-01T00:00:00"}, 422, "as_of_needs_offset"),
        # The month is over, but not the third one after it: April ends at 4:00 a.m. UTC.
        (
            january | {"report": "eligibility_processing_update", "as_of": "2026-05-01T03:59:59Z"},
            422,
            "period_not_over",
        ),
    ):
        refused = api.post(RUNS, headers=supervisor, json=asked)
        assert (refused.status_code, refused.json()["detail"]) == (code, why)
    url = "/v1/reports/eligibility-processing-update?year=2026&month=1&as_of=2026-05-01T0"
    assert api.get(f"{url}3:59:59Z", headers=supervisor).status_code == 422
    assert api.get(f"{url}4:00:00Z", headers=supervisor).status_code == 404  # not counted yet
    assert counted(api, supervisor, f"{url}4:00:00Z").status_code == 200
    assert api.post(RUNS, headers=supervisor, json={"report": "caseload"}).status_code == 422


@pytest.mark.db
def test_the_agencys_copy_and_one_for_others(
    api: TestClient, supervisor: dict[str, str], office: Office, small: None, db_session: Session
) -> None:
    for _ in range(12):
        office.decide(office.file("snap", date(2025, 11, 3)), date(2025, 11, 5))
    for _ in range(3):
        office.decide(
            office.file("snap", date(2025, 11, 3)), date(2025, 11, 5), "SNAP-GROSS-INCOME-OVER"
        )
    made = _run(api, supervisor, quarter=1)
    url = f"{RUNS}/{made['id']}/worksheet"
    agency = api.get(f"{url}?copy=agency", headers=supervisor)
    assert agency.headers["content-type"] == "text/csv; charset=utf-8"
    assert agency.headers["content-disposition"] == (
        'attachment; filename="fns_366b-2025-10-01-agency.csv"'
    )
    whole = _rows(agency.text)
    assert (whole["3(a)"], whole["3(b)"], whole["3(c)"]) == ("12", "3", "15")
    others = api.get(url, headers=supervisor)  # what is given unless asked
    assert "Counts of 1 to 10 are not shown" in others.text
    shown = _rows(others.text)
    # Two of the three go: with one shown beside the total, the other could be worked out.
    assert (shown["3(a)"], shown["3(b)"], shown["3(c)"]) == (NOT_SHOWN, NOT_SHOWN, "15")
    assert shown["4(a)"] == "0"
    for copy in (agency.text, others.text):
        assert "not an official State product" in copy
        assert made["id"] in copy
        assert "DEMO" not in copy


@pytest.mark.db
@pytest.mark.usefixtures("empty_stores")
def test_no_copy_for_others_until_the_figure_is_reviewed(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    made = _run(api, supervisor, quarter=1)
    url = f"{RUNS}/{made['id']}/worksheet"
    refused = api.get(url, headers=supervisor)
    assert (refused.status_code, refused.json()["detail"]) == (409, "small_count_not_reviewed")
    assert api.get(f"{url}?copy=agency", headers=supervisor).status_code == 200


@pytest.mark.db
def test_a_run_in_demo_mode_is_labeled_for_good(
    api: TestClient, supervisor: dict[str, str], db_session: Session, demo_mode: DemoMode
) -> None:
    demo_mode(True)
    made = _past(api, supervisor)
    assert made["demo"] is True
    demo_mode(False)
    assert api.get(f"{RUNS}/{made['id']}", headers=supervisor).json()["demo"] is True
    written = api.get(f"{RUNS}/{made['id']}/worksheet?copy=agency", headers=supervisor).text
    assert written.startswith("DEMO: run on figures nobody has reviewed. Not to be submitted.")
    # A real one never takes the place of a demo.
    said = {"report": "eligibility_processing", "year": 2026, "month": 1, "updates": made["id"]}
    assert api.post(RUNS, headers=supervisor, json=said).status_code == 422


@pytest.mark.db
def test_every_use_is_recorded_with_nobody_in_it(
    api: TestClient, supervisor: dict[str, str], db_session: Session
) -> None:
    asked = supervisor | {"X-Purpose-Of-Use": "eligibility_determination"}
    made = _run(api, asked, quarter=1)
    for url in (RUNS, f"{RUNS}/{made['id']}", f"{RUNS}/{made['id']}/worksheet?copy=agency"):
        assert api.get(url, headers=asked).status_code == 200
    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.resource_type == "report_run").order_by(AuditEvent.seq)
    ).all()
    assert [(e.action, e.fields) for e in events] == [
        (AuditAction.CREATE, ["fns_366b"]),  # by the worker, for the supervisor
        (AuditAction.READ, ["fns_366b"]),  # read once kept
        (AuditAction.READ, []),
        (AuditAction.READ, ["fns_366b"]),
        (AuditAction.READ, ["fns_366b", "copy:agency"]),
    ]
    for event in events:
        assert event.resource_ids == [uuid.UUID(made["id"])]
        assert (event.purpose, event.subject_person_ids) == (Purpose.REPORTING, [])
