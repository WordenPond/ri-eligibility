"""One person's Medicaid record as a NIEM 6.0 message (#49), recorded through the API.

What may be in a record is shared with the FHIR bundle and tested in ``test_fhir.py`` too; here,
that this format keeps to it, and what each record becomes. People are synthetic."""

import copy
import json
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.config import Environment, get_settings
from app.interop import __main__ as cli
from app.interop import record as records
from app.interop.niem import message as niem
from app.interop.niem import schema as checked
from app.interop.niem.schema import message_schema, problems
from app.interop.niem.writer import NiemRun, write
from app.interop.record import UNRELATED, ExchangeRefusedError
from app.models.determinations import EligibilitySegment
from app.models.household import RelationshipType
from app.models.person import IdentifierType, NameUse
from app.models.status import CoverageType, MedicarePart
from app.notices.snap import RHODE_ISLAND
from app.services.audit import default_audit_log
from app.services.household import HouseholdGraph
from app.services.person import NameIn, PersonNotFoundError, PersonService
from app.services.status import StatusEvidence
from tests import test_magi_applications as magi
from tests import test_msp_applications as msp
from tests import test_representatives as reps
from tests.auth_helpers import bearer
from tests.test_fhir import MADE, ON, SAID, ann, granted
from tests.test_tmsis_eligible import family
from tests.test_x12_834 import PLAN, enroll

reviewed = magi.reviewed
registered = magi.registered
worker = magi.worker
db = pytest.mark.db

Said = dict[str, Any]
XS = "{http://www.w3.org/2001/XMLSchema}"


def written(session: Session, person: str, on: date = ON, made: datetime = MADE) -> NiemRun:
    session.rollback()
    run = write(session, uuid.UUID(person), on, made)
    session.commit()
    return run


def record_of(run: NiemRun) -> Said:
    said: Said = run.message[niem.MESSAGE]
    return said


def urn(person: object) -> Said:
    return {"@id": f"urn:uuid:{person}"}


# -- the check against the schema ----------------------------------------------------------

PERSON = "00000000-0000-4000-8000-000000000001"


def small() -> Said:
    namespaces = message_schema()["properties"]["@context"]["properties"]
    return {
        "@context": {prefix: said["const"] for prefix, said in namespaces.items()},
        niem.MESSAGE: {
            "rie:TestDataIndicator": True,
            "nc:DocumentCreationDate": {"nc:DateTime": "2026-12-24T09:30:00-05:00"},
            "rie:RecordDate": {"nc:Date": "2026-12-01"},
            "rie:RecordSubjectPerson": {
                **urn(PERSON),
                "nc:PersonName": [
                    {"nc:PersonGivenName": "Ann", "nc:PersonNameCategoryCode": "Legal"}
                ],
            },
            "hs:SocialServiceProgram": [
                {
                    **urn(PERSON),
                    "nc:ActivityName": "Medicaid",
                    "nc:ProgramPerson": urn(PERSON),
                    "nc:ProgramAdministrator": {
                        "nc:EntityOrganization": {"nc:OrganizationName": "Rhode Island Medicaid"}
                    },
                    "hs:ProgramEligibleStartDate": {"nc:Date": "2026-11-01"},
                }
            ],
        },
    }


def test_a_valid_message_has_no_problems() -> None:
    assert problems(small()) == []


NAME = ("rie:RecordSubjectPerson", "nc:PersonName")


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        (("nc:PersonHousehold",), {}, "nc:PersonHousehold: no such property"),
        ((*NAME, 0, "nc:PersonFirstName"), "Ann", "nc:PersonFirstName: no such property"),
        ((*NAME, 0, "nc:PersonNameCategoryCode"), "Real", "Code: not a value of its list"),
        ((*NAME, 0, "nc:PersonGivenName"), " ", "GivenName: not written as it should be"),
        ((*NAME, 0, "nc:PersonGivenName"), 7, "GivenName: string expected"),
        ((*NAME, 0), {}, "nc:PersonName: empty"),
        (NAME, [], "nc:PersonName: empty"),
        (NAME, {"nc:PersonGivenName": "Ann"}, "nc:PersonName: array expected"),
        (("rie:RecordSubjectPerson", "@id"), PERSON, "@id: not written as it should be"),
        (("rie:RecordSubjectPerson",), {"nc:PersonSexText": "female"}, "@id: required"),
        (("rie:RecordDate", "nc:Date"), "12/01/2026", "nc:Date: not written as it should be"),
        (("rie:RecordDate", "nc:Date"), "20261201", "nc:Date: not written as it should be"),
        (("rie:RecordDate", "nc:Date"), "2026-02-30", "nc:Date: not written as it should be"),
        (
            ("nc:DocumentCreationDate", "nc:DateTime"),
            "2026-12-24T09:30:00",
            "nc:DateTime: not written as it should be",
        ),
        (("rie:TestDataIndicator",), "true", "rie:TestDataIndicator: boolean expected"),
        (("hs:SocialServiceProgram",), None, "hs:SocialServiceProgram: array expected"),
    ],
)
def test_what_the_schema_refuses(path: tuple[Any, ...], value: Any, expected: str) -> None:
    wrong = copy.deepcopy(small())
    at: Any = wrong[niem.MESSAGE]
    for step in path[:-1]:
        at = at[step]
    at[path[-1]] = value
    [found] = problems(wrong)
    assert found.endswith(expected)


