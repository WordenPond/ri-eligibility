"""What the T-MSIS Eligible file reports beyond eligibility (#50), recorded through the API.

A worker records contact, the voluntary section 4302 answers and enrollment the State runs
outside eligibility; the file reports each in its segment, read back at CMS's positions. The
situational elements are filled from what is on record, and left blank otherwise.
"""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.case import Case
from app.models.determinations import EligibilitySegment
from app.models.financial import Frequency, IncomeType
from app.models.status import DisabilitySource, DisabilityType
from app.models.tmsis import MsisId
from app.notices.snap import RHODE_ISLAND
from app.services import medicaid_changes
from app.services.audit import default_audit_log
from app.services.evidence import Provenance
from app.services.financial import FinancialEvidence
from app.services.status import StatusEvidence
from tests import test_ltss_applications as ltss
from tests import test_magi_applications as magi
from tests import test_msp_applications as msp
from tests import test_one_application as one
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_tmsis_eligible import NOVEMBER, _numbered, family, records, written

pytestmark = pytest.mark.db

reviewed = magi.reviewed
registered = magi.registered
worker = magi.worker
FROM = "2026-11-01"
HOME = {"line1": "1 Synthetic Way", "city": "Providence", "state": "RI", "zip5": "02903"}
PHONE = "4015550123"  # 555-0100 to 555-0199 are set aside for fiction
NPI = "9999999991"


def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def made(db_session: Session, month: date = NOVEMBER) -> Any:
    """The file, made today: what was recorded through the API since the test began counts."""
    db_session.rollback()
    return written(db_session, month, today())


def fact(
    api: TestClient, headers: dict[str, str], person: str, code: str, attributes: Any, **more: Any
) -> Any:
    body = {"attributes": attributes, "valid_from": FROM, "source": "caseworker"} | more
    return api.post(f"/v1/people/{person}/facts/{code}", json=body, headers=headers)


def recorded(api: TestClient, headers: dict[str, str], person: str, code: str, said: Any) -> Any:
    response = fact(api, headers, person, code, said)
    assert response.status_code == 201, response.text
    return response.json()


def home(api: TestClient, headers: dict[str, str], person: str, address: Any, **more: Any) -> Any:
    body = {
        "kind": "home",
        "living_arrangement": "private_residence",
        "address": address,
        "valid_from": FROM,
        "source": "self_attested",
    } | more
    return api.post(f"/v1/people/{person}/residences", json=body, headers=headers)


def numbers(db_session: Session) -> dict[str, str]:
    """Each person's MSIS number, by person id."""
    return {str(m.person_id): m.number for m in db_session.scalars(select(MsisId))}


def of(rows: list[dict[str, str]], msis: str) -> list[dict[str, str]]:
    return [r for r in rows if r["MSIS-IDENTIFICATION-NUM"] == msis]


