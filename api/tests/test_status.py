"""Status evidence: immigration, disability, Medicare, other coverage and stays (real Postgres)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto import CryptoError
from app.db.temporal import EvidenceSource
from app.facts import DataClass, FactTypeRegistry, classified
from app.models.financial import Frequency
from app.models.person import Person, PersonStatus
from app.models.status import (
    CoverageType,
    DisabilitySource,
    DisabilityType,
    FacilityType,
    ImmigrationDocumentType,
    ImmigrationStatus,
    MedicarePart,
)
from app.services import status as status_module
from app.services.evidence import Provenance
from app.services.status import StatusError, StatusEvidence, document_context
from tests.db_helpers import RegisterFacts

pytestmark = pytest.mark.db

SELF = Provenance(source=EvidenceSource.SELF_ATTESTED)
VLP = Provenance(source=EvidenceSource.FDSH_VLP)
START = date(2026, 1, 1)
MID = date(2026, 6, 1)
D = Decimal
IS = ImmigrationStatus
DOC = ImmigrationDocumentType
# Synthetic identifiers (not issued by any agency or carrier).
A_DOC = "A000-000-001"
SAVE_CASE = "0000000000001AB"
POLICY = "SYN-0000-9876"


class SponsorAffidavitV1(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form: str = classified(DataClass.PII, pattern=r"^I-864(EZ)?$")


@pytest.fixture
def st(db_session: Session, register_facts: RegisterFacts) -> StatusEvidence:
    registry = FactTypeRegistry()
    registry.register("sponsor_affidavit", 1, SponsorAffidavitV1, "test")
    register_facts(registry)
    db_session.commit()
    return StatusEvidence(db_session, registry=registry)


def _people(db: Session, n: int) -> list[uuid.UUID]:
    people = [Person(status=PersonStatus.ACTIVE) for _ in range(n)]
    db.add_all(people)
    db.commit()
    return [p.id for p in people]


def _db_error(st: StatusEvidence, constraint: str, call: Any) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        call()
    st.session.rollback()


# -- immigration ---------------------------------------------------------------------------


def test_adjusted_lpr_with_sponsor_and_encrypted_document(st: StatusEvidence) -> None:
    person, sponsor = _people(st.session, 2)
    row = st.record_immigration_status(
        person,
        IS.LAWFUL_PERMANENT_RESIDENT,
        VLP,
        START,
        status_granted_on=date(2024, 3, 1),
        entry_date=date(2021, 5, 1),
        prior_status=IS.REFUGEE,
        document_type=DOC.I_551,
        document_number=A_DOC,
        document_expires_on=date(2034, 3, 1),
        save_case_number=SAVE_CASE,
        qualifying_quarters=12,
        sponsor_person_id=sponsor,
        attributes=("sponsor_affidavit", {"form": "I-864"}),
    )
    st.session.commit()
    found = st.immigration_status(person, MID)
    assert found is not None and found.id == row.id
    assert (found.status, found.prior_status, found.qualifying_quarters) == (
        IS.LAWFUL_PERMANENT_RESIDENT,
        IS.REFUGEE,
        12,
    )
    assert found.sponsor_person_id == sponsor and found.military_connection is False
    assert found.attributes == {"form": "I-864"}
    stored = st.session.execute(
        text("SELECT document_number_ciphertext FROM immigration_status")
    ).scalar_one()
    assert "A000000001" not in stored
    assert st.reveal_document_number(found) == "A000000001"
    with pytest.raises(CryptoError):
        st.cipher.decrypt(stored, document_context(uuid.uuid4()))
    assert st.immigration_status(person, date(2025, 12, 31)) is None


def test_document_still_decrypts_after_a_status_change(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    row = st.record_immigration_status(
        person, IS.ASYLEE, SELF, START, document_type=DOC.I_94, document_number=A_DOC
    )
    st.session.commit()
    later = st.immigration.change(row.lineage_id, MID, VLP, save_case_number=SAVE_CASE)
    st.session.commit()
    assert later.fact_id != row.fact_id
    assert st.reveal_document_number(later) == "A000000001"


def test_citizen_with_citizenship_document(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    row = st.record_immigration_status(
        person,
        IS.US_CITIZEN,
        SELF,
        START,
        document_type=DOC.US_PASSPORT,
        status_granted_on=date(2000, 1, 1),
        entry_date=date(2010, 1, 1),
    )
    st.session.commit()
    assert row.document_number_ciphertext is None
    assert st.reveal_document_number(row) is None


@pytest.mark.parametrize(
    ("status", "kwargs", "message"),
    [
        (IS.US_CITIZEN, {"prior_status": IS.REFUGEE}, "citizens and nationals have no"),
        (IS.US_NATIONAL, {"save_case_number": SAVE_CASE}, "citizens and nationals have no"),
        (IS.US_CITIZEN, {"sponsor": True}, "citizens and nationals have no"),
        (IS.US_CITIZEN, {"document_type": DOC.I_551}, "does not prove citizenship"),
        (IS.REFUGEE, {"document_type": DOC.US_PASSPORT}, "is for citizens"),
        (IS.REFUGEE, {"prior_status": IS.ASYLEE}, "only to permanent residents who adjusted"),
        (IS.LAWFUL_PERMANENT_RESIDENT, {"prior_status": IS.US_CITIZEN}, "who adjusted"),
        (
            IS.LAWFUL_PERMANENT_RESIDENT,
            {"prior_status": IS.LAWFUL_PERMANENT_RESIDENT},
            "who adjusted",
        ),
        (IS.PAROLEE, {"document_number": A_DOC}, "need a document type"),
        (IS.PAROLEE, {"document_expires_on": MID}, "need a document type"),
        (IS.PAROLEE, {"save_case_number": "12345"}, "13 digits and 2 letters"),
        (IS.PAROLEE, {"qualifying_quarters": 201}, "between 0 and 200"),
        (IS.PAROLEE, {"qualifying_quarters": -1}, "between 0 and 200"),
        (IS.ASYLEE, {"entry_date": MID, "status_granted_on": START}, "granted before entry"),
        (IS.PAROLEE, {"self_sponsor": True}, "cannot sponsor themselves"),
        (IS.PAROLEE, {"ghost_sponsor": True}, "sponsor does not exist"),
        (IS.PAROLEE, {"document_type": DOC.I_94, "document_number": "A#1"}, "4 to 34"),
    ],
)
def test_immigration_input_errors(
    st: StatusEvidence, status: ImmigrationStatus, kwargs: dict[str, Any], message: str
) -> None:
    person, other = _people(st.session, 2)
    if kwargs.pop("sponsor", False):
        kwargs["sponsor_person_id"] = other
    if kwargs.pop("self_sponsor", False):
        kwargs["sponsor_person_id"] = person
    if kwargs.pop("ghost_sponsor", False):
        kwargs["sponsor_person_id"] = uuid.uuid4()
    with pytest.raises(StatusError, match=message):
        st.record_immigration_status(person, status, SELF, START, **kwargs)


def test_database_enforces_immigration_rules(st: StatusEvidence) -> None:
    a, b = _people(st.session, 2)
    base: dict[str, Any] = {
        "person_id": a,
        "status": IS.PAROLEE,
        "status_granted_on": None,
        "entry_date": None,
        "prior_status": None,
        "document_type": None,
        "document_number_ciphertext": None,
        "document_expires_on": None,
        "save_case_number": None,
        "military_connection": False,
        "qualifying_quarters": None,
        "sponsor_person_id": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    for change, constraint in [
        ({"status": IS.US_CITIZEN, "sponsor_person_id": b}, "citizen_has_no_noncitizen_detail"),
        ({"status": IS.REFUGEE, "prior_status": IS.ASYLEE}, "prior_status_only_for_lpr"),
        (
            {"status": IS.LAWFUL_PERMANENT_RESIDENT, "prior_status": IS.US_NATIONAL},
            "prior_status_only_for_lpr",
        ),
        ({"document_expires_on": MID}, "document_detail_needs_type"),
        ({"qualifying_quarters": 300}, "quarters_range"),
        ({"sponsor_person_id": a}, "not_own_sponsor"),
    ]:
        _db_error(
            st, constraint, lambda c=change: st.immigration.record(SELF, START, **{**base, **c})
        )
    st.immigration.record(SELF, START, **base)
    st.session.commit()
    _db_error(
        st,
        "ex_immigration_status_one_per_person",
        lambda: st.immigration.record(SELF, MID, **{**base, "status": IS.ASYLEE}),
    )


# -- disability ----------------------------------------------------------------------------


def test_disability_findings(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    ssa = st.record_disability(
        person,
        DisabilityType.DISABLED,
        DisabilitySource.SSA,
        SELF,
        START,
        onset_date=date(2025, 6, 1),
        determined_on=START,
        next_review_on=date(2029, 1, 1),
    )
    va = st.record_disability(
        person,
        DisabilityType.DISABLED,
        DisabilitySource.VETERANS_AFFAIRS,
        SELF,
        START,
        va_rating_percent=70,
    )
    st.record_disability(person, DisabilityType.BLIND, DisabilitySource.SELF_REPORTED, SELF, START)
    st.session.commit()
    found = {(d.disability_type, d.determined_by) for d in st.disabilities_of(person, MID)}
    assert found == {
        (DisabilityType.DISABLED, DisabilitySource.SSA),
        (DisabilityType.DISABLED, DisabilitySource.VETERANS_AFFAIRS),
        (DisabilityType.BLIND, DisabilitySource.SELF_REPORTED),
    }
    assert va.va_rating_percent == 70 and ssa.next_review_on == date(2029, 1, 1)
    # Onset on the day of the determination is valid (boundary of the order check).
    same_day = st.record_disability(
        person,
        DisabilityType.BLIND,
        DisabilitySource.SSA,
        SELF,
        MID,
        onset_date=MID,
        determined_on=MID,
    )
    assert same_day.onset_date == same_day.determined_on


@pytest.mark.parametrize(
    ("source", "kwargs", "message"),
    [
        (DisabilitySource.SELF_REPORTED, {"determined_on": START}, "no determination date"),
        (DisabilitySource.SSA, {"onset_date": MID, "determined_on": START}, "onset cannot"),
        (DisabilitySource.SSA, {"determined_on": MID, "next_review_on": MID}, "review must"),
        (DisabilitySource.SSA, {"va_rating_percent": 50}, "set by the VA"),
        (DisabilitySource.VETERANS_AFFAIRS, {"va_rating_percent": 110}, "set by the VA"),
        (DisabilitySource.VETERANS_AFFAIRS, {"va_rating_percent": -10}, "set by the VA"),
        (DisabilitySource.VETERANS_AFFAIRS, {"va_rating_percent": 55}, "set by the VA"),
    ],
)
def test_disability_input_errors(
    st: StatusEvidence, source: DisabilitySource, kwargs: dict[str, Any], message: str
) -> None:
    (person,) = _people(st.session, 1)
    with pytest.raises(StatusError, match=message):
        st.record_disability(person, DisabilityType.DISABLED, source, SELF, START, **kwargs)


def test_database_enforces_disability_rules(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    base: dict[str, Any] = {
        "person_id": person,
        "disability_type": DisabilityType.DISABLED,
        "determined_by": DisabilitySource.SSA,
        "onset_date": None,
        "determined_on": None,
        "next_review_on": None,
        "va_rating_percent": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    for change, constraint in [
        (
            {"determined_by": DisabilitySource.SELF_REPORTED, "determined_on": START},
            "self_reported_not_determined",
        ),
        ({"onset_date": MID, "determined_on": START}, "onset_before_determination"),
        ({"determined_on": MID, "next_review_on": START}, "review_after_determination"),
        ({"va_rating_percent": 30}, "va_rating_only_from_va"),
        (
            {"determined_by": DisabilitySource.VETERANS_AFFAIRS, "va_rating_percent": 35},
            "va_rating_only_from_va",
        ),
    ]:
        _db_error(
            st, constraint, lambda c=change: st.disability.record(SELF, START, **{**base, **c})
        )


# -- Medicare ------------------------------------------------------------------------------


def test_medicare_parts_and_buy_in(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    st.record_medicare(person, MedicarePart.A, SELF, START, premium_free=True)
    st.record_medicare(person, MedicarePart.B, SELF, START, state_buy_in=True)
    st.record_medicare(person, MedicarePart.D, SELF, MID, plan_id="S0000-001")
    st.session.commit()
    parts = st.medicare_parts(person, MID)
    assert set(parts) == {MedicarePart.A, MedicarePart.B, MedicarePart.D}
    assert parts[MedicarePart.A].premium_free is True
    assert parts[MedicarePart.B].state_buy_in is True
    assert parts[MedicarePart.D].plan_id == "S0000-001"
    assert set(st.medicare_parts(person, START)) == {MedicarePart.A, MedicarePart.B}


@pytest.mark.parametrize(
    ("part", "kwargs", "message"),
    [
        (MedicarePart.A, {}, "Part A needs it"),
        (MedicarePart.B, {"premium_free": False}, "applies to Part A"),
        (MedicarePart.B, {"plan_id": "S0000-001"}, "only Parts C and D"),
        (MedicarePart.C, {"plan_id": "X0000-001"}, "look like S1234-001"),
        (MedicarePart.D, {"state_buy_in": True}, "Part A or B premiums only"),
    ],
)
def test_medicare_input_errors(
    st: StatusEvidence, part: MedicarePart, kwargs: dict[str, Any], message: str
) -> None:
    (person,) = _people(st.session, 1)
    with pytest.raises(StatusError, match=message):
        st.record_medicare(person, part, SELF, START, **kwargs)


def test_database_enforces_medicare_rules(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    base: dict[str, Any] = {
        "person_id": person,
        "part": MedicarePart.B,
        "premium_free": None,
        "plan_id": None,
        "state_buy_in": False,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    for change, constraint in [
        ({"part": MedicarePart.A}, "premium_free_part_a"),
        ({"plan_id": "S0000-001"}, "plan_only_for_c_and_d"),
        ({"part": MedicarePart.D, "state_buy_in": True}, "buy_in_only_for_a_and_b"),
    ]:
        _db_error(st, constraint, lambda c=change: st.medicare.record(SELF, START, **{**base, **c}))
    st.medicare.record(SELF, START, **base)
    st.session.commit()
    _db_error(
        st, "ex_medicare_entitlement_one_per_part", lambda: st.medicare.record(SELF, MID, **base)
    )


# -- other coverage ------------------------------------------------------------------------


def test_employer_coverage_held_by_a_spouse(st: StatusEvidence) -> None:
    covered, holder = _people(st.session, 2)
    row = st.record_other_coverage(
        covered,
        CoverageType.EMPLOYER,
        " Synthetic Health Plan ",
        SELF,
        START,
        policy_holder_person_id=holder,
        employer_name="Synthetic Grocery",
        policy_number=POLICY,
        employee_premium=D("85.00"),
        premium_frequency=Frequency.BIWEEKLY,
    )
    own = st.record_other_coverage(
        holder,
        CoverageType.MARKETPLACE,
        "Synthetic Exchange Plan",
        SELF,
        START,
        policy_holder_person_id=holder,
    )
    st.session.commit()
    (found,) = st.coverage_of(covered, MID)
    assert found.id == row.id and found.carrier_name == "Synthetic Health Plan"
    assert (found.employee_premium, found.premium_frequency) == (D("85.00"), Frequency.BIWEEKLY)
    assert found.policy_last4 == "9876"
    assert st.reveal_policy_number(found) == "SYN00009876"
    stored = st.session.execute(
        text("SELECT policy_number_ciphertext FROM other_coverage WHERE id = :i"), {"i": row.id}
    ).scalar_one()
    assert "SYN00009876" not in stored
    assert st.reveal_policy_number(own) is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"carrier": " "}, "carrier name is required"),
        ({"coverage_type": CoverageType.MARKETPLACE, "employer_name": "X"}, "only job-based"),
        ({"employee_premium": D("10")}, "needs a frequency"),
        ({"premium_frequency": Frequency.MONTHLY}, "needs a frequency"),
        ({"employee_premium": D("-1"), "premium_frequency": Frequency.MONTHLY}, "negative"),
        ({"employee_premium": D("1"), "premium_frequency": Frequency.HOURLY}, "cannot be hourly"),
        ({"policy_holder_person_id": "ghost"}, "policy holder does not exist"),
        ({"policy_number": "12"}, "4 to 34"),
    ],
)
def test_coverage_input_errors(st: StatusEvidence, kwargs: dict[str, Any], message: str) -> None:
    (person,) = _people(st.session, 1)
    carrier = kwargs.pop("carrier", "Synthetic Plan")
    coverage_type = kwargs.pop("coverage_type", CoverageType.EMPLOYER)
    if kwargs.get("policy_holder_person_id") == "ghost":
        kwargs["policy_holder_person_id"] = uuid.uuid4()
    with pytest.raises(StatusError, match=message):
        st.record_other_coverage(person, coverage_type, carrier, SELF, START, **kwargs)


def test_database_enforces_coverage_rules(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    base: dict[str, Any] = {
        "person_id": person,
        "coverage_type": CoverageType.MARKETPLACE,
        "carrier_name": "X",
        "policy_holder_person_id": None,
        "employer_name": None,
        "policy_number_ciphertext": None,
        "policy_last4": None,
        "employee_premium": None,
        "premium_frequency": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    for change, constraint in [
        ({"employer_name": "X"}, "employer_only_for_job_coverage"),
        ({"employee_premium": D("1")}, "premium_with_frequency"),
        (
            {"employee_premium": D("-1"), "premium_frequency": Frequency.MONTHLY},
            "premium_with_frequency",
        ),
        (
            {"employee_premium": D("1"), "premium_frequency": Frequency.HOURLY},
            "premium_with_frequency",
        ),
        ({"policy_last4": "1234"}, "policy_last4_with_number"),
    ]:
        _db_error(st, constraint, lambda c=change: st.coverage.record(SELF, START, **{**base, **c}))


# -- institutional stays -------------------------------------------------------------------


def test_nursing_facility_admission_and_discharge(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    stay = st.admit(
        person,
        FacilityType.NURSING_FACILITY,
        " Synthetic Care Center ",
        SELF,
        START,
        facility_npi="0000000001",
        expected_discharge_on=MID,
    )
    st.session.commit()
    current = st.stay_on(person, MID)
    assert current is not None and current.facility_name == "Synthetic Care Center"
    ended = st.discharge(stay, date(2026, 3, 15), SELF)
    st.session.commit()
    assert ended.valid_period.upper == date(2026, 3, 15)
    assert st.stay_on(person, date(2026, 3, 14)) is not None
    assert st.stay_on(person, date(2026, 3, 15)) is None
    # A later stay can follow; overlapping ones cannot.
    jail = st.admit(
        person,
        FacilityType.CORRECTIONAL,
        "Synthetic County Jail",
        SELF,
        MID,
        pending_disposition=True,
    )
    st.session.commit()
    assert jail.pending_disposition is True


@pytest.mark.parametrize(
    ("facility", "kwargs", "message"),
    [
        (FacilityType.HOSPITAL, {"name": " "}, "facility name is required"),
        (FacilityType.HOSPITAL, {"facility_npi": "12345"}, "NPI must be 10 digits"),
        (FacilityType.CORRECTIONAL, {}, "correctional stays only"),
        (FacilityType.HOSPITAL, {"pending_disposition": False}, "correctional stays only"),
        (FacilityType.HOSPITAL, {"expected_discharge_on": START}, "after admission"),
    ],
)
def test_stay_input_errors(
    st: StatusEvidence, facility: FacilityType, kwargs: dict[str, Any], message: str
) -> None:
    (person,) = _people(st.session, 1)
    name = kwargs.pop("name", "Synthetic Facility")
    with pytest.raises(StatusError, match=message):
        st.admit(person, facility, name, SELF, START, **kwargs)


def test_discharge_must_follow_admission(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    stay = st.admit(person, FacilityType.HOSPITAL, "Synthetic Hospital", SELF, MID)
    st.session.commit()
    for day in (MID, START):
        with pytest.raises(StatusError, match="discharge must be after admission"):
            st.discharge(stay, day, SELF)


def test_database_enforces_stay_rules(st: StatusEvidence) -> None:
    (person,) = _people(st.session, 1)
    base: dict[str, Any] = {
        "person_id": person,
        "facility_type": FacilityType.HOSPITAL,
        "facility_name": "X",
        "facility_npi": None,
        "pending_disposition": None,
        "expected_discharge_on": None,
        "attributes_type": None,
        "attributes_version": None,
        "attributes": {},
    }
    _db_error(
        st, "npi_format", lambda: st.stays.record(SELF, START, **{**base, "facility_npi": "12AB"})
    )
    _db_error(
        st,
        "pending_disposition_only_correctional",
        lambda: st.stays.record(SELF, START, **{**base, "pending_disposition": True}),
    )
    _db_error(
        st,
        "pending_disposition_only_correctional",
        lambda: st.stays.record(
            SELF, START, **{**base, "facility_type": FacilityType.CORRECTIONAL}
        ),
    )
    st.stays.record(SELF, START, **base)
    st.session.commit()
    _db_error(st, "ex_institutional_stay_one_at_a_time", lambda: st.stays.record(SELF, MID, **base))


# -- logging -------------------------------------------------------------------------------


def test_logs_carry_ids_and_categories_only(
    st: StatusEvidence, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def info(self, event: str, **kw: Any) -> None:
            events.append((event, kw))

    monkeypatch.setattr(status_module, "log", Recorder())
    (person,) = _people(st.session, 1)
    st.record_immigration_status(
        person,
        IS.PAROLEE,
        SELF,
        START,
        document_type=DOC.I_94,
        document_number=A_DOC,
        save_case_number=SAVE_CASE,
    )
    st.admit(person, FacilityType.HOSPITAL, "Synthetic Named Hospital", SELF, START)
    assert [e for e, _ in events] == ["immigration_status_recorded", "admitted"]
    blob = repr(events)
    for secret in ("A000", "000000001", SAVE_CASE, "Synthetic Named Hospital"):
        assert secret not in blob