def test_the_schema_has_what_our_model_defines() -> None:
    """``make niem-schema`` was run after the last change to ``message.xsd``."""
    model = ET.parse(checked.FILE.with_name("message.xsd")).getroot()  # noqa: S314 (our own file)
    ours = {f"rie:{e.attrib['name']}" for e in model.findall(f"{XS}element")}
    types = message_schema()["$defs"].values()
    used = {name for t in types for name in t["properties"]} | {niem.MESSAGE}
    assert {n for n in used if n.startswith("rie:")} == {
        n for n in ours if not n.endswith("Augmentation")
    }


def test_a_message_of_another_kind_is_refused() -> None:
    assert problems([]) == ["message: object expected"]
    other = small()
    other["@context"]["nc"] = "https://example.org/"
    assert problems(other) == ["message.@context.nc: not a value of its list"]


def test_the_schema_says_nothing_that_is_not_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checked, "message_schema", lambda: {"maxLength": 3})
    with pytest.raises(NotImplementedError, match="maxLength"):
        problems("Ann")


# -- every value of ours has its place -----------------------------------------------------


def test_every_relationship_says_who_is_who() -> None:
    held = Range(date(2026, 11, 1), None, bounds="[)")
    for kind in set(RelationshipType) - UNRELATED:

        class Row:
            valid_period = held

        me, them = uuid.uuid4(), uuid.uuid4()
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(niem, "source", lambda *_: [])
            other = records.Relative(them, kind, Row(), None)  # type: ignore[arg-type]
            association, said = niem.relationship(me, other)
        if kind in niem.PARENT_CHILD:
            elder = "parent" in kind
            assert said["hs:Parent"] == urn(them if elder else me)
            assert said["hs:Child"] == urn(me if elder else them)
        elif kind in niem.UNION:
            assert said["nc:Person"] == [urn(me), urn(them)]
        else:
            assert association == "rie:RelatedPersonAssociation"
            assert (said["nc:Person"], said["rie:RelatedPerson"]) == (urn(me), urn(them))
            assert said["nc:AssociationDescriptionText"] == kind.replace("_", " ")
        assert association in message_schema()["$defs"]["rie:MedicaidRecordType"]["properties"]


def test_a_date_range_includes_its_last_day() -> None:
    assert niem.dates(Range(date(2026, 11, 1), date(2027, 11, 1), bounds="[)")) == {
        "nc:StartDate": {"nc:Date": "2026-11-01"},
        "nc:EndDate": {"nc:Date": "2027-10-31"},
    }


# -- a record ------------------------------------------------------------------------------