def test_everything_a_worker_records_is_reported(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    dad = who["dad"]
    assert home(api, worker, dad, HOME).status_code == 201
    mailing = {"line1": "2 Synthetic Way", "city": "Newport", "state": "RI", "zip5": "02840"}
    assert home(api, worker, dad, mailing, kind="mailing").status_code == 201
    recorded(api, worker, dad, "phone", {"number": PHONE, "kind": "cell"})
    recorded(
        api,
        worker,
        dad,
        "race_ethnicity",
        {
            "ethnicity": ["puerto_rican"],
            "asked_by": ["medicaid"],
            "race": ["black", "other"],
            "race_other": "Taino",
            "american_indian_alaska_native_definition": False,
        },
    )
    recorded(api, worker, dad, "functional_disability", {"walking": True, "hearing": False})
    recorded(
        api,
        worker,
        dad,
        "managed_care_enrollment",
        {"plan_id": "RIPLAN01", "plan_type": "comprehensive_mco"},
    )
    recorded(
        api,
        worker,
        dad,
        "health_home",
        {
            "spa_name": "Synthetic Health Home SPA",
            "entity_name": "Synthetic Health Home",
            "provider_number": "HH0001",
            "conditions": ["asthma", "other"],
            "other_condition": "Sickle cell disease",
        },
    )
    recorded(
        api, worker, dad, "pharmacy_lock_in", {"provider_number": "PH0001", "provider_type": "47"}
    )
    mfp = recorded(
        api,
        worker,
        dad,
        "money_follows_the_person",
        {"lives_with_family": True, "institution": "nursing_facility", "residence": "apartment"},
    )
    ended = api.post(
        f"/v1/people/{dad}/facts/money_follows_the_person/{mfp['lineage_id']}/end",
        json={
            "ended_on": "2026-11-20",
            "attributes": {
                "ended_reason": "reinstitutionalized",
                "reinstitutionalized_reason": "health_decline",
            },
        },
        headers=worker,
    )
    assert ended.status_code == 204, ended.text
    recorded(api, worker, dad, "demonstration_1115a", {"model_name": "Synthetic Model"})
    # A second health home, with no provider number: its own SPA record, no provider record.
    recorded(
        api,
        worker,
        who["mom"],
        "health_home",
        {"spa_name": "Synthetic SPA", "entity_name": "Second Home", "conditions": ["overweight"]},
    )
    recorded(api, worker, dad, "hcbs_condition", {"conditions": ["aged", "brain_injury"]})
    run = made(db_session)
    assert run.left_out == {}
    msis = numbers(db_session)
    his = msis[dad]

    [house, mail] = sorted(
        of(records(run.lines, "ELG00004"), his), key=lambda r: r["ELIGIBLE-ADDR-TYPE"]
    )
    assert {k: house[k] for k in house if k.startswith(("ELIGIBLE", "TYPE"))} == {
        "ELIGIBLE-ADDR-TYPE": "01",
        "ELIGIBLE-ADDR-LN1": "1 SYNTHETIC WAY",
        "ELIGIBLE-ADDR-LN2": "",
        "ELIGIBLE-ADDR-LN3": "",
        "ELIGIBLE-CITY": "PROVIDENCE",
        "ELIGIBLE-STATE": "RI",
        "ELIGIBLE-ZIP-CODE": "02903",
        "ELIGIBLE-COUNTY-CODE": "007",  # Providence County, from the ZIP code
        "ELIGIBLE-PHONE-NUM": PHONE,
        "TYPE-OF-LIVING-ARRANGEMENT": "Private residence",
        "ELIGIBLE-ADDR-EFF-DATE": "20261101",
        "ELIGIBLE-ADDR-END-DATE": "99991231",
    }
    assert (mail["ELIGIBLE-ADDR-TYPE"], mail["ELIGIBLE-COUNTY-CODE"]) == ("06", "005")

    assert [r["ETHNICITY-CODE"] for r in of(records(run.lines, "ELG00015"), his)] == ["2"]
    races = of(records(run.lines, "ELG00016"), his)
    assert [(r["RACE"], r["RACE-OTHER"]) for r in races] == [("002", ""), ("018", "Taino")]
    assert {r["AMERICAN-INDIAN-ALASKA-NATIVE-INDICATOR"] for r in races} == {"0"}
    assert [r["DISABILITY-TYPE-CODE"] for r in of(records(run.lines, "ELG00017"), his)] == ["04"]
    # Nobody else answered: 'unspecified', from the day they are first reported.
    for person in ("mom", "kid", "teen"):
        theirs = msis[who[person]]
        [ethnicity] = of(records(run.lines, "ELG00015"), theirs)
        [race] = of(records(run.lines, "ELG00016"), theirs)
        assert (ethnicity["ETHNICITY-CODE"], race["RACE"]) == ("6", "017")
        assert ethnicity["ETHNICITY-DECLARATION-EFF-DATE"] == "20261101"
        assert race["AMERICAN-INDIAN-ALASKA-NATIVE-INDICATOR"] == ""
        assert not of(records(run.lines, "ELG00017"), theirs)

    [plan] = records(run.lines, "ELG00014")
    assert (plan["MANAGED-CARE-PLAN-ID"], plan["MANAGED-CARE-PLAN-TYPE"]) == ("RIPLAN01", "01")
    assert plan["MANAGED-CARE-PLAN-ENROLLMENT-EFF-DATE"] == "20261101"
    [second, spa] = sorted(
        records(run.lines, "ELG00006"), key=lambda r: r["HEALTH-HOME-ENTITY-NAME"]
    )
    assert second["HEALTH-HOME-ENTITY-NAME"] == "Second Home"
    assert second["MSIS-IDENTIFICATION-NUM"] == msis[who["mom"]]
    assert spa["HEALTH-HOME-ENTITY-NAME"] == "Synthetic Health Home"
    assert spa["HEALTH-HOME-ENTITY-EFF-DATE"] == "20261101"
    [provider] = records(run.lines, "ELG00007")
    assert provider["HEALTH-HOME-PROV-NUM"] == "HH0001"
    conditions = of(records(run.lines, "ELG00008"), his)
    assert [
        (c["HEALTH-HOME-CHRONIC-CONDITION"], c["HEALTH-HOME-CHRONIC-CONDITION-OTHER-EXPLANATION"])
        for c in conditions
    ] == [("C", ""), ("H", "Sickle cell disease")]
    [lock_in] = records(run.lines, "ELG00009")
    assert (lock_in["LOCKIN-PROV-TYPE"], lock_in["LOCKED-IN-SRVCS"]) == ("47", "")
    [moved] = records(run.lines, "ELG00010")
    assert {k: moved[k] for k in moved if k.startswith("MFP")} == {
        "MFP-LIVES-WITH-FAMILY": "1",
        "MFP-QUALIFIED-INSTITUTION": "01",
        "MFP-QUALIFIED-RESIDENCE": "03",
        "MFP-REASON-PARTICIPATION-ENDED": "03",
        "MFP-REINSTITUTIONALIZED-REASON": "03",
        "MFP-ENROLLMENT-EFF-DATE": "20261101",
        "MFP-ENROLLMENT-END-DATE": "20261119",
    }
    [cmmi] = records(run.lines, "ELG00018")
    assert cmmi["1115A-DEMONSTRATION-IND"] == "1"
    assert [
        r["HCBS-CHRONIC-CONDITION-NON-HEALTH-HOME-CODE"] for r in records(run.lines, "ELG00020")
    ] == ["001", "007"]
    assert all(r["MSIS-IDENTIFICATION-NUM"] == his for r in [plan, spa, provider, *conditions])

    # What a decision and the record say beside the groups.
    for person in who:
        [variable] = of(records(run.lines, "ELG00003"), msis[who[person]])
        married = person in ("dad", "mom")
        assert variable["MARITAL-STATUS"] == ("19" if married else "")
        assert variable["APPLICATION-SIGNATURE-DATE"] == "20261104"
        assert variable["INCOME-CODE"] == "01"  # about 91% of the poverty guideline
        [determinant] = of(records(run.lines, "ELG00005"), msis[who[person]])
        assert determinant["CONTINUOUS-ELIGIBILITY-CODE"] == ("" if married else "001")
        assert determinant["TANF-CASH-CODE"] == ""
        assert determinant["ELIGIBILITY-TERMINATION-REASON"] == ""
    due = {f"{d:%Y%m%d}" for d in db_session.scalars(select(Case.renewal_due_date)) if d}
    redetermined = {d["ELIGIBILITY-REDETERMINATION-DATE"] for d in records(run.lines, "ELG00005")}
    assert due and redetermined == due


def test_an_address_that_cant_be_sent_is_left_out_and_counted(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    # Kent and Providence counties share the ZIP code: never guessed.
    two_counties = {"line1": "3 Synthetic Way", "city": "Coventry", "state": "RI", "zip5": "02831"}
    assert home(api, worker, who["mom"], two_counties).status_code == 201
    recorded(api, worker, who["mom"], "phone", {"number": PHONE, "kind": "home"})
    away = {"line1": "4 Synthetic Way", "city": "Springfield", "state": "MA", "zip5": "01103"}
    assert home(api, worker, who["teen"], away).status_code == 201
    assert home(api, worker, who["kid"], HOME).status_code == 201  # and no telephone
    homeless = home(api, worker, who["dad"], None, living_arrangement="homeless")
    assert homeless.status_code == 201
    assert home(api, worker, who["dad"], HOME, kind="mailing").status_code == 201
    run = made(db_session)
    assert run.left_out == {"no_county": 1, "home_outside_state": 1, "no_phone": 1}
    [mailing] = records(run.lines, "ELG00004")  # only the father's mail: no phone needed
    assert (mailing["ELIGIBLE-ADDR-TYPE"], mailing["ELIGIBLE-PHONE-NUM"]) == ("06", "")
    assert run.people == 4  # the rest of each person is still sent


def test_a_move_ends_the_home_before_it(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, mint: Any
) -> None:
    dad = family(api, worker, db_session)["dad"]
    assert home(api, worker, dad, HOME).status_code == 201
    newport = {"line1": "2 Synthetic Way", "city": "Newport", "state": "RI", "zip5": "02840"}
    moved = home(api, worker, dad, newport, valid_from="2026-11-15")
    assert moved.status_code == 201, moved.text
    listed = api.get(f"/v1/people/{dad}/residences", headers=worker).json()["residences"]
    assert [(r["address"]["city"], r["valid_from"], r["valid_to"]) for r in listed] == [
        ("PROVIDENCE", "2026-11-01", "2026-11-15"),
        ("NEWPORT", "2026-11-15", None),
    ]
    later = home(api, worker, dad, HOME, valid_from="2026-12-01")
    assert later.status_code == 201
    # A move before the one from December 1 would overlap it.
    clash = home(api, worker, dad, HOME, valid_from="2026-11-20")
    assert (clash.status_code, clash.json()["detail"]["type"]) == (409, "residence_conflict")
    nowhere = home(api, worker, dad, None)
    assert (nowhere.status_code, nowhere.json()["detail"][0]["type"]) == (422, "address_invalid")
    assert home(api, worker, dad, HOME | {"zip5": "2903"}).status_code == 422
    assert home(api, worker, str(uuid.uuid4()), HOME).status_code == 404
    assert api.get(f"/v1/people/{uuid.uuid4()}/residences", headers=worker).status_code == 404
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    assert home(api, auditor, dad, HOME).status_code == 403
    # In the file, each home with its own dates.
    recorded(api, worker, dad, "phone", {"number": PHONE, "kind": "home"})
    run = made(db_session)
    homes = [
        (r["ELIGIBLE-CITY"], r["ELIGIBLE-ADDR-EFF-DATE"], r["ELIGIBLE-ADDR-END-DATE"])
        for r in records(run.lines, "ELG00004")
    ]
    assert homes[:2] == [
        ("PROVIDENCE", "20261101", "20261114"),
        ("NEWPORT", "20261115", "20261130"),
    ]
    read = {e.resource_type for e in default_audit_log().access_history(uuid.UUID(dad))}
    assert "residence" in read  # an address is about nobody: in the log, under no one


def test_a_fact_is_listed_ended_and_refused_with_reasons(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, mint: Any
) -> None:
    dad = family(api, worker, db_session)["dad"]
    mfp = {"lives_with_family": False, "institution": "icf_iid", "residence": "group_home"}
    said = recorded(api, worker, dad, "money_follows_the_person", mfp)
    url = f"/v1/people/{dad}/facts/money_follows_the_person"
    why = api.post(
        f"{url}/{said['lineage_id']}/end", json={"ended_on": "2026-12-01"}, headers=worker
    )
    assert (why.status_code, why.json()["detail"][0]["type"]) == (422, "why_it_ended")
    early = fact(api, worker, dad, "money_follows_the_person", mfp | {"ended_reason": "moved"})
    assert early.json()["detail"][0]["type"] == "ends_with_its_end"
    late = fact(api, worker, dad, "money_follows_the_person", mfp, valid_to="2026-12-01")
    assert late.json()["detail"][0]["type"] == "why_it_ended"
    backwards = fact(api, worker, dad, "phone", {"number": PHONE, "kind": "home"}, valid_to=FROM)
    assert backwards.json()["detail"][0]["type"] == "dates_out_of_order"
    wrong = fact(api, worker, dad, "phone", {"number": "12345", "kind": "home"})
    assert (wrong.status_code, wrong.json()["detail"][0]["type"]) == (422, "invalid")
    assert PHONE not in wrong.text
    # Type of service codes ended on September 30, 2026: a lock-in from then names none.
    lock_in = {"provider_number": "PH1", "provider_type": "47", "services": ["001"]}
    stale = fact(api, worker, dad, "pharmacy_lock_in", lock_in)
    assert [e["type"] for e in stale.json()["detail"]] == ["not_a_cms_code"]
    bad_type = fact(api, worker, dad, "pharmacy_lock_in", lock_in | {"provider_type": "99"})
    assert [e["loc"][-1] for e in bad_type.json()["detail"]] == ["provider_type", 0]
    september = fact(api, worker, dad, "pharmacy_lock_in", lock_in, valid_from="2026-09-01")
    assert september.status_code == 201, september.text
    assert fact(api, worker, dad, "not_a_kind", {}).status_code == 422
    assert fact(api, worker, str(uuid.uuid4()), "phone", {}).status_code == 404
    ended = api.post(
        f"{url}/{said['lineage_id']}/end",
        json={"ended_on": "2026-12-01", "attributes": {"ended_reason": "moved"}},
        headers=worker,
    )
    assert ended.status_code == 204, ended.text
    gone = api.post(f"{url}/{uuid.uuid4()}/end", json={"ended_on": "2026-12-01"}, headers=worker)
    assert gone.status_code == 404
    listed = api.get(url, headers=worker).json()["facts"]
    assert [(f["attributes"]["ended_reason"], f["valid_to"]) for f in listed] == [
        ("moved", "2026-12-01")
    ]
    assert api.get(f"/v1/people/{uuid.uuid4()}/facts/phone", headers=worker).status_code == 404
    assert api.get(f"/v1/people/{dad}/facts/phone", headers=worker).json() == {"facts": []}
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    assert fact(api, auditor, dad, "phone", {"number": PHONE, "kind": "home"}).status_code == 403
    events = default_audit_log().access_history(uuid.UUID(dad))
    assert any(e.resource_type == "person_fact" and e.action is AuditAction.READ for e in events)
    # The file: the September lock-in, its service no longer one CMS lists in November.
    run = made(db_session)
    [reported] = records(run.lines, "ELG00009")
    assert reported["LOCKED-IN-SRVCS"] == "" and reported["LOCKIN-EFF-DATE"] == "20260901"


def test_someone_who_chose_not_to_say_is_reported_as_unspecified(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """Kept apart from nobody having asked, though CMS's file has one code for both."""
    dad = family(api, worker, db_session)["dad"]
    recorded(
        api,
        worker,
        dad,
        "race_ethnicity",
        {"race": ["declined"], "ethnicity": ["declined"], "asked_by": ["medicaid"]},
    )
    run = made(db_session)
    his = numbers(db_session)[dad]
    [ethnicity] = of(records(run.lines, "ELG00015"), his)
    [race] = of(records(run.lines, "ELG00016"), his)
    assert (ethnicity["ETHNICITY-CODE"], race["RACE"]) == ("6", "017")


def test_a_new_answer_replaces_the_one_before_it(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    dad = family(api, worker, db_session)["dad"]
    recorded(api, worker, dad, "race_ethnicity", {"race": ["white"], "asked_by": ["medicaid"]})
    recorded(
        api, worker, dad, "race_ethnicity", {"race": ["asian_indian"], "asked_by": ["medicaid"]}
    )
    fact(
        api,
        worker,
        dad,
        "race_ethnicity",
        {"race": ["chinese"], "asked_by": ["snap"]},
        valid_from="2026-11-10",
    )
    listed = api.get(f"/v1/people/{dad}/facts/race_ethnicity", headers=worker).json()["facts"]
    # The second, given the same day, took the first one's place; the third followed it.
    assert [(f["attributes"]["race"], f["valid_to"]) for f in listed] == [
        (["asian_indian"], "2026-11-10"),
        (["chinese"], None),
    ]
    run = made(db_session)
    races = of(records(run.lines, "ELG00016"), numbers(db_session)[dad])
    assert [
        (r["RACE"], r["RACE-DECLARATION-EFF-DATE"], r["RACE-DECLARATION-END-DATE"]) for r in races
    ] == [
        ("004", "20261101", "20261109"),
        ("005", "20261110", "99991231"),
    ]


def test_disability_from_the_answers_and_from_what_was_found(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    status = StatusEvidence(db_session)
    found = Provenance(EvidenceSource.FDSH_SSA, VerificationStatus.VERIFIED)
    on = date(2026, 11, 4)
    status.record_disability(
        uuid.UUID(who["dad"]),
        DisabilityType.BLIND,
        DisabilitySource.SSA,
        found,
        on,
        determined_on=on,
    )
    status.record_disability(
        uuid.UUID(who["kid"]),
        DisabilityType.DISABLED,
        DisabilitySource.SSA,
        found,
        on,
        determined_on=on,
    )
    # Said, not found: not reported as a finding.
    said = Provenance(EvidenceSource.SELF_ATTESTED)
    status.record_disability(
        uuid.UUID(who["teen"]), DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, said, on
    )
    db_session.commit()
    none = dict.fromkeys(
        ("hearing", "seeing", "cognitive", "walking", "self_care", "errands"), False
    )
    recorded(api, worker, who["mom"], "functional_disability", none)
    recorded(api, worker, who["dad"], "functional_disability", {"seeing": True})
    run = made(db_session)
    msis = numbers(db_session)

    def types(person: str) -> list[str]:
        return [
            r["DISABILITY-TYPE-CODE"] for r in of(records(run.lines, "ELG00017"), msis[who[person]])
        ]

    assert types("dad") == ["02"]  # seeing, said and found: once
    assert types("mom") == ["08"]  # all six answered no, none found
    assert types("kid") == ["07"]  # found by SSA, no difficulty said
    assert types("teen") == []


def test_tanf_and_the_five_years_a_status_waits(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = magi.body()
    said["people"][2] |= {
        "citizenship_status": "lawful_permanent_resident",
        "status_since": "2023-03-15",
    }
    created = magi.file(api, worker, said)
    verify_all(db_session)
    assert len(magi.decided(api, worker, created["application_id"])["granted"]) == 4
    who = magi.ids(created)
    FinancialEvidence(db_session).record_income(
        uuid.UUID(who["mom"]),
        IncomeType.TANF,
        Decimal("300.00"),
        Frequency.MONTHLY,
        Provenance(EvidenceSource.TANF_AGENCY, VerificationStatus.VERIFIED),
        date(2026, 11, 4),
    )
    db_session.commit()
    run = made(db_session)
    msis = numbers(db_session)
    [mom] = of(records(run.lines, "ELG00005"), msis[who["mom"]])
    assert mom["TANF-CASH-CODE"] == "2"
    [kid] = of(records(run.lines, "ELG00003"), msis[who["kid"]])
    # A child is covered whatever the status, and the five years are still counted.
    assert (kid["IMMIGRATION-STATUS"], kid["IMMIGRATION-STATUS-FIVE-YEAR-BAR-END-DATE"]) == (
        "4",
        "20280315",
    )
    [dad] = of(records(run.lines, "ELG00003"), msis[who["dad"]])
    assert dad["IMMIGRATION-STATUS-FIVE-YEAR-BAR-END-DATE"] == ""


@pytest.mark.parametrize(("npi", "level"), [(NPI, "1"), (None, None)])
def test_care_in_a_facility_is_reported_with_its_level_and_number(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    npi: str | None,
    level: str | None,
) -> None:
    facility = {"name": "Synthetic Care Center", "admitted_on": "2026-10-01"}
    share = ltss.share(facility=facility | ({"npi": npi} if npi else {}))
    created = ltss.file(api, worker, ltss.body(share=share))
    verify_all(db_session)
    assert ltss.decide(api, worker, created["application_id"])["outcome"] == "pass"
    _numbered(db_session, created["people"][0]["person_id"])
    run = made(db_session)
    stays = records(run.lines, "ELG00013")
    if level is None:
        assert not stays and run.left_out == {"no_facility_number": 1}
        return
    [stay] = stays
    assert (stay["LTSS-LEVEL-CARE"], stay["LTSS-PROV-NUM"]) == (level, NPI)
    assert stay["LTSS-ELIGIBILITY-EFF-DATE"] == "20261101"  # coverage began after admission


def test_a_decision_that_ended_coverage_says_why(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = msp.file(api, worker, msp.body())
    application = created["application_id"]
    msp.decide(api, worker, application)
    verify_all(db_session)
    msp.decide(api, worker, application)
    _numbered(db_session, created["people"][0]["person_id"])
    msp._raise_income(db_session, "5000.00")
    [denied] = msp.decide(api, worker, application)
    assert denied["outcome"] == "fail"
    ends = today() + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _: ends)
    given = api.post(
        f"/v1/determinations/{denied['determination_id']}/notice/given",
        json={"language": "en", "method": "by_mail"},
        headers=worker,
    )
    assert given.status_code == 201, given.text
    db_session.rollback()
    [segment] = db_session.scalars(
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert segment.period.upper == ends
    # In a month before the one it ends in, nothing is said of it yet (requirement 4).
    month = ends.replace(day=1)
    before = (month - timedelta(days=1)).replace(day=1)
    told = written(db_session, before, month)
    assert {d["ELIGIBILITY-TERMINATION-REASON"] for d in records(told.lines, "ELG00005")} == {""}
    following = (month + timedelta(days=32)).replace(day=1)
    after = written(db_session, following, (following + timedelta(days=32)).replace(day=1))
    last = records(after.lines, "ELG00005")[-1]
    assert last["ELIGIBILITY-DETERMINANT-END-DATE"] == f"{ends - timedelta(days=1):%Y%m%d}"
    assert last["ELIGIBILITY-TERMINATION-REASON"] == "01"  # income over the limit
    assert last["ELIGIBILITY-TERMINATION-REASON-OTHER-TYPE-TEXT"] == ""


def test_the_application_asks_the_voluntary_questions_and_records_only_answers(
    api: TestClient, reviewed: None, db_session: Session, mint: Any
) -> None:
    headers = bearer(mint(sub="worker-0042"))
    body = one.alone(
        phone={"number": PHONE, "kind": "cell"},
        race_ethnicity={"ethnicity": ["not_hispanic"], "race": ["korean"]},
        disability_questions={"errands": True, "hearing": False},
    )
    body["snap"] = one.SNAP
    body["living_together"] = [["parent"]]
    one.file(api, headers, body)
    said = {code: value for (_, code), value in one.facts(db_session).items()}
    assert said["phone"] == {"number": PHONE, "kind": "cell"}
    assert said["race_ethnicity"] == {
        "ethnicity": ["not_hispanic"],
        "race": ["korean"],
        "asked_by": ["snap"],  # the one program applied for
    }
    assert said["functional_disability"] == {"errands": True, "hearing": False}
    # Nothing said is nothing recorded, not a "no".
    db_session.rollback()
    quiet = one.alone(race_ethnicity={}, disability_questions={})
    quiet["snap"] = one.SNAP
    quiet["living_together"] = [["parent"]]
    quiet["people"][0]["given_name"] = "Quiet"
    before = len(one.facts(db_session))
    one.file(api, headers, quiet)
    codes = [code for _, code in one.facts(db_session)]
    assert len(one.facts(db_session)) >= before
    assert codes.count("race_ethnicity") == 1 and codes.count("functional_disability") == 1


def test_which_program_asked_has_to_be_said(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    dad = family(api, worker, db_session)["dad"]
    for said, kind in (
        ({"race": ["white"]}, "who_asked"),
        ({"asked_by": ["snap"]}, "invalid"),
        ({"race": ["white"], "asked_by": ["snap", "snap"]}, "invalid"),
        ({"race": ["white"], "asked_by": []}, "invalid"),
    ):
        refused = fact(api, worker, dad, "race_ethnicity", said)
        assert refused.status_code == 422
        assert [d["type"] for d in refused.json()["detail"]] == [kind]
    for answer in ({"race": ["white"]}, {"american_indian_alaska_native_definition": False}):
        recorded(api, worker, dad, "race_ethnicity", answer | {"asked_by": ["snap"]})


def test_a_death_on_record_is_reported_once_and_a_retracted_one_never(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """DATE-OF-DEATH (ELG00002) from the death on record (#52): one a person, from their
    record or one merged into it, and gone again when it was reported in error."""
    who = family(api, worker, db_session)
    url = f"/v1/people/{who['dad']}/death"
    died = {"died_on": "2026-11-12", "reported_by": "vital_records", "source": "document"}
    assert api.post(url, json=died, headers=worker).status_code == 201
    run = made(db_session)
    msis = numbers(db_session)
    deaths = {
        r["MSIS-IDENTIFICATION-NUM"]: r["DATE-OF-DEATH"] for r in records(run.lines, "ELG00002")
    }
    assert deaths == {msis[who[p]]: ("20261112" if p == "dad" else "") for p in who}
    retracted = api.post(f"{url}/retraction", json={"source": "document"}, headers=worker)
    assert retracted.status_code in (200, 201, 204), retracted.text
    again = made(db_session)
    assert {r["DATE-OF-DEATH"] for r in records(again.lines, "ELG00002")} == {""}
