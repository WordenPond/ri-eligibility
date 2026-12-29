"""The X12 834 files Rhode Island sends its managed care plans (#51), recorded through the API.

Each file is read back segment by segment against the State's companion guide (Rhode Island
Medicaid HIPAA Companion Guide v3.17, section 10). Members are synthetic; plans too.
"""

import uuid
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.audit import AuditEvent
from app.models.person import IdentifierType, PersonDemographic, SexAtBirth
from app.models.x12 import ManagedCarePlan, X12Interchange, X12Member
from app.notices.snap import RHODE_ISLAND
from app.params import UnreviewedParameterError
from app.services.audit import default_audit_log
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.person import PersonService
from app.x12 import __main__ as cli
from app.x12.edi import EdiError, Parties, envelope, plain, segment, sendable
from app.x12.enrollment import EnrollmentFile, X12RefusedError, age_on, pay_level
from tests import test_ead_applications as ead
from tests import test_magi_applications as magi
from tests import test_msp_applications as msp
from tests import test_one_application as one
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_tmsis_eligible import family

pytestmark = pytest.mark.db

reviewed = magi.reviewed
registered = magi.registered
worker = magi.worker
MADE = datetime(2026, 12, 24, 9, 30, tzinfo=RHODE_ISLAND)
NOVEMBER = date(2026, 11, 1)
PLAN = {
    "plan_id": "SYNPLAN1",
    "name": "Synthetic Health Plan A",
    "fein": "00-0000001",
    "trading_partner_id": "SYNTP0001",
}
HOME = {"line1": "1 Synthetic Way", "city": "Providence", "state": "RI", "zip5": "02903"}


@pytest.fixture
def admin(mint: Any) -> dict[str, str]:
    return bearer(mint(sub="policy-0001", roles=["policy_admin"]))


@pytest.fixture
def plan(api: TestClient, admin: dict[str, str]) -> dict[str, str]:
    made = api.post("/v1/managed-care-plans", json=PLAN, headers=admin)
    assert made.status_code == 201, made.text
    return PLAN


def segments(lines: list[str]) -> list[list[str]]:
    assert all(line.endswith("~") for line in lines)
    return [line[:-1].split("*") for line in lines]


def loops(lines: list[str]) -> list[list[list[str]]]:
    """Each member's segments, from its INS to the next INS or the SE."""
    out: list[list[list[str]]] = []
    for seg in segments(lines):
        if seg[0] == "INS":
            out.append([seg])
        elif seg[0] in ("SE", "GE", "IEA"):
            break
        elif out:
            out[-1].append(seg)
    return out


def first(loop: list[list[str]], name: str, *qualifier: str) -> list[str]:
    return next(s for s in loop if s[0] == name and tuple(s[1 : 1 + len(qualifier)]) == qualifier)


def made(db_session: Session, kind: str, covers: date = NOVEMBER, plan_id: str = "SYNPLAN1") -> Any:
    db_session.rollback()
    run = EnrollmentFile(db_session).write(kind, plan_id, covers, MADE)
    db_session.commit()
    return run


def enroll(
    api: TestClient,
    headers: dict[str, str],
    person: str,
    plan_type: str = "comprehensive_mco",
    valid_from: str = "2026-11-01",
    plan_id: str = "SYNPLAN1",
) -> str:
    body = {
        "attributes": {"plan_id": plan_id, "plan_type": plan_type},
        "valid_from": valid_from,
        "source": "caseworker",
    }
    done = api.post(
        f"/v1/people/{person}/facts/managed_care_enrollment", json=body, headers=headers
    )
    assert done.status_code == 201, done.text
    return str(done.json()["lineage_id"])


def sex(api: TestClient, headers: dict[str, str], person: str, value: str) -> None:
    done = api.put(
        f"/v1/people/{person}/sex-at-birth",
        json={"sex_at_birth": value, "source": "self_attested"},
        headers=headers,
    )
    assert done.status_code == 204, done.text


def adult(api: TestClient, worker: dict[str, str], db_session: Session) -> str:
    """The father alone, in the adult group (Medicaid Expansion) from November 2026."""
    created = magi.file(api, worker, magi.alone())
    verify_all(db_session)
    assert len(magi.decided(api, worker, created["application_id"])["granted"]) == 1
    return magi.ids(created)["dad"]


# -- the plans ------------------------------------------------------------------------------