@db
def test_a_fathers_record(
    api: TestClient,
    worker: dict[str, str],
    mint: Any,
    reviewed: None,
    db_session: Session,
) -> None:
    who = family(api, worker, db_session)
    admin = bearer(mint(sub="policy-0001", roles=["policy_admin"]))
    assert api.post("/v1/managed-care-plans", json=PLAN, headers=admin).status_code == 201
    enroll(api, worker, who["dad"])
    phone = {
        "attributes": {"number": "4015550123", "kind": "cell"},
        "valid_from": "2026-11-01",
        "source": "caseworker",
    }
    done = api.post(f"/v1/people/{who['dad']}/facts/phone", json=phone, headers=worker)
    assert done.status_code == 201, done.text
    run = written(db_session, who["dad"])
    said = record_of(run)
    # What is written is what anyone else reads back.
    assert problems(json.loads(json.dumps(run.message))) == []
    assert said["rie:TestDataIndicator"] is True
    assert said["rie:RecordDate"] == {"nc:Date": "2026-12-01"}

    dad = said["rie:RecordSubjectPerson"]
    assert dad["@id"] == urn(who["dad"])["@id"]
    [legal] = dad["nc:PersonName"]
    assert legal["nc:PersonNameCategoryCode"] == "Legal"
    assert legal["nc:Metadata"][0]["rie:VerificationStatusText"] == "verified"
    [number] = dad["nc:PersonOtherIdentification"]
    assert number["nc:IdentificationCategoryText"] == "MSIS identification number"
    assert "nc:PersonSSNIdentification" not in dad
    [reached] = dad["nc:PersonContactInformation"]
    assert reached["nc:ContactTelephoneNumber"] == {
        "nc:FullTelephoneNumber": {"nc:TelephoneNumberFullID": "4015550123"},
        "nc:TelephoneNumberCategoryText": "cell",
    }

    # The others: who they are to him and their names, and nothing else of theirs.
    others = {p["@id"]: p for p in said["nc:Person"]}
    assert others.keys() == {urn(who[ref])["@id"] for ref in ("mom", "kid", "teen")}
    assert all(p.keys() == {"@id", "nc:PersonName"} for p in others.values())
    [union] = said["nc:PersonUnionAssociation"]
    assert union["nc:Person"] == [urn(who["dad"]), urn(who["mom"])]
    # On record, a couple is spouses: whether by marriage or a civil union isn't.
    assert union["nc:AssociationDescriptionText"] == "spouse"
    assert "nc:PersonUnionCategoryCode" not in union
    children = said["hs:ParentChildAssociation"]
    assert {c["hs:Child"]["@id"] for c in children} == {
        urn(who[ref])["@id"] for ref in ("kid", "teen")
    }
    assert all(c["hs:Parent"] == urn(who["dad"]) for c in children)
    [together] = said["nc:PersonAssociation"]
    assert together["nc:Person"][0] == urn(who["dad"])
    assert len(together["nc:Person"]) == 4

    # His coverage, each with its own dates.
    [program] = said["hs:SocialServiceProgram"]
    assert program["nc:ActivityName"] == "Medicaid"
    assert program["nc:ProgramPerson"] == urn(who["dad"])
    assert program["hs:ProgramEligibleStartDate"] == {"nc:Date": "2026-11-01"}
    assert program["hs:ProgramEligibleEndDate"] == {"nc:Date": "2027-10-31"}
    [segment] = db_session.scalars(
        select(EligibilitySegment).where(EligibilitySegment.person_id == uuid.UUID(who["dad"]))
    )
    assert program["rie:EligibilityGroupText"] == segment.eligibility_group
    assert program["nc:Metadata"][0]["nc:SourceIDText"] == str(segment.determination_id)
    [plan] = dad["hs:HealthInsurance"]
    assert plan["nc:InsuranceCarrierName"] == PLAN["name"]
    assert plan["rie:HealthPlanID"] == PLAN["plan_id"]
    assert plan["nc:InsuranceEffectiveDateRange"] == {"nc:StartDate": {"nc:Date": "2026-11-01"}}
    assert run.objects["nc:Person"] == 3 and not run.left_out


@db
def test_race_and_ethnicity_are_sent_in_words_when_medicaid_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    dad = family(api, worker, db_session)["dad"]

    def subject(**said: Any) -> tuple[Any, Any]:
        body = {"attributes": said, "valid_from": "2026-11-01", "source": "self_attested"}
        done = api.post(f"/v1/people/{dad}/facts/race_ethnicity", json=body, headers=worker)
        assert done.status_code == 201, done.text
        run = written(db_session, dad)
        return record_of(run)["rie:RecordSubjectPerson"], run.left_out

    answers = {"race": ["samoan", "other"], "race_other": "Taino", "ethnicity": ["puerto_rican"]}
    said, left_out = subject(**answers, asked_by=["medicaid"])
    assert said["nc:PersonRaceText"] == ["Samoan", "Another race", "Taino"]
    assert said["nc:PersonEthnicityText"] == ["Puerto Rican"]
    [source] = said["nc:Metadata"]
    assert source["nc:DescriptionText"] == "race ethnicity" and not left_out
    # Declining to say is no race, and NIEM has no place to say it.
    said, left_out = subject(race=["declined"], asked_by=["medicaid"])
    assert "nc:PersonRaceText" not in said and not left_out
    said, left_out = subject(**answers, asked_by=["snap"])
    assert said.keys().isdisjoint({"nc:PersonRaceText", "nc:PersonEthnicityText", "nc:Metadata"})
    assert left_out == {"not_asked_by_medicaid": 1}


