"""The T-MSIS Eligible file (#50), written from coverage granted through the API.

Each record is read back at the positions CMS's Data Guide gives (api/app/tmsis/layout.json), so
what is checked is what CMS would read. The policy figures are loaded as if a person had reviewed
them, in the test database only.
"""

import logging
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, Purpose
from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.audit import AuditEvent
from app.models.person import IdentifierType
from app.models.tmsis import MsisCase, MsisId
from app.notices.snap import RHODE_ISLAND
from app.services import medicare_number
from app.services.audit import default_audit_log
from app.services.evidence import Provenance
from app.services.number_limit import answered
from app.services.person import PersonService
from app.tmsis import __main__ as cli
from app.tmsis.eligible import EligibleFile, EligibleRefusedError
from app.tmsis.layout import LayoutError, layout
from tests import test_ltss_applications as ltss
from tests import test_magi_applications as magi
from tests import test_msp_applications as msp
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all

pytestmark = pytest.mark.db

NOVEMBER = date(2026, 11, 1)
MADE = date(2026, 12, 2)
# A Medicare Beneficiary Identifier in the format CMS publishes (its own example), tied to nobody.
MBI = "1EG4TE5MK73"

reviewed = magi.reviewed
registered = magi.registered
worker = magi.worker


def fields(line: str) -> dict[str, str]:
    """A record by element name, read at the Data Guide's positions, blanks stripped."""
    segment = layout()[line[:8]]
    assert len(line) == segment.length == 1000
    return {e.name: line[e.start - 1 : e.stop].strip() for e in segment.elements}


def records(lines: list[str], record_id: str) -> list[dict[str, str]]:
    return [fields(line) for line in lines if line.startswith(record_id)]


def written(db_session: Session, month: date = NOVEMBER, today: date = MADE) -> Any:
    run = EligibleFile(db_session).write(month, today)
    db_session.commit()
    return run


def family(api: TestClient, worker: dict[str, str], db_session: Session) -> dict[str, str]:
    """The MAGI family of four, decided and granted for November 2026."""
    created = magi.file(api, worker, magi.body())
    verify_all(db_session)
    out = magi.decided(api, worker, created["application_id"])
    assert len(out["granted"]) == 4
    return magi.ids(created)