def test_plans_are_kept_by_policy_administrators(
    api: TestClient, admin: dict[str, str], worker: dict[str, str], owner_session: Session
) -> None:
    assert api.post("/v1/managed-care-plans", json=PLAN, headers=worker).status_code == 403
    assert api.post("/v1/managed-care-plans", json=PLAN, headers=admin).status_code == 201
    again = api.post("/v1/managed-care-plans", json=PLAN, headers=admin)
    assert (again.status_code, again.json()["detail"]["type"]) == (409, "plan_number_taken")
    bad = api.post("/v1/managed-care-plans", json=PLAN | {"fein": "0000001"}, headers=admin)
    assert bad.status_code == 422
    separator = api.post(
        "/v1/managed-care-plans", json=PLAN | {"plan_id": "B", "name": "A~B"}, headers=admin
    )
    assert separator.status_code == 422
    fields = {k: v for k, v in PLAN.items() if k != "plan_id"}
    renamed = api.put(
        "/v1/managed-care-plans/SYNPLAN1",
        json=fields | {"name": "Synthetic Health Plan B"},
        headers=admin,
    )
    assert renamed.status_code == 200, renamed.text
    same = api.put(
        "/v1/managed-care-plans/SYNPLAN1",
        json=fields | {"name": "Synthetic Health Plan B"},
        headers=admin,
    )
    assert same.status_code == 200
    gone = api.put("/v1/managed-care-plans/NOSUCH", json=fields, headers=admin)
    assert gone.status_code == 404
    assert (
        api.put("/v1/managed-care-plans/SYNPLAN1", json=fields, headers=worker).status_code == 403
    )
    listed = api.get("/v1/managed-care-plans", headers=worker).json()["plans"]
    assert listed == [PLAN | {"name": "Synthetic Health Plan B"}]
    assert api.get("/v1/managed-care-plans", headers=admin).status_code == 200
    events = owner_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.resource_type == "managed_care_plan")
        .order_by(AuditEvent.seq)
    ).all()
    assert [(e.action.value, e.fields) for e in events] == [
        ("create", ["plan_id", "name", "fein", "trading_partner_id"]),
        ("update", ["name"]),
    ]


def test_sex_at_birth_is_recorded_on_the_record_and_never_returned(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, mint: Any
) -> None:
    dad = adult(api, worker, db_session)
    sex(api, worker, dad, "male")
    sex(api, worker, dad, "male")  # the same again: nothing new
    db_session.rollback()
    rows = db_session.scalars(
        select(PersonDemographic).where(PersonDemographic.person_id == uuid.UUID(dad))
    ).all()
    current = [r for r in rows if r.recorded_period.upper is None]
    assert [r.sex_at_birth for r in current] == [SexAtBirth.MALE]
    assert any(r.recorded_period.upper is not None for r in rows)  # what was before, kept
    url = f"/v1/people/{uuid.uuid4()}/sex-at-birth"
    body = {"sex_at_birth": "female", "source": "document"}
    assert api.put(url, json=body, headers=worker).status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    assert api.put(f"/v1/people/{dad}/sex-at-birth", json=body, headers=auditor).status_code == 403
    bad = api.put(
        f"/v1/people/{dad}/sex-at-birth", json=body | {"sex_at_birth": "x"}, headers=worker
    )
    assert bad.status_code == 422


def test_the_application_asks_sex_at_birth_and_records_only_an_answer(
    api: TestClient, reviewed: None, db_session: Session, mint: Any
) -> None:
    headers = bearer(mint(sub="worker-0042"))
    body = one.alone(sex_at_birth="female")
    body["snap"] = one.SNAP
    body["living_together"] = [["parent"]]
    one.file(api, headers, body)
    db_session.rollback()
    [said] = db_session.scalars(select(PersonDemographic)).all()
    assert said.sex_at_birth is SexAtBirth.FEMALE
    assert one.refusals(
        api, headers, body | {"people": [body["people"][0] | {"sex_at_birth": "x"}]}
    )


# -- RIte Care ------------------------------------------------------------------------------