@db
def test_every_object_named_is_described_or_only_on_the_application(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    said = record_of(written(db_session, family(api, worker, db_session)["dad"]))
    described = {said["rie:RecordSubjectPerson"]["@id"], *(p["@id"] for p in said["nc:Person"])}
    on_it = {p["@id"] for a in said.pop("nc:PersonAssociation") for p in a["nc:Person"]}

    def named(value: Any) -> set[str]:
        if isinstance(value, list):
            return set().union(*map(named, value))
        if not isinstance(value, dict):
            return set()
        return named(list(value.values())) | ({value["@id"]} if value.keys() == {"@id"} else set())

    assert named(said) <= described <= on_it


@db
def test_the_disclosure_is_recorded_for_everyone_named(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    log = default_audit_log()
    before = len(log.access_history(uuid.UUID(who["kid"])))
    written(db_session, who["dad"])
    his = {
        e.resource_type
        for e in log.access_history(uuid.UUID(who["dad"]))
        if e.action is AuditAction.READ
    }
    kinds = {"person_name", "person_demographic", "relationship", "eligibility_segment", "msis_id"}
    assert kinds <= his
    assert len(log.access_history(uuid.UUID(who["kid"]))) > before


@db
def test_medicare_other_coverage_mail_and_a_death(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    person = ann(api, worker, db_session)
    her, start = uuid.UUID(person), date(2026, 11, 1)
    people, status = PersonService(db_session), StatusEvidence(db_session)
    people.add_identifier(her, IdentifierType.MEDICARE_MBI, "1EG4TE5MK73", SAID, start)
    people.add_identifier(her, IdentifierType.SSN, "900-01-0001", SAID, start)
    people.add_name(her, SAID, start, NameIn("Annie", "Example", name_use=NameUse.PREFERRED))
    status.record_medicare(her, MedicarePart.D, SAID, start, plan_id="S0000-001")
    status.record_other_coverage(
        her,
        CoverageType.EMPLOYER,
        "Synthetic insurer",
        SAID,
        start,
        policy_holder_person_id=her,
        policy_number="SYN-POLICY-1",
    )
    db_session.commit()
    mailing = {
        "kind": "mailing",
        "living_arrangement": "private_residence",
        "address": {
            "line1": "PO Box 1",
            "city": "Providence",
            "state": "RI",
            "zip5": "02903",
        },
        "valid_from": "2026-11-01",
        "source": "self_attested",
    }
    home = {
        **mailing,
        "kind": "home",
        "address": {
            "line1": "1 Example St",
            "line2": "Apt 2",
            "city": "Warwick",
            "state": "RI",
            "zip5": "02886",
        },
    }
    for path, body in (
        ("residences", mailing),
        ("residences", home),
        (
            "death",
            {"died_on": "2026-11-20", "reported_by": "family", "source": "collateral_contact"},
        ),
    ):
        done = api.post(f"/v1/people/{person}/{path}", json=body, headers=worker)
        assert done.status_code in (200, 201), done.text
    run = written(db_session, person, date(2026, 11, 30))
    said = record_of(run)
    subject = said["rie:RecordSubjectPerson"]
    numbers = {
        n["nc:IdentificationCategoryText"]: n["nc:IdentificationID"]
        for n in subject["nc:PersonOtherIdentification"]
    }
    assert numbers["Medicare Beneficiary Identifier"] == "1EG4TE5MK73"
    held = {i["nc:InsuranceCoverageCategoryText"]: i for i in subject["hs:HealthInsurance"]}
    assert held.keys() == {"Medicare Part A", "Medicare Part B", "Medicare Part D", "employer"}
    assert held["Medicare Part D"]["rie:HealthPlanID"] == "S0000-001"
    assert held["employer"]["nc:InsuranceCarrierName"] == "Synthetic insurer"
    assert subject["nc:PersonDeathDate"]["nc:Date"] == "2026-11-20"
    called = [n.get("nc:PersonNameCategoryText") for n in subject["nc:PersonName"]]
    assert called == [None, "preferred"]
    mail = [
        c["nc:ContactMailingAddress"]["nc:AddressDeliveryPointText"]
        for c in subject["nc:PersonContactInformation"]
        if "nc:ContactMailingAddress" in c
    ]
    assert mail == ["PO BOX 1"]
    # A mailing address is no residence.
    [home] = said["nc:PersonResidenceAssociation"]
    assert home["nc:Person"] == urn(person)
    assert home["nc:AssociationDescriptionText"] == "home"
    assert home["nc:Location"]["nc:Address"]["nc:AddressState"] == {"usps:StateCode": "RI"}
    lines = home["nc:Location"]["nc:Address"]["nc:AddressDeliveryPointText"]
    assert lines == "1 EXAMPLE ST, APT 2"
    text = json.dumps(run.message)
    assert not any(secret in text for secret in ("SYN-POLICY-1", "900010001", "900-01-0001"))


@db
def test_coverage_that_goes_on_has_no_last_day(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """42 CFR 435.930(b): until its renewal is decided."""
    person = ann(api, worker, db_session)
    [segment] = db_session.scalars(select(EligibilitySegment)).all()
    assert segment.period.upper is not None
    after = segment.period.upper + timedelta(days=10)
    later = datetime(after.year, after.month, after.day, 12, tzinfo=RHODE_ISLAND)
    [program] = record_of(written(db_session, person, after, later))["hs:SocialServiceProgram"]
    assert program["nc:ActivityName"] == "Medicare Savings Program"
    assert "hs:ProgramEligibleEndDate" not in program


@db
def test_representatives_and_relatives_who_may_not_be_in_it(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    couple = granted(api, worker, db_session, msp.couple())
    who = {ref: uuid.UUID(person) for ref, person in couple.items()}
    stranger = msp.file(api, worker, msp.body(people=[msp._person("ann", 1)]))["people"][0]
    outside = uuid.UUID(stranger["person_id"])
    graph, start = HouseholdGraph(db_session), date(2026, 11, 1)
    graph.relate(outside, who["ann"], RelationshipType.SIBLING, SAID, start)
    graph.relate(who["bo"], who["ann"], RelationshipType.LEGAL_GUARDIAN, SAID, start)
    db_session.commit()
    url = f"/v1/people/{who['ann']}/representatives"
    for body in (reps.medicaid(basis="guardianship", name="Lee Example"), reps.snap()):
        assert api.post(url, json=body, headers=worker).status_code == 201
    today = datetime.now(RHODE_ISLAND)
    run = written(db_session, str(who["ann"]), today.date(), today)
    said = record_of(run)
    assert run.left_out == {"not_on_the_application": 1, "snap_representative": 1}
    text = json.dumps(run.message)
    assert str(outside) not in text and "Sky Example" not in text
    # He is her husband and her guardian, and named once.
    assert [p["@id"] for p in said["nc:Person"]] == [urn(who["bo"])["@id"]]
    [guardian] = said["rie:RelatedPersonAssociation"]
    assert guardian["rie:RelatedPerson"] == urn(who["bo"])
    assert guardian["nc:AssociationDescriptionText"] == "legal guardian"
    [lee] = said["rie:AuthorizedRepresentativeAssociation"]
    assert lee["nc:Person"] == urn(who["ann"])
    assert lee["rie:RepresentativeName"] == "Lee Example"
    assert lee["rie:RepresentativeBasisText"] == "guardianship"
    assert lee["rie:RepresentativeAuthorityText"] == [
        "receive copies of notices and other communications"
    ]


# -- what is refused, and the command ------------------------------------------------------


@db
def test_what_is_never_written(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = ann(api, worker, db_session)
    with pytest.raises(PersonNotFoundError):
        written(db_session, str(uuid.uuid4()))
    with pytest.raises(ExchangeRefusedError, match="no Medicaid"):
        written(db_session, person, date(2020, 1, 1))
    with monkeypatch.context() as patch:
        patch.setattr(niem, "day", lambda _: {"nc:Date": "soon"})
        with pytest.raises(ExchangeRefusedError, match=r"not a valid message: .*nc:Date") as wrong:
            written(db_session, person)
        assert person not in str(wrong.value) and "soon" not in str(wrong.value)
    settings = get_settings().model_copy(update={"environment": Environment.PRODUCTION})
    monkeypatch.setattr(records, "get_settings", lambda: settings)
    with pytest.raises(ExchangeRefusedError, match="never in production"):
        written(db_session, person)


@db
def test_the_command(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    person = ann(api, worker, db_session)
    today = datetime.now(RHODE_ISLAND).date().isoformat()
    out = tmp_path / "record.json"
    capsys.readouterr()  # what recording her logged
    assert cli.main(["niem", person, today, str(out)]) == 0
    message = json.loads(out.read_text(encoding="utf-8"))
    assert problems(message) == []
    said = capsys.readouterr()
    assert "NIEM 6.0 test message" in said.out and "  hs:SocialServiceProgram: 1" in said.out
    name = message[niem.MESSAGE]["rie:RecordSubjectPerson"]["nc:PersonName"][0]
    for private in (person, name["nc:PersonSurName"], name["nc:PersonGivenName"]):
        assert private not in said.out + said.err
    gone = tmp_path / "none.json"
    assert cli.main(["niem", person, "2020-01-01", str(gone)]) == 1
    assert cli.main(["niem", person, "soon", str(gone)]) == 2
    assert not gone.exists()