def test_a_magi_family_is_reported_in_its_groups(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    family(api, worker, db_session)
    run = written(db_session)
    header = fields(run.lines[0])
    assert header | {"DATE-FILE-CREATED": ""} == header | {
        "RECORD-ID": "ELG00001",
        "DATA-DICTIONARY-VERSION": "v4.0.0",
        "SUBMISSION-TRANSACTION-TYPE": "C",
        "FILE-ENCODING-SPECIFICATION": "FLF",
        "DATA-MAPPING-DOCUMENT-VERSION": "4.0.42",
        "FILE-NAME": "ELIGIBLE",
        "SUBMITTING-STATE": "44",
        "DATE-FILE-CREATED": "",
        "START-OF-TIME-PERIOD": "20261101",
        "END-OF-TIME-PERIOD": "20261130",
        "FILE-STATUS-INDICATOR": "T",
        "SSN-INDICATOR": "0",
        "TOT-REC-CNT": f"{len(run.lines) - 1:011d}",
        "FILE-SUBMISSION-METHOD": "01",
        "SEQUENCE-NUMBER": "1",
    }
    assert header["DATE-FILE-CREATED"] == "20261202"
    assert run.people == 4 and not run.left_out
    people = records(run.lines, "ELG00002")
    assert len({p["MSIS-IDENTIFICATION-NUM"] for p in people}) == 4
    assert all(p["MSIS-IDENTIFICATION-NUM"].startswith("RI") for p in people)
    determinants = records(run.lines, "ELG00005")
    assert sorted(d["ELIGIBILITY-GROUP"] for d in determinants) == ["01", "01", "07", "07"]
    for d in determinants:
        assert d["ELIGIBILITY-DETERMINANT-EFF-DATE"] == "20261101"
        assert d["ELIGIBILITY-DETERMINANT-END-DATE"] == "20271031"
        assert (d["DUAL-ELIGIBLE-CODE"], d["PRIMARY-ELIGIBILITY-GROUP-IND"]) == ("00", "1")
        assert (d["RESTRICTED-BENEFITS-CODE"], d["INCOME-STANDARD-CODE"]) == ("1", "01")
        assert d["LEVEL-OF-CARE-STATUS"] == "888"
        assert d["MSIS-CASE-NUM"].startswith("C") and len(d["MSIS-CASE-NUM"]) == 12
    demographics = records(run.lines, "ELG00003")
    assert {d["HOUSEHOLD-SIZE"] for d in demographics} == {"04"}
    assert {d["CHIP-CODE"] for d in demographics} == {"1"}
    assert {(d["CITIZENSHIP-IND"], d["IMMIGRATION-STATUS"]) for d in demographics} == {("1", "8")}
    assert len(records(run.lines, "ELG00012")) == len(records(run.lines, "ELG00021")) == 4
    assert {r["WAIVER-ID"] for r in records(run.lines, "ELG00012")} == {"11-W-00242/1"}
    assert not records(run.lines, "ELG00011")


def test_numbers_are_kept_from_one_file_to_the_next(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    family(api, worker, db_session)
    first = written(db_session)
    again = written(db_session, date(2026, 12, 1), date(2027, 1, 4))
    assert records(first.lines, "ELG00002") == records(again.lines, "ELG00002")
    assert len(db_session.scalars(select(MsisId)).all()) == 4
    # A case is one person's (ADR 0008): one each, kept.
    assert len(db_session.scalars(select(MsisCase)).all()) == 4


def test_only_a_test_file_and_only_once_the_month_is_over(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(EligibleRefusedError, match="isn't over"):
        EligibleFile(db_session).write(NOVEMBER, date(2026, 11, 29))
    with pytest.raises(EligibleRefusedError, match="sequence"):
        EligibleFile(db_session).write(NOVEMBER, MADE, 0)
    run = EligibleFile(db_session).write(NOVEMBER, date(2026, 11, 30), 9999)
    assert fields(run.lines[0])["SEQUENCE-NUMBER"] == "9999"
    assert fields(run.lines[0])["TOT-REC-CNT"] == "00000000000"
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    with pytest.raises(EligibleRefusedError, match="production"):
        EligibleFile(db_session).write(NOVEMBER, MADE)


def test_an_adult_is_in_the_adult_group_with_its_benefit_plan(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = magi.file(api, worker, magi.alone())
    verify_all(db_session)
    magi.decided(api, worker, created["application_id"])
    run = written(db_session)
    [determinant] = records(run.lines, "ELG00005")
    # Not a parent and not disabled: no 2009 standard, so newly eligible (SPA RI-13-0029).
    assert (determinant["ELIGIBILITY-GROUP"], determinant["RESTRICTED-BENEFITS-CODE"]) == (
        "72",
        "7",
    )
    [option] = records(run.lines, "ELG00011")
    assert option["STATE-PLAN-OPTION-TYPE"] == "06"
    assert option["STATE-PLAN-OPTION-EFF-DATE"] == determinant["ELIGIBILITY-DETERMINANT-EFF-DATE"]
    assert option["STATE-PLAN-OPTION-END-DATE"] == determinant["ELIGIBILITY-DETERMINANT-END-DATE"]
    [demographic] = records(run.lines, "ELG00003")
    assert demographic["HOUSEHOLD-SIZE"] == "01"
    assert 95 <= int(demographic["ELIGIBLE-FEDERAL-POVERTY-LEVEL-PERCENTAGE"]) <= 105


def test_children_above_the_poverty_levels_are_chip_funded_and_pregnancy_above_190_is_left_out(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = magi.body(
        income=[{"person": "dad", "type": "wages", "amount": "7000.00", "frequency": "monthly"}]
    )
    said["people"][1] = said["people"][1] | {"pregnancy": {"due_date": "2027-03-01"}}
    created = magi.file(api, worker, said)
    verify_all(db_session)
    out = magi.decided(api, worker, created["application_id"])
    assert sorted(g["eligibility_group"] for g in out["granted"]) == ["child", "child", "pregnant"]
    run = written(db_session)
    assert run.left_out == {"pregnant_demonstration": 1}
    assert run.people == 2
    groups = {d["ELIGIBILITY-GROUP"] for d in records(run.lines, "ELG00005")}
    assert groups == {"31"}
    assert {d["CHIP-CODE"] for d in records(run.lines, "ELG00003")} == {"2"}


def test_an_msp_enrollee_waits_for_a_medicare_number_then_is_a_partial_dual(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = msp.file(api, worker, msp.body())
    verify_all(db_session)
    msp.decide(api, worker, created["application_id"])
    ann = created["people"][0]["person_id"]
    run = written(db_session)
    assert (run.people, run.left_out) == (0, {"no_medicare_number": 1})
    assert not db_session.scalars(select(MsisId)).all()  # nobody numbered who isn't reported
    db_session.rollback()  # read again from now on
    response = api.put(
        f"/v1/people/{ann}/medicare-number",
        json={"number": MBI, "source": "document"},
        headers=worker,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"changed": True, "verified": True}
    # The number is on record from the day it was given: the file is made after.
    run = written(db_session, today=datetime.now(RHODE_ISLAND).date())
    assert run.left_out == {}
    [determinant] = records(run.lines, "ELG00005")
    assert {k: determinant[k] for k in ("ELIGIBILITY-GROUP", "DUAL-ELIGIBLE-CODE")} == {
        "ELIGIBILITY-GROUP": "25",  # SLMB: her Social Security is above 100% FPL
        "DUAL-ELIGIBLE-CODE": "03",
    }
    assert determinant["RESTRICTED-BENEFITS-CODE"] == "3"
    assert determinant["STATE-SPEC-ELIG-GROUP"] == "SLMB"
    assert determinant["INCOME-STANDARD-CODE"] == "02"
    [demographic] = records(run.lines, "ELG00003")
    assert demographic["MEDICARE-BENEFICIARY-IDENTIFIER"] == MBI
    assert demographic["HOUSEHOLD-SIZE"] == "01"
    assert demographic["ELIGIBLE-FEDERAL-POVERTY-LEVEL-PERCENTAGE"] == ""


def test_a_record_merged_away_is_reported_under_the_one_kept_with_its_old_number(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    written(db_session)
    numbers = {str(r.person_id): r.number for r in db_session.scalars(select(MsisId))}
    people = PersonService(db_session)
    people.merge(uuid.UUID(who["teen"]), uuid.UUID(who["kid"]), "the same child")
    db_session.commit()
    run = written(db_session, date(2026, 12, 1), date(2027, 1, 4))
    assert run.people == 3
    [old] = records(run.lines, "ELG00022")
    assert old | {"ELG-IDENTIFIER-EFF-DATE": ""} == old | {
        "MSIS-IDENTIFICATION-NUM": numbers[who["kid"]],
        "ELG-IDENTIFIER-TYPE": "2",
        "ELG-IDENTIFIER-EFF-DATE": "",
        "ELG-IDENTIFIER-END-DATE": "99991231",
        "ELG-IDENTIFIER": numbers[who["teen"]],
        "REASON-FOR-CHANGE": "MERGE",
    }
    kept = old["MSIS-IDENTIFICATION-NUM"]
    kid = [d for d in records(run.lines, "ELG00005") if d["MSIS-IDENTIFICATION-NUM"] == kept]
    # The same group on the same case over the same months: one record.
    assert [d["PRIMARY-ELIGIBILITY-GROUP-IND"] for d in kid] == ["1"]


def test_a_real_social_security_number_is_never_written(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    people = PersonService(db_session)
    provenance = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED)
    people.add_identifier(
        uuid.UUID(who["dad"]),
        IdentifierType.SSN,
        "123456789",  # outside the synthetic ranges, as a real one would be
        provenance,
        NOVEMBER,
    )
    db_session.commit()
    with pytest.raises(EligibleRefusedError, match="synthetic"):
        EligibleFile(db_session).write(NOVEMBER, MADE)


def test_a_synthetic_number_is_written_with_how_it_was_verified(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    people = PersonService(db_session)
    provenance = Provenance(EvidenceSource.FDSH_SSA, VerificationStatus.VERIFIED)
    people.add_identifier(
        uuid.UUID(who["dad"]), IdentifierType.SSN, "900-12-3456", provenance, NOVEMBER
    )
    db_session.commit()
    run = written(db_session)
    numbered = [d for d in records(run.lines, "ELG00003") if d["SSN"]]
    assert [(d["SSN"], d["SSN-VERIFICATION-FLAG"]) for d in numbered] == [("900123456", "1")]
    assert {d["SSN-VERIFICATION-FLAG"] for d in records(run.lines, "ELG00003") if not d["SSN"]} == {
        "0"
    }


def test_what_is_sent_is_recorded_as_disclosed_and_nothing_is_logged(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    who = family(api, worker, db_session)
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        written(db_session)
    sent = {
        e.resource_type
        for e in default_audit_log().access_history(uuid.UUID(who["dad"]))
        if e.action is AuditAction.READ and e.purpose is Purpose.TESTING
    }
    assert {"person_name", "person_demographic", "immigration_status", "msis_id"} <= sent
    names = {p["given_name"] for p in magi._family()}
    assert not any(n in caplog.text for n in names)


def _numbered(db_session: Session, person: str) -> None:
    """A Medicare number on record for the person from November on."""
    provenance = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED)
    PersonService(db_session).add_identifier(
        uuid.UUID(person), IdentifierType.MEDICARE_MBI, MBI, provenance, NOVEMBER
    )
    db_session.commit()


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        # In a nursing facility, under three times the SSI rate (42 CFR 435.236).
        ({}, {"ELIGIBILITY-GROUP": "42", "LEVEL-OF-CARE-STATUS": "003", "SSI-IND": ""}),
        # Care at home in place of a nursing facility: the 217-like group (decision 2026-12-23).
        (
            {"setting": "home_and_community"},
            {"ELIGIBILITY-GROUP": "39", "LEVEL-OF-CARE-STATUS": "003", "SSI-IND": ""},
        ),
        # An intermediate care facility, on SSI: the SSI group.
        (
            {
                "setting": "icf_idd",
                "income": [ltss._income("ann", "994.00", "ssi")],
                "level_of_care": {"level": "icf_iid", "assessed_by": "bhddh"},
            },
            {"ELIGIBILITY-GROUP": "11", "LEVEL-OF-CARE-STATUS": "004", "SSI-IND": "1"},
        ),
    ],
)
def test_long_term_care_is_reported_in_the_group_that_granted_it(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    said: dict[str, Any],
    expected: dict[str, str],
) -> None:
    created = ltss.file(api, worker, ltss.body(**said))
    verify_all(db_session)
    decided = ltss.decide(api, worker, created["application_id"])
    assert decided["outcome"] == "pass"
    _numbered(db_session, created["people"][0]["person_id"])
    run = written(db_session)
    # Medicare is on record from the day she applied: until then she is not a dual.
    before, after = records(run.lines, "ELG00005")
    for determinant in (before, after):
        assert {k: determinant[k] for k in expected} == expected
        assert determinant["SSI-STATUS"] == ("001" if expected["SSI-IND"] else "")
        assert determinant["RESTRICTED-BENEFITS-CODE"] == "1"
    assert (before["ELIGIBILITY-DETERMINANT-EFF-DATE"], before["DUAL-ELIGIBLE-CODE"]) == (
        "20261101",
        "00",
    )
    assert before["ELIGIBILITY-DETERMINANT-END-DATE"] == "20261103"
    # From then on, Medicare and full benefits: a full-benefit dual.
    assert (after["ELIGIBILITY-DETERMINANT-EFF-DATE"], after["DUAL-ELIGIBLE-CODE"]) == (
        "20261104",
        "08",
    )
    numbers = [d["MEDICARE-BENEFICIARY-IDENTIFIER"] for d in records(run.lines, "ELG00003")]
    assert numbers == ["", MBI]
    # Enrollment and the waiver are one stretch: nothing about them changed.
    assert len(records(run.lines, "ELG00021")) == len(records(run.lines, "ELG00012")) == 1


def test_long_term_care_through_a_spend_down_is_left_out(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    rich = [ltss._income("ann", "15000.00", "pension")]
    created = ltss.file(api, worker, ltss.body(income=rich, medical_expenses="2500.00"))
    verify_all(db_session)
    assert ltss.decide(api, worker, created["application_id"])["outcome"] == "pass"
    _numbered(db_session, created["people"][0]["person_id"])
    run = written(db_session)
    assert (run.people, run.left_out) == (0, {"medically_needy": 1})


@pytest.mark.parametrize(
    ("status", "more", "expected"),
    [
        ("us_national", {}, ("2", "8", "", "")),
        # A permanent resident for more than five years: an eligible noncitizen from 2026-10-01.
        ("lawful_permanent_resident", {"status_since": "2015-03-01"}, ("0", "4", "0", "0")),
        # A child lawfully residing under CHIPRA 214, not otherwise eligible.
        ("temporary_protected_status", {}, ("0", "2", "0", "0")),
    ],
)
def test_a_childs_citizenship_and_status_are_reported_as_cms_codes_them(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    status: str,
    more: dict[str, Any],
    expected: tuple[str, str, str, str],
) -> None:
    said = magi.body()
    said["people"][2] = said["people"][2] | {"citizenship_status": status, **more}
    created = magi.file(api, worker, said)
    verify_all(db_session)
    magi.decided(api, worker, created["application_id"])
    kid = created["people"][2]["person_id"]
    run = written(db_session)
    msis = db_session.scalars(select(MsisId.number).where(MsisId.person_id == uuid.UUID(kid))).one()
    [demographic] = [
        d for d in records(run.lines, "ELG00003") if d["MSIS-IDENTIFICATION-NUM"] == msis
    ]
    fields_ = (
        "CITIZENSHIP-IND",
        "IMMIGRATION-STATUS",
        "VETERAN-IND",
        "IMMIGRATION-VERIFICATION-FLAG",
    )
    assert tuple(demographic[f] for f in fields_) == expected


@pytest.mark.parametrize(
    ("status", "more", "reason"),
    [
        # Covered by the State, not by Medicaid: nothing T-MSIS can carry.
        ("undocumented", {}, "status_not_reportable"),
        # Maybe the veteran, maybe a veteran's child: VETERAN-IND can't be said.
        (
            "lawful_permanent_resident",
            {"status_since": "2025-03-01", "military_connection": True},
            "veteran_unknown",
        ),
    ],
)
def test_a_status_t_msis_cant_carry_leaves_the_child_out(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    status: str,
    more: dict[str, Any],
    reason: str,
) -> None:
    said = magi.body()
    said["people"][2] = said["people"][2] | {"citizenship_status": status, **more}
    created = magi.file(api, worker, said)
    verify_all(db_session)
    out = magi.decided(api, worker, created["application_id"])
    assert len(out["granted"]) == 4
    run = written(db_session)
    assert (run.people, run.left_out) == (3, {reason: 1})


# -- the Medicare number ------------------------------------------------------------------


def _put(api: TestClient, headers: dict[str, str], person: str, **said: Any) -> Any:
    body = {"number": MBI, "source": "self_attested"} | said
    return api.put(f"/v1/people/{person}/medicare-number", json=body, headers=headers)


def test_a_medicare_number_is_recorded_once_and_never_shown(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ann = msp.file(api, worker, msp.body())["people"][0]["person_id"]
    with caplog.at_level(logging.DEBUG):
        first = _put(api, worker, ann, number="1eg4-te5-mk73")  # read as CMS prints it
    assert first.status_code == 200 and first.json() == {"changed": True, "verified": False}
    again = _put(api, worker, ann, source="document")
    assert again.json() == {"changed": False, "verified": False}  # the same number: nothing
    other = _put(api, worker, ann, number="2EG4TE5MK73", source="cms_mma")
    assert other.json() == {"changed": True, "verified": True}
    rows = PersonService(db_session).identifiers.as_of(
        datetime.now(RHODE_ISLAND).date(),
        person_id=uuid.UUID(ann),
        id_type=IdentifierType.MEDICARE_MBI,
    )
    assert [r.last4 for r in rows] == ["MK73"]
    assert MBI not in caplog.text and "MK73" not in first.text


def test_a_medicare_number_is_refused_when_wrong_or_someone_elses(
    api: TestClient, worker: dict[str, str], reviewed: None, mint: Any
) -> None:
    created = msp.file(api, worker, msp.couple())
    ann, bo = (p["person_id"] for p in created["people"])
    assert _put(api, worker, ann).status_code == 200
    taken = _put(api, worker, bo)
    assert (taken.status_code, taken.json()["detail"]["type"]) == (409, "medicare_number_in_use")
    wrong = _put(api, worker, bo, number="1SG4TE5MK73")  # S is never in an MBI
    assert (wrong.status_code, wrong.json()["detail"]["type"]) == (422, "medicare_number_invalid")
    assert _put(api, worker, str(uuid.uuid4())).status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    assert _put(api, auditor, bo).status_code == 403


def test_a_user_may_give_only_so_many_medicare_numbers(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    mint: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each number given is compared with every record, and a refusal shows it is on someone's
    (AC-7, SI-10): a user may give only so many in a window, and once they have, every number is
    refused alike, on record or not, and nothing is recorded."""
    monkeypatch.setattr(get_settings(), "mbi_answer_limit", 3)
    created = msp.file(api, worker, msp.couple())
    ann, bo = (p["person_id"] for p in created["people"])
    assert _put(api, worker, ann).status_code == 200
    assert _put(api, worker, ann).json()["changed"] is False  # her own number: not counted
    assert _put(api, worker, bo).status_code == 409  # on her record: counted
    assert _put(api, worker, bo, number="1SG4TE5MK73").status_code == 422  # still counted
    for number in (MBI, "2EG4TE5MK73"):  # on someone else's record, or on nobody's
        refused = _put(api, worker, bo, number=number)
        assert refused.status_code == 429
        assert refused.json()["detail"]["type"] == "too_many_numbers"
        assert 1 <= int(refused.headers["Retry-After"]) <= 3601
    on_bo = PersonService(db_session).identifiers.as_of(
        datetime.now(RHODE_ISLAND).date(),
        person_id=uuid.UUID(bo),
        id_type=IdentifierType.MEDICARE_MBI,
    )
    assert on_bo == []
    counted = db_session.scalars(
        select(AuditEvent.outcome)
        .where(AuditEvent.fields.contains(answered(IdentifierType.MEDICARE_MBI)))
        .order_by(AuditEvent.seq)
    ).all()
    assert counted == [Outcome.SUCCESS] * 3 + [Outcome.DENIED] * 2
    # Someone else may still give one.
    other = bearer(mint(sub="worker-0002"))
    assert _put(api, other, bo, number="2EG4TE5MK73").status_code == 200


def test_one_medicare_number_at_a_time_from_each_user(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    owner_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two from the same user at the same moment are counted one after the other."""
    monkeypatch.setattr(medicare_number, "TRIES", 2)
    ann = msp.file(api, worker, msp.body())["people"][0]["person_id"]
    lock = func.hashtextextended("medicare_mbi-answer:worker-0001", 0)
    owner_session.execute(select(func.pg_advisory_xact_lock(lock)))
    busy = _put(api, worker, ann)
    assert (busy.status_code, busy.json()["detail"]["type"]) == (409, "being_changed")
    owner_session.rollback()
    assert _put(api, worker, ann).status_code == 200


# -- the command ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv", [[], ["eligible"], ["eligible", "2026-13", "f"], ["x", "2026-11", "f"]]
)
def test_the_command_explains_how_to_use_it(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == 2
    assert "usage: python -m app.tmsis eligible" in capsys.readouterr().err


def test_the_command_writes_the_file_and_prints_counts_only(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    family(api, worker, db_session)
    out = tmp_path / "eligible.txt"
    capsys.readouterr()
    assert cli.main(["eligible", "2026-11", str(out), "2"]) == 0
    lines = out.read_text(encoding="ascii").splitlines()
    assert fields(lines[0])["SEQUENCE-NUMBER"] == "2"
    assert len(lines) == 1 + int(fields(lines[0])["TOT-REC-CNT"])
    told, _ = capsys.readouterr()
    assert "T-MSIS Eligible file for November 2026 (test file): 4 people" in told
    assert "ELG00005: 4 records" in told
    names = {p["given_name"] for p in magi._family()} | {p["family_name"] for p in magi._family()}
    assert not names & set(told.split())


def test_the_command_refuses_in_production(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    assert cli.main(["eligible", "2026-11", str(tmp_path / "f")]) == 1
    assert "never in production" in capsys.readouterr().err
    assert not (tmp_path / "f").exists()


def test_a_value_that_doesnt_fit_stops_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(*_: Any) -> None:
        raise LayoutError("ELIGIBLE-FIRST-NAME: no pipe or asterisk")

    monkeypatch.setattr(EligibleFile, "write", refused)
    assert cli.main(["eligible", "2026-11", str(tmp_path / "f")]) == 1
    assert "ELIGIBLE-FIRST-NAME: no pipe or asterisk" in capsys.readouterr().err
    assert not (tmp_path / "f").exists()


def test_a_left_out_reason_is_printed_in_words(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    created = msp.file(api, worker, msp.body())
    verify_all(db_session)
    msp.decide(api, worker, created["application_id"])
    capsys.readouterr()
    assert cli.main(["eligible", "2026-11", str(tmp_path / "f")]) == 0
    assert "left out, on Medicare with no Medicare Beneficiary Identifier on record: 1" in (
        capsys.readouterr().out
    )


def test_a_pregnant_parent_at_or_below_190_percent_is_in_the_pregnant_women_group(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = magi.body()
    said["people"][1] = said["people"][1] | {"pregnancy": {"due_date": "2027-03-01"}}
    created = magi.file(api, worker, said)
    verify_all(db_session)
    magi.decided(api, worker, created["application_id"])
    run = written(db_session)
    mom = db_session.scalars(
        select(MsisId.number).where(
            MsisId.person_id == uuid.UUID(created["people"][1]["person_id"])
        )
    ).one()
    [determinant] = [
        d for d in records(run.lines, "ELG00005") if d["MSIS-IDENTIFICATION-NUM"] == mom
    ]
    [demographic] = [
        d for d in records(run.lines, "ELG00003") if d["MSIS-IDENTIFICATION-NUM"] == mom
    ]
    assert (determinant["ELIGIBILITY-GROUP"], demographic["PREGNANCY-IND"]) == ("05", "1")


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        # Parents at about 125% FPL: in the adult group, under the 179% parents had in 2009.
        (
            magi.body(
                income=[
                    {"person": "dad", "type": "wages", "amount": "3400.00", "frequency": "monthly"}
                ]
            ),
            ["07", "07", "73", "73"],
        ),
        # Disabled, at about 92% FPL: under the 102% disabled adults had in 2009.
        (
            magi.body(
                people=[magi._person(0, taxes="single", disabled=True)],
                relationships=[],
                living_together=[],
                income=[
                    {"person": "dad", "type": "wages", "amount": "1200.00", "frequency": "monthly"}
                ],
            ),
            ["73"],
        ),
    ],
)
def test_adults_under_the_standards_of_2009_are_not_newly_eligible(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    said: dict[str, Any],
    expected: list[str],
) -> None:
    created = magi.file(api, worker, said)
    verify_all(db_session)
    magi.decided(api, worker, created["application_id"])
    run = written(db_session)
    assert sorted(d["ELIGIBILITY-GROUP"] for d in records(run.lines, "ELG00005")) == expected


def test_someone_without_a_name_birth_date_or_status_on_record_is_left_out(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    family(api, worker, db_session)
    nameless = EligibleFile(db_session)
    nameless.people.names = MagicMock(as_of=MagicMock(return_value=[]))
    assert nameless.write(NOVEMBER, MADE).left_out == {"no_name_or_birth_date": 4}
    stateless = EligibleFile(db_session)
    stateless.coding.status.immigration_status = MagicMock(return_value=None)  # type: ignore[method-assign]
    assert stateless.write(NOVEMBER, MADE).left_out == {"status_not_reportable": 4}
    assert not db_session.scalars(select(MsisId)).all()