def test_the_rite_care_roster_lists_every_member_with_their_capitation_code(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    for person in who.values():
        enroll(api, worker, person)
    sex(api, worker, who["dad"], "female")
    sex(api, worker, who["mom"], "male")
    sex(api, worker, who["teen"], "male")
    done = api.post(
        f"/v1/people/{who['dad']}/residences",
        json={
            "kind": "home",
            "living_arrangement": "private_residence",
            "address": HOME,
            "valid_from": "2026-11-01",
            "source": "self_attested",
        },
        headers=worker,
    )
    assert done.status_code == 201
    api.post(
        f"/v1/people/{who['dad']}/facts/phone",
        json={
            "attributes": {"number": "4015550123", "kind": "cell"},
            "valid_from": "2026-11-01",
            "source": "caseworker",
        },
        headers=worker,
    )
    api.post(
        f"/v1/people/{who['dad']}/facts/race_ethnicity",
        json={
            "attributes": {
                "race": ["black"],
                "ethnicity": ["puerto_rican"],
                "asked_by": ["medicaid"],
            },
            "valid_from": "2026-11-01",
            "source": "self_attested",
        },
        headers=worker,
    )
    declined = api.post(
        f"/v1/people/{who['mom']}/facts/race_ethnicity",
        json={
            "attributes": {
                "race": ["declined"],
                "ethnicity": ["declined"],
                "asked_by": ["medicaid"],
            },
            "valid_from": "2026-11-01",
            "source": "self_attested",
        },
        headers=worker,
    )
    assert declined.status_code == 201
    run = made(db_session, "rite_care_roster")
    seg = segments(run.lines)
    isa = run.lines[0]
    assert len(isa) == 106  # ISA is fixed-length: 105 characters and its terminator
    assert isa.split("*")[6].rstrip() == "056000522"
    assert isa.split("*")[8].rstrip() == "SYNTP0001"
    assert isa.split("*")[15] == "T"
    assert seg[1][:9] == [
        "GS",
        "BE",
        "056000522",
        "SYNTP0001",
        "20261224",
        "0930",
        str(run.control_number),
        "X",
        "005010X220A1",
    ]
    assert seg[2] == ["ST", "834", f"{run.control_number:09d}", "005010X220A1"]
    assert seg[3] == ["BGN", "00", "20261101", "20261224", "0930", "", "", "", "4"]
    assert seg[4] == [
        "N1",
        "P5",
        "Rhode Island Medicaid Management Information System",
        "FI",
        "05-6000522",
    ]
    assert seg[5] == ["N1", "IN", "Synthetic Health Plan A", "FI", "00-0000001"]
    assert seg[6] == ["N1", "TV", "EDS", "FI", "75-2548221"]
    se = next(s for s in seg if s[0] == "SE")
    st_at = next(i for i, s in enumerate(seg) if s[0] == "ST")
    assert int(se[1]) == seg.index(se) - st_at + 1  # ST to SE, both counted
    assert seg[-2] == ["GE", "1", str(run.control_number)]
    assert seg[-1] == ["IEA", "1", f"{run.control_number:09d}"]
    members = loops(run.lines)
    assert len(members) == 4 and run.left_out == {}
    codes = sorted(first(m, "REF", "1L")[2] for m in members)
    # The child is 9 (6-14), the teen 15 and male; the parents 38 and 40.
    assert codes == ["009", "013", "013", "017"]
    for m in members:
        assert m[0] == ["INS", "Y", "18", "030", "XN", "A", "", "", "FT"]
        assert first(m, "HD")[:4] == ["HD", "030", "", "HMO"]
        assert first(m, "DTP", "348") == ["DTP", "348", "D8", "20261101"]
        medicaid_id = first(m, "REF", "0F")[2]
        assert len(medicaid_id) == 10 and medicaid_id.isdigit()
        assert first(m, "NM1")[-1] == medicaid_id
    dad = next(m for m in members if any(s[:2] == ["PER", "IP"] for s in m))
    assert first(dad, "PER") == ["PER", "IP", "", "TE", "4015550123"]
    assert first(dad, "N3") == ["N3", "1 SYNTHETIC WAY"]
    assert first(dad, "N4") == ["N4", "PROVIDENCE", "RI", "02903"]
    dmg = first(dad, "DMG")
    assert dmg[:4] == ["DMG", "D8", "19880228", "F"]
    assert dmg[5] == "B:RET:2180-8"
    others = [m for m in members if m is not dad]
    assert {first(m, "DMG")[5] for m in others} == {"7:RET"}  # nothing, or not to say: unknown
    assert all(not any(s[0] == "LUI" for s in m) for m in members)  # no language asked
    # What each was told is kept, for the next change file.
    sent = db_session.scalars(select(X12Member)).all()
    assert sorted(r.pay_level or "" for r in sent) == codes
    events = default_audit_log().access_history(uuid.UUID(who["dad"]))
    assert {"person_name", "msis_id", "person_fact"} <= {e.resource_type for e in events}


@pytest.mark.parametrize(
    ("asked_by", "sent"),
    [
        (["medicaid"], "B:RET:2180-8"),
        (["medicaid", "snap"], "B:RET:2180-8"),
        (["snap"], "7:RET"),
        (None, "7:RET"),  # an answer from before who asked was recorded
    ],
)
def test_a_plan_gets_race_and_ethnicity_only_when_medicaid_asked(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    asked_by: list[str] | None,
    sent: str,
) -> None:
    """7 CFR 272.1(c)(1) limits who may have what SNAP obtained (decision of 2026-12-29)."""
    dad = adult(api, worker, db_session)
    enroll(api, worker, dad)
    sex(api, worker, dad, "male")
    answer = PersonFactService(db_session).record(
        uuid.UUID(dad),
        "race_ethnicity",
        {"race": ["black"], "ethnicity": ["puerto_rican"], "asked_by": asked_by},
        Provenance(EvidenceSource.SELF_ATTESTED),
        NOVEMBER,
    )
    db_session.commit()
    run = made(db_session, "expansion_payment")
    [member] = loops(run.lines)
    assert first(member, "DMG")[5] == sent
    asked = "medicaid" in (asked_by or [])
    assert run.left_out["race_not_asked_by_medicaid"] == (0 if asked else 1)
    # What wasn't sent isn't recorded as disclosed.
    disclosed = {
        record
        for event in default_audit_log().access_history(uuid.UUID(dad))
        if event.action is AuditAction.READ and event.resource_type == "person_fact"
        for record in event.resource_ids
    }
    assert (answer.id in disclosed) is asked


def test_the_daily_file_sends_adds_changes_and_deletes_once(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    kid = enroll(api, worker, who["kid"])
    first_day = made(db_session, "rite_care_daily", date(2026, 11, 2))
    [added] = loops(first_day.lines)
    assert added[0][3:5] == ["021", "AI"]
    assert first(added, "DTP", "356") == ["DTP", "356", "D8", "20261101"]
    assert first(added, "HD")[1] == "021"
    assert segments(first_day.lines)[3][8] == "2"  # BGN08: a change file
    # Nothing new: an empty change file.
    assert loops(made(db_session, "rite_care_daily", date(2026, 11, 3)).lines) == []
    # A new home: a change, reason 43, from the file's day.
    moved = api.post(
        f"/v1/people/{who['kid']}/residences",
        json={
            "kind": "home",
            "living_arrangement": "private_residence",
            "address": HOME,
            "valid_from": "2026-11-04",
            "source": "self_attested",
        },
        headers=worker,
    )
    assert moved.status_code == 201
    [changed] = loops(made(db_session, "rite_care_daily", date(2026, 11, 5)).lines)
    assert changed[0][3:5] == ["001", "43"]
    assert first(changed, "DTP", "303") == ["DTP", "303", "D8", "20261105"]
    assert first(changed, "HD")[1] == "001"
    # The enrollment ends: a delete, with the last day.
    ended = api.post(
        f"/v1/people/{who['kid']}/facts/managed_care_enrollment/{kid}/end",
        json={"ended_on": "2026-11-20"},
        headers=worker,
    )
    assert ended.status_code == 204, ended.text
    [deleted] = loops(made(db_session, "rite_care_daily", date(2026, 11, 21)).lines)
    assert deleted[0][3:5] == ["024", "AI"]
    assert first(deleted, "DTP", "357") == ["DTP", "357", "D8", "20261119"]
    assert first(deleted, "HD")[1] == "024"
    assert loops(made(db_session, "rite_care_daily", date(2026, 11, 22)).lines) == []


def test_a_new_pay_level_and_a_withdrawn_enrollment(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    teen = enroll(api, worker, who["teen"])
    sex(api, worker, who["teen"], "male")
    made(db_session, "rite_care_daily", date(2026, 11, 2))
    sex(api, worker, who["teen"], "female")  # corrected: another rate cell
    [changed] = loops(made(db_session, "rite_care_daily", date(2026, 11, 3)).lines)
    assert changed[0][3:5] == ["001", "33"]
    assert first(changed, "REF", "1L")[2] == "017"
    assert first(changed, "HD")[4] == "013"  # HD04: the old capitation code
    assert first(changed, "DTP", "303")[3] == "20261101"
    # The enrollment was recorded in error: nothing of it stands, so it is cancelled.
    gone = api.post(
        f"/v1/people/{who['teen']}/facts/managed_care_enrollment/{teen}/end",
        json={"ended_on": "2026-11-01"},
        headers=worker,
    )
    assert gone.status_code == 204, gone.text
    [cancelled] = loops(made(db_session, "rite_care_daily", date(2026, 11, 4)).lines)
    assert cancelled[0][3] == "024"
    assert first(cancelled, "HD")[1] == "002"
    assert first(cancelled, "DTP", "348")[3] == "20261101"


def test_a_teen_with_no_sex_on_record_is_left_out_and_counted(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    enroll(api, worker, who["teen"])
    enroll(api, worker, who["kid"])
    run = made(db_session, "rite_care_roster")
    assert run.left_out == {"sex_needed": 1}
    assert len(loops(run.lines)) == 1


def test_a_pregnant_member_added_gets_the_pregnancy_loop(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    said = magi.body()
    said["people"][1] = said["people"][1] | {"pregnancy": {"due_date": "2027-03-01"}}
    created = magi.file(api, worker, said)
    verify_all(db_session)
    magi.decided(api, worker, created["application_id"])
    mom = magi.ids(created)["mom"]
    enroll(api, worker, mom)
    sex(api, worker, mom, "female")
    [added] = loops(made(db_session, "rite_care_daily", date(2026, 11, 2)).lines)
    at = added.index(["LS", "2700"])
    assert added[at:] == [
        ["LS", "2700"],
        ["LX", "1"],
        ["N1", "75", "Pregnant"],
        ["REF", "ZZ", "1"],
        ["LE", "2700"],
    ]
    # A roster doesn't repeat it: the loop goes with an add only.
    [listed] = loops(made(db_session, "rite_care_roster").lines)
    assert ["LS", "2700"] not in listed


def test_a_synthetic_ssn_and_a_language_are_sent_and_a_real_ssn_stops_the_file(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    dad = adult(api, worker, db_session)
    enroll(api, worker, dad)
    sex(api, worker, dad, "male")
    people = PersonService(db_session)
    provenance = Provenance(EvidenceSource.DOCUMENT, VerificationStatus.VERIFIED)
    people.add_identifier(uuid.UUID(dad), IdentifierType.SSN, "900-12-3456", provenance, NOVEMBER)
    [born] = people.demographics.as_of(
        date.max, where=(PersonDemographic.person_id == uuid.UUID(dad),)
    )
    people.demographics.correct(born.fact_id, provenance, preferred_language="es")
    db_session.commit()
    [member] = loops(made(db_session, "expansion_payment").lines)
    assert first(member, "REF", "ZZ") == ["REF", "ZZ", "900123456"]
    assert first(member, "LUI") == ["LUI", "LE", "spa"]
    other = adult(api, worker, db_session)
    enroll(api, worker, other)
    sex(api, worker, other, "female")
    people.add_identifier(
        uuid.UUID(other),
        IdentifierType.SSN,
        "123456789",  # outside the synthetic ranges, as a real one would be
        provenance,
        NOVEMBER,
    )
    db_session.commit()
    with pytest.raises(X12RefusedError, match="synthetic"):
        made(db_session, "expansion_payment")


# -- Medicaid Expansion, RIte Smiles ----------------------------------------------------------


def test_the_expansion_payment_file_names_the_pay_level_and_no_uncertified_amount(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    dad = adult(api, worker, db_session)
    enroll(api, worker, dad)
    sex(api, worker, dad, "female")
    run = made(db_session, "expansion_payment")
    [member] = loops(run.lines)
    assert member[0][3:5] == ["030", "XN"]
    assert first(member, "HD") == ["HD", "030", "", "HMO", "ME03"]  # a woman of 38
    assert not any(s[0] == "AMT" for s in member)  # no rate certified for 2026
    assert run.left_out == {"no_certified_rate": 1}
    assert not any(s[:2] == ["REF", "1L"] for s in member)
    # RIte Care's roster doesn't have them: they're in another program.
    assert loops(made(db_session, "rite_care_roster").lines) == []
    # The adjustment file sends no one the payment file already had.
    assert loops(made(db_session, "expansion_adjustment").lines) == []


def test_a_month_with_a_certified_rate_carries_the_amount(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dad = adult(api, worker, db_session)
    enroll(api, worker, dad)
    sex(api, worker, dad, "male")
    real = EnrollmentFile.figures.fget  # type: ignore[attr-defined]

    class Shifted:
        """The figures as if November 2026 were in SFY 2024's rating period."""

        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def get(self, key: str, on: date) -> Any:
            if key == "x12_834.capitation_rate":  # gitleaks:allow
                return self.inner.get(key, date(2024, 1, 1))
            return self.inner.get(key, on)

    monkeypatch.setattr(EnrollmentFile, "figures", property(lambda self: Shifted(real(self))))
    [member] = loops(made(db_session, "expansion_payment").lines)
    assert first(member, "HD")[4] == "ME08"
    assert first(member, "AMT") == ["AMT", "P3", "570.35"]


def test_the_dental_plan_gets_rite_smiles_children_without_a_pay_level(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    enroll(api, worker, who["kid"], "dental_pahp")
    enroll(api, worker, who["dad"], "dental_pahp")  # born in 1988: fee-for-service dental
    enroll(api, worker, who["mom"], "mental_health_pihp")  # no 834 for this kind of plan
    run = made(db_session, "rite_smiles")
    [member] = loops(run.lines)
    assert first(member, "HD") == ["HD", "030", "", "DEN"]
    assert run.left_out == {
        "no_dental_pay_level": 1,
        "born_before_rite_smiles": 1,
        "plan_type_without_834": 1,
    }


def disabled_adult(api: TestClient, worker: dict[str, str], db_session: Session) -> str:
    """Cy, 52, disabled as SSA found, on EAD Medicaid without Medicare from November 2026."""
    created = ead.file(api, worker, ead.under_65({"type": "disabled", "found_by": "ssa"}))
    verify_all(db_session)
    [decided] = ead.decide(api, worker, created["application_id"])
    assert decided["outcome"] == "pass", decided
    return str(created["people"][0]["person_id"])


@pytest.mark.parametrize(
    ("category", "level"),
    [(None, None), ("other", "RH20"), ("intellectual_disability", "RH40")],
)
def test_rhody_health_partners_by_category_and_age(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    category: str | None,
    level: str | None,
) -> None:
    cy = disabled_adult(api, worker, db_session)
    enroll(api, worker, cy)
    if category is not None:
        said = api.post(
            f"/v1/people/{cy}/facts/rhp_category",
            json={
                "attributes": {"category": category},
                "valid_from": "2026-11-01",
                "source": "document",
            },
            headers=worker,
        )
        assert said.status_code == 201, said.text
    run = made(db_session, "rhp_payment")
    if level is None:
        assert loops(run.lines) == [] and run.left_out == {"rhp_category_unknown": 1}
        return
    [member] = loops(run.lines)
    assert first(member, "HD") == ["HD", "030", "", "HMO", level]
    # Not in the adult group, nor in RIte Care.
    assert loops(made(db_session, "expansion_payment").lines) == []
    assert loops(made(db_session, "rite_care_roster").lines) == []


def test_an_adult_in_the_adult_group_is_not_in_rhody_health_partners(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    dad = adult(api, worker, db_session)
    enroll(api, worker, dad)
    assert loops(made(db_session, "rhp_payment").lines) == []


def test_who_is_in_no_managed_care_program_or_another_plan(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    created = msp.file(api, worker, msp.body())
    verify_all(db_session)
    msp.decide(api, worker, created["application_id"])
    enroll(api, worker, created["people"][0]["person_id"])
    aged = ead.file(api, worker, ead.body())
    verify_all(db_session)
    [decided] = ead.decide(api, worker, aged["application_id"])
    assert decided["outcome"] == "pass"
    enroll(api, worker, aged["people"][0]["person_id"])
    who = family(api, worker, db_session)
    enroll(api, worker, who["kid"], plan_id="SYNPLAN2")
    run = made(db_session, "rite_care_roster")
    assert loops(run.lines) == []
    # Over 65 on EAD: in no managed care program (Rhody Health Partners ends at 64).
    assert run.left_out == {"msp_only": 1, "not_in_a_managed_care_program": 1}


def test_back_to_back_enrollments_are_one_stretch(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    lineage = enroll(api, worker, who["kid"])
    ended = api.post(
        f"/v1/people/{who['kid']}/facts/managed_care_enrollment/{lineage}/end",
        json={"ended_on": "2026-11-15"},
        headers=worker,
    )
    assert ended.status_code == 204, ended.text
    enroll(api, worker, who["kid"], valid_from="2026-11-15")
    [member] = loops(made(db_session, "rite_care_roster").lines)
    assert first(member, "DTP", "348")[3] == "20261101"
    # It runs to the end of the coverage period, not to the day before the enrollment was renewed.
    assert first(member, "DTP", "349")[3] > "20261231"


def test_names_lose_their_accents_and_a_separator_holds_the_member_back(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    created = magi.file(api, worker, magi.alone(family_name="Peña", given_name="Zoë"))
    verify_all(db_session)
    magi.decided(api, worker, created["application_id"])
    accented = magi.ids(created)["dad"]
    enroll(api, worker, accented)
    sex(api, worker, accented, "female")
    run = made(db_session, "expansion_payment")
    [member] = loops(run.lines)
    assert first(member, "NM1")[3:5] == ["Pena", "Zoe"]
    other = magi.file(api, worker, magi.alone(family_name="O~Neil"))
    verify_all(db_session)
    magi.decided(api, worker, other["application_id"])
    held = magi.ids(other)["dad"]
    enroll(api, worker, held)
    sex(api, worker, held, "male")
    run = made(db_session, "expansion_payment")
    assert len(loops(run.lines)) == 1
    assert run.left_out["not_sendable"] == 1


def test_a_member_who_cant_be_priced_any_more_is_held_not_deleted(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    who = family(api, worker, db_session)
    enroll(api, worker, who["teen"])
    sex(api, worker, who["teen"], "male")
    assert len(loops(made(db_session, "rite_care_daily", date(2026, 11, 2)).lines)) == 1
    sex(api, worker, who["teen"], "unknown")
    run = made(db_session, "rite_care_daily", date(2026, 11, 3))
    # Still enrolled, though the file can't say in which rate cell: nothing is sent.
    assert loops(run.lines) == [] and run.left_out == {"sex_needed": 1}


def test_the_adjustment_file_sends_a_term_without_a_last_day_of_change(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
) -> None:
    dad = adult(api, worker, db_session)
    lineage = enroll(api, worker, dad)
    sex(api, worker, dad, "male")
    made(db_session, "expansion_payment")
    gone = api.post(
        f"/v1/people/{dad}/facts/managed_care_enrollment/{lineage}/end",
        json={"ended_on": "2026-11-01"},
        headers=worker,
    )
    assert gone.status_code == 204, gone.text
    [termed] = loops(made(db_session, "expansion_adjustment").lines)
    assert termed[0][3] == "024"
    assert not any(s[:2] == ["DTP", "357"] for s in termed)
    assert not any(s[:2] == ["REF", "1L"] for s in termed)
    assert first(termed, "HD")[1] == "002"


@pytest.mark.parametrize("problem", ["draft", "no_rate"])
def test_a_capitation_figure_that_cant_be_used(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    dad = adult(api, worker, db_session)
    enroll(api, worker, dad)
    sex(api, worker, dad, "male")
    real = EnrollmentFile.figures.fget  # type: ignore[attr-defined]

    class Figures:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def get(self, key: str, on: date) -> Any:
            if key != "x12_834.capitation_rate":
                return self.inner.get(key, on)
            if problem == "draft":
                raise UnreviewedParameterError(f"{key} is an unreviewed llm-draft value")
            return SimpleNamespace(value={"me07": "370.46"})  # none for ME08

    monkeypatch.setattr(EnrollmentFile, "figures", property(lambda self: Figures(real(self))))
    if problem == "draft":
        with pytest.raises(X12RefusedError, match="unreviewed llm-draft"):
            made(db_session, "expansion_payment")
        return
    run = made(db_session, "expansion_payment")
    [member] = loops(run.lines)
    assert not any(s[0] == "AMT" for s in member)
    assert run.left_out == {"no_certified_rate": 1}


# -- refusals, encoding, the command ----------------------------------------------------------


def test_what_is_refused(
    owner_session: Session,
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(X12RefusedError, match="no such 834"):
        made(db_session, "weekly")
    with pytest.raises(X12RefusedError, match="no managed care plan"):
        made(db_session, "rite_care_roster", plan_id="NOSUCH")
    # A plan stored outside the API with a separator in its name stops the file.
    owner_session.add(
        ManagedCarePlan(plan_id="BADNAME", name="A~B", fein="00-0000002", trading_partner_id="T")
    )
    owner_session.commit()
    with pytest.raises(X12RefusedError, match="N102 holds a separator"):
        made(db_session, "rite_care_roster", plan_id="BADNAME")
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    with pytest.raises(X12RefusedError, match="never in production"):
        made(db_session, "rite_care_roster")
    assert db_session.scalars(select(X12Interchange)).all() == []


def test_draft_figures_are_refused_outside_demo_mode(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    who = family(api, worker, db_session)
    enroll(api, worker, who["kid"])

    class Drafts:
        def get(self, key: str, on: date) -> Any:
            raise UnreviewedParameterError(
                f"{key} on {on.isoformat()} is an unreviewed llm-draft value"
            )

    monkeypatch.setattr(EnrollmentFile, "figures", property(lambda self: Drafts()))
    with pytest.raises(X12RefusedError, match="unreviewed llm-draft"):
        made(db_session, "rite_care_roster")
    db_session.rollback()
    assert db_session.scalars(select(X12Interchange)).all() == []


def test_plain_text_and_what_can_be_sent() -> None:
    assert plain("Peña Ñúñez Zoë") == "Pena Nunez Zoe"
    assert sendable("Pena", None, "")
    assert not sendable("O~Neil")
    assert not sendable("Łukasz")  # a letter with no mark to take off


def test_segments_refuse_separators_and_drop_empty_ends() -> None:
    assert segment("HD", "030", None, "HMO", None) == "HD*030**HMO~"
    assert (
        segment("DMG", "D8", "20000101", "F", None, ["7", "RET", ""]) == "DMG*D8*20000101*F**7:RET~"
    )
    for bad in ("A*B", "A~B", "A:B", "A^B", "Ä"):
        with pytest.raises(EdiError):
            segment("NM1", bad)
    with pytest.raises(EdiError, match="ISA13"):
        envelope([], Parties("A", "B"), 0, MADE)
    wrapped = envelope([segment("BGN", "00")], Parties("056000522", "P"), 7, MADE)
    assert wrapped[2] == "ST*834*000000007*005010X220A1~"
    assert wrapped[4] == "SE*3*000000007~"


def test_pay_levels_follow_the_rate_cells() -> None:
    rite_care = {
        "mf_under_1": "001",
        "mf_1_5": "005",
        "mf_6_14": "009",
        "m_15_44": "013",
        "f_15_44": "017",
        "mf_45_up": "021",
    }
    assert pay_level(rite_care, "mf", 0) == "001"
    assert pay_level(rite_care, "m", 1) == "005"
    assert pay_level(rite_care, "f", 14) == "009"
    assert pay_level(rite_care, "m", 15) == "013"
    assert pay_level(rite_care, "f", 44) == "017"
    assert pay_level(rite_care, "mf", 15) is None  # needs a sex
    assert pay_level(rite_care, "f", 70) == "021"
    cells = {"bad key": "X", "other_21_44": "RH10", "other_45_up": "RH20"}
    assert pay_level(cells, "other", 45) == "RH20"
    assert pay_level({"f_19_24": "ME01"}, "f", 25) is None
    assert age_on(date(2000, 11, 2), NOVEMBER.replace(year=2026)) == 25
    assert age_on(date(2000, 11, 1), NOVEMBER.replace(year=2026)) == 26


def test_the_command_writes_the_file_and_prints_counts_only(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    plan: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    who = family(api, worker, db_session)
    enroll(api, worker, who["kid"])
    enroll(api, worker, who["teen"])
    db_session.commit()
    out = tmp_path / "834.edi"
    capsys.readouterr()
    assert cli.main(["834", "rite_care_roster", "SYNPLAN1", "2026-11-15", str(out)]) == 0
    lines = out.read_text(encoding="ascii").splitlines()
    assert lines[0].startswith("ISA*") and lines[-1].startswith("IEA*1*")
    told, _ = capsys.readouterr()
    assert "1 member loops" in told
    assert "030: 1" in told
    assert "left out, a rate cell by sex, and no sex at birth on record: 1" in told
    names = {p["given_name"] for p in magi._family()} | {p["family_name"] for p in magi._family()}
    assert not names & set(told.split())
    assert cli.main(["834", "rite_care_roster", "SYNPLAN1", "2026-13-01", str(out)]) == 2
    assert cli.main(["eligible"]) == 2
    assert cli.main(["834", "weekly", "SYNPLAN1", "2026-11-01", str(tmp_path / "x")]) == 1
    assert "no such 834 file" in capsys.readouterr().err
    assert not (tmp_path / "x").exists()
