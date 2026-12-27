"""The State buy-in exchange with CMS, against a synthetic CMS (#52):
docs/architecture/buy-in.md."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app import buy_in as cli
from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.models.status import MedicarePart
from app.rules import Program
from app.rules.programs.snap.certification import add_months
from app.services.buy_in import (
    Agency,
    BuyInExchange,
    BuyInFile,
    BuyInRecord,
    Change,
    Transaction,
    biec_change,
    changes,
    weekdays_after,
)
from app.services.deaths import Deaths
from app.services.determinations import DeterminationService
from app.services.mma import MmaRefusedError, SyntheticCms
from app.services.status import StatusEvidence
from tests.db_helpers import RegisterFacts
from tests.test_determinations import setup  # noqa: F401 (a fixture)
from tests.test_mma import MBI, SELF, _grant, _last_run, _person, service

pytestmark = pytest.mark.db
__all__ = ["service"]  # a fixture, used by name

A, B = Agency.PART_A, Agency.PART_B
JAN = date(2026, 1, 1)
MONTHS = [add_months(JAN, n) for n in range(6)]  # January to June; "next month" is June
CURRENT = date(2026, 5, 1)  # May


def _never(_: date) -> bool:
    return False


def _cover(spec: str, biec: str = "P") -> list[str | None]:
    """One character a month from January: ``x`` covered, ``.`` not."""
    return [biec if c == "x" else None for c in spec]


@pytest.fixture(autouse=True)
def _facts(register_facts: RegisterFacts) -> None:
    register_facts(REGISTRY)


# -- what changed, month by month ---------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "now", "expected"),
    [
        # Nothing changed, nothing sent.
        ("..xxxx", "..xxxx", []),
        # Coverage from March on: an accretion dated its first month (ch. 2 §2.5.1.2).
        ("......", "..xxxx", [Change(Transaction.ACCRETION, date(2026, 3, 1))]),
        # Starting next month, as a QMB does the month after the decision.
        ("......", ".....x", [Change(Transaction.ACCRETION, date(2026, 6, 1))]),
        # Wholly in the past: a closed period, first and last months (ch. 3 §3.3.2 item 13).
        (
            "......",
            ".xx...",
            [Change(Transaction.CLOSED_PERIOD, date(2026, 2, 1), date(2026, 3, 1))],
        ),
        # The start moved back on a record still open: an earlier accretion (ch. 2 §2.7.1.1).
        ("...xxx", ".xxxxx", [Change(Transaction.ACCRETION, date(2026, 2, 1))]),
        # Moved back on a closed one: the months before it as a closed period of their own.
        (
            "...xx.",
            ".xxxx.",
            [Change(Transaction.CLOSED_PERIOD, date(2026, 2, 1), date(2026, 3, 1))],
        ),
        # Ended after April: a deletion dated the last month covered, which Part B takes back
        # to the second month before the current one (42 CFR 407.48(c)).
        ("..xxxx", "..xx..", [Change(Transaction.DELETION, date(2026, 4, 1))]),
        ("..xxxx", "......", [Change(Transaction.DELETION, date(2026, 3, 1))]),
        # Months taken away in the middle of coverage that goes on: delete and accrete again.
        (
            "xxxxxx",
            "xxx.xx",
            [
                Change(Transaction.DELETION, date(2026, 3, 1)),
                Change(Transaction.ACCRETION, date(2026, 5, 1)),
            ],
        ),
        # Too far back for a deletion: nothing can be sent.
        ("xxxxxx", "x.xxxx", []),
        # A closed period already sent is never shortened (CMS: 20XX, no open record).
        ("xxx...", "xx....", []),
    ],
)
def test_part_b_changes(before: str, now: str, expected: list[Change]) -> None:
    assert changes(B, MONTHS, _cover(before), _cover(now), CURRENT, _never) == expected


def test_a_part_a_deletion_is_never_before_the_current_month() -> None:
    """Part A coverage ends with the month CMS receives the notice (42 CFR 406.26(c)(2))."""
    before, now = _cover("..xxxx", ""), _cover("..xx..", "")
    assert changes(A, MONTHS, before, now, CURRENT, _never) == [
        Change(Transaction.DELETION, CURRENT)
    ]


def test_coverage_that_stops_at_a_death_is_deleted_from_the_month_of_death() -> None:
    """Code 53, dated the month of death, however long ago (ch. 4 p. 37; ch. 2 §2.7.1.2)."""
    died_in_february = date(2026, 2, 1).__eq__
    before, now = _cover("xxxxxx", ""), _cover("xx....", "")
    for agency in (A, B):
        assert changes(agency, MONTHS, before, now, CURRENT, died_in_february) == [
            Change(Transaction.DEATH, date(2026, 2, 1))
        ]


# -- the buy-in eligibility code --------------------------------------------------------------

MONDAY = datetime(2026, 12, 7, 9, tzinfo=UTC)


def test_weekdays_skip_weekends() -> None:
    assert weekdays_after(MONDAY, 7) == datetime(2026, 12, 16, 9, tzinfo=UTC)  # a Wednesday
    assert weekdays_after(datetime(2026, 12, 11, 9, tzinfo=UTC), 1) == datetime(
        2026, 12, 14, 9, tzinfo=UTC
    )


def test_the_biec_follows_the_accretion_seven_weekdays_later() -> None:
    """The accretion goes out with no BIEC; the 99 adding it once 7 weekdays passed (ch. 2
    §2.5.3.1; tip sheet of 2020-09-28)."""
    open_, due = _cover("..xxxx", "L"), datetime(2026, 12, 16, 9, tzinfo=UTC)
    day = timedelta(days=1)
    # The run that accretes it sends no 99.
    assert biec_change(_cover("......"), open_, MONDAY - day, MONDAY + day, MONDAY) is None
    # Not yet due.
    assert biec_change(open_, open_, MONDAY, due - day, MONDAY) is None
    # The run that passes the day it is due.
    assert biec_change(open_, open_, due - day, due, MONDAY) == Change(
        Transaction.CHANGE, None, biec="L"
    )
    # After that, only for a change of group.
    assert biec_change(open_, open_, due, due + day, MONDAY) is None
    assert biec_change(_cover("..xxxx", "P"), open_, due, due + day, MONDAY) == Change(
        Transaction.CHANGE, None, biec="L"
    )
    # A group changing while the first 99 waits: that one will carry the new group.
    assert biec_change(_cover("..xxxx", "P"), open_, MONDAY, due - day, MONDAY) is None
    # Nothing open, nothing to change.
    assert biec_change(open_, _cover("..xx.."), due, due + day, MONDAY) is None


# -- on record ----------------------------------------------------------------------------


def _months_from(at: datetime) -> tuple[date, date]:
    current = at.date().replace(day=1)
    return current, add_months(current, 1)


def test_an_msp_member_is_accreted_then_given_the_biec(service: DeterminationService) -> None:
    session = service.session
    ana = _person(session, "Ana", "900-11-0101", MBI)
    since = _last_run(session)
    current, _ = _months_from(since)
    _grant(service, ana, Program.MSP, "slmb", current, None)
    cms = SyntheticCms()
    until = _last_run(session)

    done = BuyInExchange(session, cms).daily(since, until)

    (sent,) = cms.buy_in_files  # premium-free Part A: no Part A buy-in, and SLMB never has one
    assert sent.agency is Agency.PART_B
    (record,) = sent.records
    assert (record.change, record.client_id[:2]) == (
        Change(Transaction.ACCRETION, current),
        "RI",
    )
    assert done.sent == {"410-61": 1} and done.left_out == 0
    # The next run sends nothing until the 99 is due, and then the 99.
    nothing = BuyInExchange(session, SyntheticCms()).daily(until, until + timedelta(days=1))
    assert nothing.sent == {}
    later = SyntheticCms()
    due = weekdays_after(until, 7)
    BuyInExchange(session, later).daily(due - timedelta(days=1), due + timedelta(minutes=1))
    (change,) = later.buy_in_files[0].records
    assert change.change == Change(Transaction.CHANGE, None, biec="L")


def test_a_qmb_with_premium_part_a_is_in_both(service: DeterminationService) -> None:
    session = service.session
    ben = _person(session, "Ben", "900-11-0102", MBI, medicare=None)
    StatusEvidence(session).record_medicare(
        ben, MedicarePart.A, SELF, date(2015, 5, 1), None, premium_free=False
    )
    session.commit()
    since = _last_run(session)
    _, next_month = _months_from(since)
    _grant(service, ben, Program.MSP, "qmb", next_month, None)  # QMB starts next month
    cms = SyntheticCms()
    done = BuyInExchange(session, cms).daily(since, _last_run(session))
    assert [f.agency for f in cms.buy_in_files] == [Agency.PART_B, Agency.PART_A]
    assert all(
        f.records[0].change == Change(Transaction.ACCRETION, next_month) for f in cms.buy_in_files
    )
    assert done.sent == {"410-61": 1, "S41-61": 1}


def test_a_death_deletes_from_its_month(service: DeterminationService) -> None:
    session = service.session
    cal = _person(session, "Cal", "900-11-0103", MBI)
    first = _last_run(session)
    current, _ = _months_from(first)
    _grant(service, cal, Program.MSP, "qi", add_months(current, -3), None)
    since = _last_run(session)
    died = add_months(current, -2) + timedelta(days=9)
    Deaths(session).record(cal, died, "ssa", EvidenceSource.SSA_SVES, since.date())
    session.commit()
    cms = SyntheticCms()
    BuyInExchange(session, cms).daily(since, _last_run(session))
    (record,) = cms.buy_in_files[0].records
    assert record.change == Change(Transaction.DEATH, died.replace(day=1))


def test_who_cms_couldnt_match_is_left_out(service: DeterminationService) -> None:
    """No Medicare number: CMS matches on it (ch. 3 §3.4.1)."""
    session = service.session
    dee = _person(session, "Dee", "900-11-0104")
    since = _last_run(session)
    current, _ = _months_from(since)
    _grant(service, dee, Program.MSP, "qmb", current, None)
    cms = SyntheticCms()
    done = BuyInExchange(session, cms).daily(since, _last_run(session))
    assert (cms.buy_in_files, done.left_out) == ([], 1)


def test_biec_sends_every_open_part_b_record(service: DeterminationService) -> None:
    session = service.session
    eve = _person(session, "Eve", "900-11-0105", MBI)
    fay = _person(session, "Fay", "900-11-0106")
    now = _last_run(session)
    _, next_month = _months_from(now)
    _grant(service, eve, Program.MSP, "qi", next_month, None)
    _grant(service, fay, Program.MSP, "qdwi", next_month, None)  # no BIEC, no buy-in
    cms = SyntheticCms()
    done = BuyInExchange(session, cms).biec(_last_run(session))
    (record,) = cms.buy_in_files[0].records
    assert (record.person_id, record.change) == (eve, Change(Transaction.CHANGE, None, biec="U"))
    assert done.sent == {"410-99": 1}


# -- the file ---------------------------------------------------------------------------------


def _record(ssn: str | None = "900110001", change: Change | None = None) -> BuyInRecord:
    return BuyInRecord(
        person_id=uuid.uuid4(),
        agency=Agency.PART_B,
        change=change or Change(Transaction.CLOSED_PERIOD, date(2026, 2, 1), date(2026, 3, 1)),
        mbi=MBI,
        family_name="O'Synthé-tica St.",
        suffix="Jr",
        given_name="Ana",
        middle_name="quinn",
        sex="F",
        date_of_birth=date(1950, 5, 1),
        ssn=ssn,
        client_id="RI0000000001",
    )


def test_the_file_is_in_cms_layout() -> None:
    """CMS Pub. 100-24 ch. 3 §3.3: 120 positions a record."""
    lines = BuyInFile(Agency.PART_B, date(2026, 3, 10), (_record(),)).lines()
    assert {len(line) for line in lines} == {120}
    header, detail, trailer = lines
    assert (header[0:4], header[5:13], header[72:75], header[75]) == (
        "TEST",
        "20260310",
        "410",
        "H",
    )
    assert detail[0:12] == MBI.ljust(12)
    assert detail[12:36] == "O'SYNTHE-TICA ST JR".ljust(24)
    assert (detail[36:51], detail[51], detail[52]) == ("ANA".ljust(15), "Q", "F")
    assert (detail[53:61], detail[61:70], detail[70:72]) == ("19500501", "900110001", "  ")
    assert (detail[72:75], detail[75:77], detail[82:88], detail[88:94]) == (
        "410",
        "75",
        "202602",
        "202603",
    )
    assert detail[100:120] == "RI0000000001".ljust(20)
    # The bill month is two months on; the count is seven digits, zero-filled (§3.3.3).
    assert (trailer[72:75], trailer[75], trailer[81:87], trailer[88:95]) == (
        "410",
        "T",
        "202605",
        "0000001",
    )
    change = _record(None, Change(Transaction.CHANGE, None, biec="P")).line()
    assert (change[61:70], change[70:72], change[75:77], change[82:94]) == (
        " " * 9,
        "P ",
        "99",
        " " * 12,
    )


def test_the_synthetic_cms_takes_no_real_number(monkeypatch: pytest.MonkeyPatch) -> None:
    cms = SyntheticCms()
    assert cms.submit_buy_in(BuyInFile(B, JAN, (_record(),))).accepted == 1
    for refused in ("123456789", None):
        with pytest.raises(MmaRefusedError, match="synthetic Social Security"):
            cms.submit_buy_in(BuyInFile(B, JAN, (_record(refused),)))
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    with pytest.raises(MmaRefusedError, match="production"):
        cms.submit_buy_in(BuyInFile(B, JAN, (_record(),)))


# -- the command ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [[], ["weekly"], ["daily"], ["daily", "2026-03-01T00:00:00"], ["daily", "x"], ["biec", "x"]],
)
def test_the_command_refuses_what_it_cant_read(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == 2
    assert "usage" in capsys.readouterr().err


def test_the_command_prints_counts_only(
    service: DeterminationService,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = service.session
    quinn = _person(session, "Quinn", "900-11-0117", MBI)
    _grant(service, quinn, Program.MSP, "qmb", _months_from(_last_run(session))[1], None)
    capsys.readouterr()
    assert cli.main(["daily", "2000-01-01T00:00:00+00:00"]) == 0
    out = capsys.readouterr().out
    assert "Buy-in daily exchange (synthetic CMS): 1 records (410-61: 1), 0 people left out" in out
    assert "Quinn" not in out
    assert cli.main(["biec"]) == 0
    assert "Buy-in biec exchange (synthetic CMS): 1 records (410-99: 1)" in capsys.readouterr().out
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    assert cli.main(["biec"]) == 1
    assert "production" in capsys.readouterr().err
