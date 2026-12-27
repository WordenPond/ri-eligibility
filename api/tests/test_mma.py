"""Dual eligible status and the MMA file for CMS, against a synthetic CMS (#52)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import mma as cli
from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource
from app.facts import REGISTRY
from app.models.determinations import Determination
from app.models.person import IdentifierType, Person, SexAtBirth
from app.models.status import MedicareEntitlement, MedicarePart
from app.rules import (
    Criterion,
    EvaluationDates,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    rule,
)
from app.services.audit import default_audit_log
from app.services.deaths import Deaths
from app.services.determinations import DeterminationService
from app.services.dual_status import DualStatus, Institutional, dual_status
from app.services.evidence import EvidenceRepository, Provenance
from app.services.mma import (
    MmaFile,
    MmaFiles,
    MmaRecord,
    MmaRefusedError,
    SyntheticCms,
)
from app.services.person import DemographicsIn, NameIn, PersonService
from app.services.status import StatusEvidence
from tests.db_helpers import RegisterFacts
from tests.test_determinations import CITE, setup  # noqa: F401 (a fixture)

pytestmark = pytest.mark.db

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
MARCH, APRIL, MAY = date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)
SENT_ON = date(2026, 3, 10)
BORN = date(1950, 5, 1)
MBI = "1EG4TE5MK73"  # CMS's published sample MBI

Setup = tuple[DeterminationService, uuid.UUID]


@pytest.fixture(autouse=True)
def _facts(register_facts: RegisterFacts) -> None:
    register_facts(REGISTRY)


# -- the codes ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("msp", "full", "medicare", "code"),
    [
        ("qmb", False, True, DualStatus.QMB_ONLY),
        ("qmb", True, True, DualStatus.QMB_PLUS),
        ("slmb", False, True, DualStatus.SLMB_ONLY),
        ("slmb", True, True, DualStatus.SLMB_PLUS),
        ("qdwi", False, True, DualStatus.QDWI),
        ("qi", False, True, DualStatus.QI),
        (None, True, True, DualStatus.OTHER_FULL),
        # QI and QDWI exclude full Medicaid; if both are on record the full benefit is reported.
        ("qi", True, True, DualStatus.OTHER_FULL),
        ("qdwi", True, True, DualStatus.OTHER_FULL),
        # Nobody is dual without Medicare, nor without Medicaid of some kind.
        ("qmb", True, False, None),
        (None, True, False, None),
        (None, False, True, None),
        ("unknown", False, True, None),
    ],
)
def test_the_code_for_each_combination(
    msp: str | None, full: bool, medicare: bool, code: DualStatus | None
) -> None:
    """MAPD State User Guide v13.0 §5.7: 01-06 and 08, never 09 or 10."""
    assert dual_status(msp, full, medicare) == code


# -- on record ----------------------------------------------------------------------------


class Said(BaseModel):
    monthly_income: Decimal = Decimal("900")
    setting: str | None = None


def _registry() -> RuleRegistry:
    """A toy rule for each program whose segments decide dual status."""
    registry = RuleRegistry()
    for program in (Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID):

        @rule(
            id=f"toy.{program.value}",
            version=1,
            program=program,
            citation=CITE,
            effective=date(2020, 1, 1),
            relevant_date=RelevantDate.BENEFIT_MONTH,
            reasons={"TOY-01": "Income over the limit"},
            registry=registry,
        )
        def eligible(ctx: RuleContext, s: Said) -> Criterion:
            """Income is within the limit"""
            income = ctx.input("monthly_income", s.monthly_income, EvidenceSource.SELF_ATTESTED)
            limit = ctx.parameter("toy.income_limit")
            return ctx.compare(income, "<=", limit, reason_fail="TOY-01")

    return registry


@pytest.fixture
def service(setup: Setup) -> DeterminationService:  # noqa: F811
    return DeterminationService(setup[0].session, _registry())


def _grant(
    service: DeterminationService,
    person: uuid.UUID,
    program: Program,
    group: str,
    start: date,
    end: date | None,
    setting: str | None = None,
) -> Determination:
    row = service.determine(
        service.registry.select(f"toy.{program.value}", start.replace(day=1)),
        Said(setting=setting),
        person_id=person,
        dates=EvaluationDates(benefit_month=start.replace(day=1), application_date=start),
        evidence_as_of=datetime.now(UTC),
    )
    service.grant(row, start, end, group)
    service.session.commit()
    return row


def _person(
    session: Session,
    given: str,
    ssn: str | None = None,
    mbi: str | None = None,
    medicare: tuple[date, date | None] | None = (date(2015, 5, 1), None),
) -> uuid.UUID:
    people = PersonService(session)
    person = people.create_person(
        SELF,
        date(2020, 1, 1),
        NameIn(given_name=given, family_name="Synthética", middle_name="Q", suffix="Jr"),
        DemographicsIn(date_of_birth=BORN, sex_at_birth=SexAtBirth.FEMALE),
    )
    if ssn:
        people.add_identifier(person.id, IdentifierType.SSN, ssn, SELF, date(2020, 1, 1))
    if mbi:
        people.add_identifier(person.id, IdentifierType.MEDICARE_MBI, mbi, SELF, date(2020, 1, 1))
    if medicare:
        StatusEvidence(session).record_medicare(
            person.id, MedicarePart.A, SELF, medicare[0], medicare[1], premium_free=True
        )
    session.commit()
    return person.id


def test_the_monthly_file_has_everyone_dual_in_the_month(service: DeterminationService) -> None:
    session = service.session
    qmb_only = _person(session, "Ana", "900-11-0001", MBI)
    qmb_plus = _person(session, "Ben", "900-11-0002")
    other_full = _person(session, "Cal", "900-11-0003")
    ended = _person(session, "Dee", "900-11-0004")
    no_medicare = _person(session, "Eve", "900-11-0005", medicare=None)
    _grant(service, qmb_only, Program.MSP, "qmb", MARCH, None)
    _grant(service, qmb_plus, Program.MSP, "qmb", MARCH, None)
    _grant(service, qmb_plus, Program.NON_MAGI_MEDICAID, "ead", date(2026, 3, 31), APRIL)
    _grant(service, other_full, Program.MAGI_MEDICAID, "expansion_adult", MARCH, None)
    _grant(service, ended, Program.MSP, "slmb", date(2026, 1, 1), MARCH)
    _grant(service, no_medicare, Program.MAGI_MEDICAID, "expansion_adult", MARCH, None)

    cms = SyntheticCms()
    done = MmaFiles(session, cms).monthly(SENT_ON)

    (sent,) = cms.files
    assert (sent.kind, sent.created_on) == ("monthly", SENT_ON)
    assert {r.person_id: r.status for r in sent.records} == {
        qmb_only: DualStatus.QMB_ONLY,
        qmb_plus: DualStatus.QMB_PLUS,
        other_full: DualStatus.OTHER_FULL,
    }
    assert all(r.month == MARCH and r.eligible for r in sent.records)
    assert (done.records, done.ended, done.left_out, done.month) == (3, 0, 0, MARCH)
    record = next(r for r in sent.records if r.person_id == qmb_only)
    assert (record.mbi, record.ssn, record.sex) == (MBI, "900110001", "F")
    assert record.institutional is Institutional.NO
    # What CMS was told is in each person's accounting of disclosures; nothing about the others.
    disclosed = {
        e.resource_type
        for e in default_audit_log().access_history(qmb_only)
        if e.action.value == "read" and "given_name" in e.fields
    }
    assert disclosed >= {
        "person_name",
        "person_demographic",
        "person_identifier",
        "eligibility_segment",
        "medicare_entitlement",
    }
    assert not any("given_name" in e.fields for e in default_audit_log().access_history(ended))


def test_the_file_is_in_cms_layout() -> None:
    """MAPD State User Guide v13.0 §7, Tables 7-2 to 7-4: 180 bytes a record."""
    record = MmaRecord(
        person_id=uuid.uuid4(),
        month=MARCH,
        eligible=True,
        mbi=MBI,
        ssn="900110001",
        given_name="Anastasia-Maria",
        family_name="Synthética",
        middle_name="Q",
        suffix="Jr",
        sex="F",
        date_of_birth=BORN,
        status=DualStatus.QMB_PLUS,
        institutional=Institutional.INSTITUTION,
    )
    header, line, trailer = MmaFile("monthly", SENT_ON, (record,)).lines()
    assert all(len(r) == 180 for r in (header, line, trailer))
    assert header.rstrip() == "MMARI032026"
    assert trailer.rstrip() == "TRL00000001RI032026"
    assert line[0:3] == "DET"
    assert line[3:9] == "032026"
    assert line[9] == "Y"
    assert line[10:25] == "1EG4TE5MK73    "
    assert line[25] == "M"
    assert line[26:35] == "900110001"
    assert line[35:55] == " " * 20  # the State Medicaid ID is never sent
    assert line[55:67] == "Anastasia-Ma"  # first 12 letters
    assert line[67:87] == "Synthetica".ljust(20)  # plain ASCII
    assert line[87:102] == "Q".ljust(15)
    assert line[102:106] == "Jr  "
    assert line[106] == "F"
    assert line[107:115] == "05011950"
    assert line[115:117] == "02"
    assert line[117:120] == "99Y"  # FPL unknown, drug coverage unused, institutional
    assert line[120:].strip() == ""  # the LIS items and filler
    without = MmaRecord(**{**record.__dict__, "mbi": None, "ssn": None, "eligible": False})
    assert without.line()[9:35] == "N" + " " * 16 + "9" * 9


def test_someone_cms_couldnt_match_is_left_out_and_counted(service: DeterminationService) -> None:
    session = service.session
    nobody = Person()  # no name, birth date or number on record
    session.add(nobody)
    session.commit()
    StatusEvidence(session).record_medicare(nobody.id, MedicarePart.B, SELF, date(2015, 1, 1), None)
    no_number = _person(session, "Fay")  # neither SSN nor MBI: item 6 would reject it
    _grant(service, nobody.id, Program.MSP, "qi", MARCH, None)
    _grant(service, no_number, Program.MSP, "qi", MARCH, None)
    cms = SyntheticCms()
    done = MmaFiles(session, cms).monthly(SENT_ON)
    assert (done.records, done.left_out) == (0, 2)
    assert cms.files[0].records == ()


def test_institutional_status_only_for_a_full_dual_all_month_in_ltss(
    service: DeterminationService,
) -> None:
    session = service.session
    facility = _person(session, "Gus", "900-11-0007")
    home = _person(session, "Hal", "900-11-0008")
    part_month = _person(session, "Ida", "900-11-0009")
    partial = _person(session, "Jo", "900-11-0010")
    _grant(service, facility, Program.NON_MAGI_MEDICAID, "ltss", MARCH, None, "nursing_facility")
    _grant(service, home, Program.NON_MAGI_MEDICAID, "ltss", MARCH, None, "home_and_community")
    _grant(
        service,
        part_month,
        Program.NON_MAGI_MEDICAID,
        "ltss",
        date(2026, 3, 15),
        None,
        "nursing_facility",
    )
    _grant(service, partial, Program.MSP, "slmb", MARCH, None)
    cms = SyntheticCms()
    MmaFiles(session, cms).monthly(SENT_ON)
    assert {r.person_id: r.institutional for r in cms.files[0].records} == {
        facility: Institutional.INSTITUTION,
        home: Institutional.HOME_AND_COMMUNITY,
        part_month: Institutional.NO,
        partial: Institutional.NO,
    }


def test_a_merged_record_is_sent_once_as_the_surviving_person(
    service: DeterminationService,
) -> None:
    session = service.session
    kept = _person(session, "Kim", "900-11-0011", medicare=None)
    merged = _person(session, "Kim", None)  # Medicare and the grant are on this record
    _grant(service, merged, Program.MSP, "qmb", MARCH, None)
    PersonService(session).merge(merged, kept, "same person")
    session.commit()
    cms = SyntheticCms()
    MmaFiles(session, cms).monthly(SENT_ON)
    assert [(r.person_id, r.status) for r in cms.files[0].records] == [(kept, DualStatus.QMB_ONLY)]


def _last_run(session: Session) -> datetime:
    """The database's clock now: what a file made at this moment saw. The transaction ends, so
    what is recorded next is recorded later (``now()`` is a transaction's start)."""
    at: datetime = session.scalar(select(func.clock_timestamp()))  # type: ignore[assignment]
    session.commit()
    return at


def test_the_daily_file_has_each_month_that_changed_since_the_last(
    service: DeterminationService,
) -> None:
    session = service.session
    unchanged = _person(session, "Lee", "900-11-0012")
    upgraded = _person(session, "Max", "900-11-0013")
    stopped = _person(session, "Ned", "900-11-0014")
    _grant(service, unchanged, Program.MSP, "qmb", date(2026, 1, 1), None)
    _grant(service, upgraded, Program.MSP, "slmb", date(2026, 1, 1), None)
    _grant(service, stopped, Program.MSP, "qi", date(2026, 1, 1), None)
    since = _last_run(session)

    # Since then: full Medicaid back to February, and Ned's Medicare was found to end in January.
    _grant(service, upgraded, Program.MAGI_MEDICAID, "expansion_adult", date(2026, 2, 1), None)
    (part_a,) = session.scalars(
        select(MedicareEntitlement).where(MedicareEntitlement.person_id == stopped)
    )
    EvidenceRepository(session, MedicareEntitlement).correct(
        part_a.fact_id, SELF, valid_to=date(2026, 2, 1)
    )
    session.commit()

    cms = SyntheticCms()
    done = MmaFiles(session, cms).daily(since, SENT_ON)

    (sent,) = cms.files
    assert sent.kind == "daily"
    assert [(r.person_id, r.month, r.eligible, r.status) for r in sent.records] == sorted(
        [
            (upgraded, date(2026, 2, 1), True, DualStatus.SLMB_PLUS),
            (upgraded, MARCH, True, DualStatus.SLMB_PLUS),
            (stopped, date(2026, 2, 1), False, DualStatus.QI),
            (stopped, MARCH, False, DualStatus.QI),
        ],
        key=lambda r: (str(r[0]), r[1]),
    )
    assert (done.records, done.ended) == (4, 2)


def test_the_daily_file_goes_back_36_months_and_no_further(
    service: DeterminationService,
) -> None:
    session = service.session
    long_ago = _person(session, "Oz", "900-11-0015", medicare=(date(2010, 1, 1), None))
    since = _last_run(session)
    _grant(service, long_ago, Program.MSP, "qmb", date(2022, 1, 1), date(2023, 6, 1))
    cms = SyntheticCms()
    MmaFiles(session, cms).daily(since, SENT_ON)
    months = [r.month for r in cms.files[0].records]
    # March 2023 is 36 months before March 2026: the earliest CMS takes without the MMCO.
    assert months == [date(2023, m, 1) for m in (3, 4, 5)]


def test_a_daily_file_with_nothing_changed_is_empty(service: DeterminationService) -> None:
    session = service.session
    _grant(service, _person(session, "Pat", "900-11-0016"), Program.MSP, "qmb", MARCH, None)
    since = _last_run(session) + timedelta(seconds=1)
    cms = SyntheticCms()
    done = MmaFiles(session, cms).daily(since, SENT_ON)
    assert done.records == 0
    assert cms.files[0].lines()[-1].rstrip() == "TRL00000000RI032026"


def _die(session: Session, person: uuid.UUID, on: date) -> None:
    Deaths(session).record(person, on, "vital_records", EvidenceSource.DOCUMENT, SENT_ON)
    session.commit()


def test_nobody_is_dual_after_the_month_they_died_in(service: DeterminationService) -> None:
    session = service.session
    died_in_march = _person(session, "Ray", "900-11-0018")
    died_in_february = _person(session, "Sam", "900-11-0019")
    for person in (died_in_march, died_in_february):
        _grant(service, person, Program.MSP, "qmb", date(2026, 1, 1), None)
    _die(session, died_in_march, date(2026, 3, 2))
    _die(session, died_in_february, date(2026, 2, 28))
    cms = SyntheticCms()
    MmaFiles(session, cms).monthly(SENT_ON)
    assert [r.person_id for r in cms.files[0].records] == [died_in_march]


def test_a_death_recorded_since_the_last_file_ends_the_months_after_it(
    service: DeterminationService,
) -> None:
    """And a death retracted as reported in error brings them back."""
    session = service.session
    person = _person(session, "Tess", "900-11-0020")
    _grant(service, person, Program.MSP, "slmb", date(2026, 1, 1), None)
    since = _last_run(session)
    _die(session, person, date(2026, 1, 20))

    cms = SyntheticCms()
    MmaFiles(session, cms).daily(since, SENT_ON)
    assert [(r.month, r.eligible, r.status) for r in cms.files[0].records] == [
        (date(2026, 2, 1), False, DualStatus.SLMB_ONLY),
        (MARCH, False, DualStatus.SLMB_ONLY),
    ]

    since = _last_run(session)
    Deaths(session).retract(person, EvidenceSource.SSA_SVES, SENT_ON)
    session.commit()
    MmaFiles(session, cms).daily(since, SENT_ON)
    assert [(r.month, r.eligible) for r in cms.files[1].records] == [
        (date(2026, 2, 1), True),
        (MARCH, True),
    ]


# -- the synthetic CMS and the command ----------------------------------------------------


def _file(ssn: str | None) -> MmaFile:
    record = MmaRecord(
        uuid.uuid4(),
        MARCH,
        True,
        MBI,
        ssn,
        "Ana",
        "Synthetica",
        None,
        None,
        "U",
        BORN,
        DualStatus.QI,
        Institutional.NO,
    )
    return MmaFile("monthly", SENT_ON, (record,))


def test_the_synthetic_cms_takes_no_real_number_and_never_runs_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cms = SyntheticCms()
    assert cms.submit(_file("900110001")).accepted == 1
    for refused in ("123456789", None):  # a number outside the synthetic range, or none at all
        with pytest.raises(MmaRefusedError, match="synthetic Social Security"):
            cms.submit(_file(refused))
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    with pytest.raises(MmaRefusedError, match="production"):
        cms.submit(_file("900110001"))
    assert len(cms.files) == 1


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["weekly"],
        ["monthly", "2026-02-30"],
        ["monthly", "2026-03-01", "extra"],
        ["daily"],
        ["daily", "2026-03-01T00:00:00"],  # without its offset
        ["daily", "yesterday"],
    ],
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
    _grant(service, _person(session, "Quinn", "900-11-0017"), Program.MSP, "qmb", MARCH, None)
    capsys.readouterr()  # what setting up wrote
    assert cli.main(["monthly", "2026-03-10"]) == 0
    out = capsys.readouterr().out
    assert (
        "MMA monthly file for March 2026 (synthetic CMS): 1 records, 0 of them no longer dual, "
        "0 left out for want of a name, birth date or number"
    ) in out
    assert "Quinn" not in out
    assert cli.main(["daily", "2000-01-01T00:00:00+00:00", "2026-03-10"]) == 0
    assert "MMA daily file for March 2026" in capsys.readouterr().out
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    assert cli.main(["monthly"]) == 1
    assert "production" in capsys.readouterr().err
