"""One person's Medicaid record as an HL7 FHIR R4 bundle (#49), recorded through the API.

Every bundle is checked against HL7's own definitions before it is written; the first tests hold
that check to what FHIR says. People are synthetic."""

import copy
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome, Purpose
from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource
from app.facts.enrollment import RaceEthnicityV3
from app.facts.types import AuthorizedRepresentativeV1
from app.interop import __main__ as cli
from app.interop import record as records
from app.interop.fhir import resources as fhir
from app.interop.fhir.bundle import PersonBundle, access_history
from app.interop.fhir.definitions import definitions, problems
from app.interop.record import ETHNICITY, RACE, SOURCE, ExchangeRefusedError, RecordReader
from app.models.application import Application
from app.models.audit import AuditEvent
from app.models.determinations import EligibilitySegment
from app.models.facts import PersonFact
from app.models.household import RelationshipType
from app.models.person import IdentifierType, NameUse, PersonDemographic, PersonIdentifier
from app.models.status import CoverageType, MedicarePart
from app.notices.snap import RHODE_ISLAND
from app.params import Citation
from app.rules import Criterion, EvaluationDates, Program, RelevantDate, RuleContext, RuleRegistry
from app.rules import rule as declare_rule
from app.services.audit import default_audit_log
from app.services.determinations import DeterminationService
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.household import HouseholdGraph
from app.services.person import NameIn, PersonNotFoundError, PersonService
from app.services.status import StatusEvidence
from tests import test_magi_applications as magi
from tests import test_msp_applications as msp
from tests import test_representatives as reps
from tests.auth_helpers import bearer
from tests.db_helpers import fti_access, verify_all
from tests.test_determinations import Applicant
from tests.test_tmsis_eligible import family
from tests.test_x12_834 import PLAN, enroll

reviewed = magi.reviewed
registered = magi.registered
worker = magi.worker
MADE = datetime(2026, 12, 24, 9, 30, tzinfo=RHODE_ISLAND)
ON = date(2026, 12, 1)
SAID = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=date(2026, 11, 5))
db = pytest.mark.db

Bundle = dict[str, Any]


def of_kind(bundle: Bundle, kind: str) -> list[dict[str, Any]]:
    return [e["resource"] for e in bundle.get("entry", []) if e["resource"]["resourceType"] == kind]


def written(session: Session, person: str, on: date = ON) -> Any:
    session.rollback()
    run = PersonBundle(session).write(uuid.UUID(person), on, MADE)
    session.commit()
    return run


def granted(
    api: TestClient, worker: dict[str, str], db_session: Session, said: dict[str, Any]
) -> dict[str, str]:
    """An MSP application whose facts are proved, decided and granted from November 2026."""
    created = msp.file(api, worker, said)
    verify_all(db_session)
    assert {d["outcome"] for d in msp.decide(api, worker, created["application_id"])} == {"pass"}
    return {p["ref"]: p["person_id"] for p in created["people"]}


def ann(api: TestClient, worker: dict[str, str], db_session: Session) -> str:
    return granted(api, worker, db_session, msp.body())["ann"]


# -- the check against HL7's definitions ---------------------------------------------------

PERSON = "00000000-0000-4000-8000-000000000001"


def small() -> Bundle:
    patient = {
        "resourceType": "Patient",
        "id": PERSON,
        "gender": "female",
        "name": [{"family": "Example", "given": ["Ann"]}],
    }
    group = {
        "resourceType": "Group",
        "id": "g1",
        "type": "person",
        "actual": True,
        "member": [{"entity": {"reference": f"urn:uuid:{PERSON}", "type": "Patient"}}],
    }
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "timestamp": "2026-12-24T09:30:00-05:00",
        "entry": [
            {"fullUrl": f"urn:uuid:{PERSON}", "resource": patient},
            {"fullUrl": "urn:uuid:g1", "resource": group},
        ],
    }


def test_a_valid_bundle_has_no_problems() -> None:
    assert problems(small()) == []


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        (("entry", 0, "resource", "gender"), "F", "gender: not a code of its required list"),
        (("entry", 0, "resource", "sex"), "female", "sex: no such element"),
        (
            ("entry", 0, "resource", "extension"),
            [{"url": "x"}],
            "not US Core's race or ethnicity, once",
        ),
        (("entry", 0, "resource", "extension"), [], "extension: a list expected"),
        (("entry", 1, "resource", "extension"), [{"url": "x"}], "extension: no such element"),
        (("entry", 0, "resource", "birthDate"), "02/28/1988", "birthDate: not a date"),
        (("entry", 0, "resource", "birthDate"), 1988, "birthDate: date expected"),
        (("entry", 0, "resource", "name"), {"family": "X"}, "name: a list expected"),
        (("entry", 0, "resource", "name"), [], "name: empty"),
        (("entry", 0, "resource", "name", 0), {}, "name: empty"),
        (("entry", 0, "resource", "name", 0), "Ann", "name: HumanName expected"),
        (("entry", 0, "resource", "name", 0, "family"), " ", "family: not a string"),
        (("entry", 0, "resource", "active"), "yes", "active: boolean expected"),
        (("entry", 0, "resource", "gender"), ["female"], "gender: one value expected"),
        (("entry", 0, "resource", "resourceType"), "Person", "not a resource the mapping writes"),
        (("entry", 0, "resource", "resourceType"), "Period", "not a resource the mapping writes"),
        (("entry", 1, "resource", "quantity"), -1, "quantity: not a unsignedInt"),
        (("entry", 1, "resource", "quantity"), True, "quantity: unsignedInt expected"),
        (("entry", 1, "resource", "type"), None, "type: code expected"),
        (("entry", 1, "resource", "actual"), False, "only an actual group has members"),
        (
            ("entry", 1, "resource", "member", 0, "entity", "type"),
            "Coverage",
            "entity: may not refer to that kind of resource",
        ),
        (
            ("entry", 1, "resource", "member", 0, "entity", "reference"),
            "urn:uuid:nobody",
            "entity: refers to nothing in the bundle",
        ),
        (
            ("entry", 1, "resource", "member", 0, "period"),
            {"start": "2026-12-01", "end": "2026-11-30"},
            "period: ends before it starts",
        ),
        (
            ("entry", 1, "resource", "code"),
            {"coding": [{"system": fhir.ROLE, "code": "NOPE"}]},
            "coding: not a code of its system",
        ),
        (
            ("entry", 1, "resource", "code"),
            {"coding": [{"system": fhir.ROLE, "code": "SPS", "display": "wife"}]},
            "coding: not its system's display",
        ),
        (("entry", 1, "fullUrl"), f"urn:uuid:{PERSON}", "each entry has its own fullUrl"),
        (("total",), 2, "nothing of a search or a transaction"),
        (("timestamp",), "2026-12-24", "timestamp: not a instant"),
    ],
)
def test_what_fhir_does_not_allow_is_found(
    path: tuple[Any, ...], value: Any, expected: str
) -> None:
    said = copy.deepcopy(small())
    at: Any = said
    for step in path[:-1]:
        at = at[step]
    at[path[-1]] = value
    assert any(p.endswith(expected) for p in problems(said)), problems(said)


def test_what_is_required_and_one_of_a_choice() -> None:
    said = small()
    del said["entry"][1]["resource"]["type"]
    said["entry"][0]["resource"] |= {"deceasedBoolean": True, "deceasedDateTime": "2026-12-01"}
    found = problems(said)
    assert any(p.endswith("(Group).type: required") for p in found)
    assert any(p.endswith("deceased[x]: more than one choice") for p in found)
    bare = {"resourceType": "Consent", "status": "active", "scope": {"text": "x"}}
    assert {p.split(": ", 1)[1] for p in problems(bare | {"category": [{"text": "x"}]})} == {
        "either a policy or a policyRule",
        "a patient",
    }


def test_a_problem_never_quotes_a_value() -> None:
    said = small()
    said["entry"][0]["resource"] |= {"gender": "SECRET", "birthDate": "SECRET", "name": "SECRET"}
    found = problems(said)
    assert len(found) == 3 and "SECRET" not in " ".join(found)


def test_us_cores_race_extension_is_held_to_its_parts() -> None:
    def of(extension: Any) -> list[str]:
        said = small()
        said["entry"][0]["resource"]["extension"] = extension
        return [p.split("extension", 1)[1] for p in problems(said)]

    good = fhir.own_answer({"race": ["chinese", "white"]}, "race")
    assert of(good) == []
    assert of(good * 2) == [": not US Core's race or ethnicity, once"]
    text = {"url": "text", "valueString": "x"}

    def parts(*given: Any) -> list[str]:
        return of([{"url": f"{fhir.US_CORE}ethnicity", "extension": list(given)}])

    def code(value: str, part: str = "ombCategory", display: str = "Puerto Rican") -> Any:
        coding = {"system": fhir.CDCREC, "code": value, "display": display}
        return {"url": part, "valueCoding": coding}

    assert parts() == [": one text expected"]
    assert parts(text, text) == [": one text expected"]
    assert parts(text, {"url": "other"}) == [": no such part"]
    assert parts({"url": "text", "valueCode": "x"}) == [".text: a string expected"]
    assert parts({"url": "text", "valueString": " "}) == [".text: not a string"]
    assert parts(text, code("2180-8", "detailed")) == []
    assert parts(text, code("2180-8")) == [".ombCategory: not a code of its required list"]
    assert parts(text, code("2135-2")) == [".ombCategory: not its system's display"]
    both = [code("2135-2", display="Hispanic or Latino")]
    both.append(code("2186-5", display="Not Hispanic or Latino"))
    assert parts(text, *both) == [": too many categories"]


def test_every_answer_about_race_and_ethnicity_has_its_code_and_words() -> None:
    fields = RaceEthnicityV3.model_fields
    for question, words in (("ethnicity", ETHNICITY), ("race", RACE)):
        listed = get_args(get_args(get_args(fields[question].annotation)[0])[0])
        assert (
            set(listed) - {"declined"} == words.keys() == fhir.CATEGORY_AND_DETAIL[question].keys()
        )
        for value in words:
            [said] = fhir.own_answer({question: [value]}, question)  # type: ignore[arg-type]
            assert said["extension"][-1] == {"url": "text", "valueString": words[value]}
    every = {"race": list(RACE), "race_other": "Hmong"}
    [said] = fhir.own_answer(every, "race")
    categories = [e["valueCoding"]["code"] for e in said["extension"] if e["url"] == "ombCategory"]
    assert len(categories) == 5 and "2131-1" not in categories
    assert said["extension"][-1]["valueString"].endswith("Another race; Hmong")
    assert fhir.own_answer({"race": None}, "race") == []


# -- every value of ours has its place -----------------------------------------------------


def test_every_value_is_mapped_or_left_out_on_purpose() -> None:
    assert set(RelationshipType) - fhir.RELATIONSHIP.keys() == {
        RelationshipType.UNRELATED,
        RelationshipType.WARD,
        RelationshipType.CARED_FOR_CHILD,
    }
    assert set(EvidenceSource) - SOURCE.keys() == {EvidenceSource.FDSH_IRS}
    assert set(NameUse) - fhir.NAME_USE.keys() == {NameUse.ALIAS, NameUse.MAIDEN}
    assert set(CoverageType) == fhir.OTHER_COVERAGE.keys()
    assert set(AuditAction) == fhir.ACTION.keys()
    assert set(Purpose) == fhir.PURPOSE.keys()
    assert set(Outcome) == fhir.OUTCOME.keys()
    systems = definitions()["systems"]
    assert {*fhir.RELATIONSHIP.values(), *fhir.BASIS.values()} <= systems[fhir.ROLE].keys()
    bases = AuthorizedRepresentativeV1.model_fields["basis"].annotation
    assert set(get_args(bases)) == fhir.ACTS_AS.keys()
    assert all(code in systems[system] for system, code in fhir.ACTS_AS.values())
    assert {c for c in fhir.OTHER_COVERAGE.values() if c} <= systems[fhir.ACT].keys()
    assert {c for c in fhir.PURPOSE.values() if c} <= systems[fhir.REASON].keys()


def test_a_period_includes_its_last_day() -> None:
    held = Range(date(2026, 11, 1), date(2027, 11, 1), bounds="[)")
    assert fhir.period(held) == {"start": "2026-11-01", "end": "2027-10-31"}
    assert fhir.period(Range(date(2026, 11, 1), None, bounds="[)")) == {"start": "2026-11-01"}


# -- a person's record ---------------------------------------------------------------------


@db
def test_a_fathers_record(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session, mint: Any
) -> None:
    who = family(api, worker, db_session)
    dad = who["dad"]
    admin = bearer(mint(sub="policy-0001", roles=["policy_admin"]))
    assert api.post("/v1/managed-care-plans", json=PLAN, headers=admin).status_code == 201
    enroll(api, worker, dad)
    home = {
        "kind": "home",
        "living_arrangement": "private_residence",
        "address": {
            "line1": "1 Synthetic Way",
            "line2": "Apt 2",
            "city": "Providence",
            "state": "RI",
            "zip5": "02903",
            "zip4": "0001",
        },
        "valid_from": "2026-11-01",
        "source": "self_attested",
    }
    assert api.post(f"/v1/people/{dad}/residences", json=home, headers=worker).status_code == 201
    phone = {
        "attributes": {"number": "4015550123", "kind": "cell"},
        "valid_from": "2026-11-01",
        "source": "caseworker",
    }
    assert api.post(f"/v1/people/{dad}/facts/phone", json=phone, headers=worker).status_code == 201

    run = written(db_session, dad)
    assert problems(run.bundle) == [] and not run.left_out
    [patient] = of_kind(run.bundle, "Patient")  # the family are named, never described
    born = db_session.scalars(
        select(PersonDemographic).where(PersonDemographic.person_id == uuid.UUID(dad))
    ).first()
    assert born is not None
    assert (patient["id"], patient["birthDate"]) == (dad, born.date_of_birth.isoformat())
    assert patient["gender"] == "unknown"  # nobody has said
    assert patient["name"][0]["use"] == "official"
    assert patient["telecom"] == [{"system": "phone", "value": "4015550123", "use": "mobile"}]
    address = next(a for a in patient["address"] if "period" in a and a["line"][0].startswith("1 "))
    assert address["use"] == "home" and address["postalCode"] == "02903-0001"
    medicaid_id = patient["identifier"][0]
    assert medicaid_id["type"]["coding"][0]["code"] == "MA"
    assert medicaid_id["value"].startswith("RI")
    assert patient["identifier"][1] == {"system": "urn:ietf:rfc:3986", "value": f"urn:uuid:{dad}"}

    related = of_kind(run.bundle, "RelatedPerson")
    codes = sorted(r["relationship"][0]["coding"][0]["code"] for r in related)
    assert codes == ["CHILD", "CHILD", "SPS"]  # who each is to him
    assert all(r.keys() <= set(ALLOWED_OF_A_RELATIVE) for r in related)

    [group] = of_kind(run.bundle, "Group")
    assert group["quantity"] == 4 and len(group["member"]) == 4
    refs = [m["entity"].get("reference") for m in group["member"]]
    assert refs.count(f"urn:uuid:{dad}") == 1 and refs.count(None) == 3

    medicaid, plan = of_kind(run.bundle, "Coverage")
    assert medicaid["period"] == {"start": "2026-11-01", "end": "2027-10-31"}
    assert medicaid["type"]["coding"][0]["code"] == "SUBSIDIZ"
    assert medicaid["subscriberId"] == medicaid_id["value"]
    assert medicaid["class"][0]["type"]["coding"][0]["code"] == "group"
    assert plan["payor"] == [{"type": "Organization", "display": PLAN["name"]}]
    assert plan["class"][0]["value"] == PLAN["plan_id"]
    assert plan["period"] == {"start": "2026-11-01"}

    # Where each record came from, and the decision that granted the coverage.
    sources = of_kind(run.bundle, "Provenance")
    targets = {s["target"][0]["reference"] for s in sources}
    described = {
        e["fullUrl"]
        for e in run.bundle["entry"]
        if e["resource"]["resourceType"] in ("Patient", "RelatedPerson", "Coverage")
    }
    assert targets == described
    granted = [s for s in sources if s["activity"]["text"] == "eligibility determination"]
    assert [g["target"][0]["reference"] for g in granted] == [f"urn:uuid:{medicaid['id']}"]
    assert any(s["activity"]["text"] == "person name: verified" for s in sources)
    assert run.bundle["meta"]["security"][0]["code"] == "HTEST"
    # What is written is what anyone else reads back.
    assert problems(json.loads(json.dumps(run.bundle))) == []


def own(api: TestClient, worker: dict[str, str], person: str, **said: Any) -> None:
    body = {"attributes": said, "valid_from": "2026-11-01", "source": "self_attested"}
    done = api.post(f"/v1/people/{person}/facts/race_ethnicity", json=body, headers=worker)
    assert done.status_code == 201, done.text


@db
def test_race_and_ethnicity_are_sent_when_medicaid_asked(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    dad = family(api, worker, db_session)["dad"]
    own(
        api,
        worker,
        dad,
        race=["black", "samoan"],
        ethnicity=["other_hispanic"],
        ethnicity_other="Dominican",
        asked_by=["medicaid", "snap"],
    )
    run = written(db_session, dad)
    [patient] = of_kind(run.bundle, "Patient")
    race, ethnicity = patient["extension"]
    codes = [(e["url"], e["valueCoding"]["code"]) for e in race["extension"][:-1]]
    assert codes == [
        ("ombCategory", "2054-5"),
        ("ombCategory", "2076-8"),
        ("detailed", "2080-0"),
    ]
    assert race["extension"][-1]["valueString"] == "Black or African American; Samoan"
    assert ethnicity["extension"][0]["valueCoding"]["code"] == "2135-2"
    assert ethnicity["extension"][-1]["valueString"].endswith("; Dominican")
    sources = [s["activity"]["text"] for s in of_kind(run.bundle, "Provenance")]
    assert sum(s.startswith("person fact") for s in sources) == 1
    assert not run.left_out
    row = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "race_ethnicity")
    ).one()
    read = [
        e
        for e in default_audit_log().access_history(uuid.UUID(dad))
        if e.action is AuditAction.READ and e.resource_type == "person_fact"
    ]
    assert any(row.id in e.resource_ids for e in read)

    # They chose not to say: they were asked, and have no answer.
    own(api, worker, dad, race=["declined"], asked_by=["medicaid"])
    [patient] = of_kind(written(db_session, dad).bundle, "Patient")
    [race] = patient["extension"]
    assert race["extension"][0]["valueCoding"]["code"] == "ASKU"


@db
def test_race_and_ethnicity_only_snap_asked_for_are_never_sent(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    """7 CFR 272.1(c)(1); and one from before who asked was kept is never taken as Medicaid's."""
    who = family(api, worker, db_session)
    own(api, worker, who["dad"], race=["samoan"], asked_by=["snap"])
    PersonFactService(db_session).record(
        uuid.UUID(who["mom"]), "race_ethnicity", {"race": ["samoan"]}, SAID, date(2026, 11, 1)
    )
    db_session.commit()
    for person in (who["dad"], who["mom"]):
        run = written(db_session, person)
        assert run.left_out == {"not_asked_by_medicaid": 1}
        assert "amoan" not in json.dumps(run.bundle) and "2080-0" not in json.dumps(run.bundle)


ALLOWED_OF_A_RELATIVE = (
    "resourceType",
    "id",
    "active",
    "patient",
    "relationship",
    "name",
    "period",
)


@db
def test_the_disclosure_is_recorded_for_everyone_named(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    before = len(default_audit_log().access_history(uuid.UUID(who["kid"])))
    written(db_session, who["dad"])
    his = {
        e.resource_type
        for e in default_audit_log().access_history(uuid.UUID(who["dad"]))
        if e.action is AuditAction.READ
    }
    assert {
        "person_name",
        "person_demographic",
        "relationship",
        "eligibility_segment",
        "msis_id",
    } <= his
    assert len(default_audit_log().access_history(uuid.UUID(who["kid"]))) > before


@db
def test_medicare_other_coverage_and_a_death(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    person = ann(api, worker, db_session)
    number = PersonService(db_session)
    number.add_identifier(
        uuid.UUID(person), IdentifierType.MEDICARE_MBI, "1EG4TE5MK73", SAID, date(2026, 11, 1)
    )
    status = StatusEvidence(db_session)
    status.record_medicare(
        uuid.UUID(person), MedicarePart.D, SAID, date(2026, 11, 1), plan_id="S0000-001"
    )
    for kind, holder in ((CoverageType.EMPLOYER, uuid.UUID(person)), (CoverageType.OTHER, None)):
        status.record_other_coverage(
            uuid.UUID(person),
            kind,
            f"Synthetic {kind} insurer",
            SAID,
            date(2026, 11, 1),
            policy_holder_person_id=holder,
            policy_number="SYN-POLICY-1",
        )
    db_session.commit()
    run = written(db_session, person)
    found = {c["type"]["text"]: c for c in of_kind(run.bundle, "Coverage")}
    assert found.keys() == {
        "Medicare Savings Program",
        "Medicare Part A",
        "Medicare Part B",
        "Medicare Part D",
        "employer",
        "other",
    }
    assert found["Medicare Part A"]["identifier"][0]["value"] == "1EG4TE5MK73"
    assert found["Medicare Part A"]["identifier"][0]["system"] == fhir.MBI
    assert found["Medicare Part D"]["class"][0]["value"] == "S0000-001"
    assert found["employer"]["relationship"]["coding"][0]["code"] == "self"
    assert "coding" not in found["other"]["type"] and "relationship" not in found["other"]
    assert "SYN-POLICY-1" not in json.dumps(run.bundle)
    assert "deceasedDateTime" not in of_kind(run.bundle, "Patient")[0]
    reported = {
        "died_on": "2026-11-20",
        "reported_by": "family",
        "source": "collateral_contact",
    }
    done = api.post(f"/v1/people/{person}/death", json=reported, headers=worker)
    assert done.status_code in (200, 201), done.text
    after = written(db_session, person, date(2026, 11, 30))
    assert of_kind(after.bundle, "Patient")[0]["deceasedDateTime"] == "2026-11-20"


@db
def test_coverage_that_goes_on_has_no_last_day(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 435.930(b): until its renewal is decided."""
    person = ann(api, worker, db_session)
    [segment] = db_session.scalars(select(EligibilitySegment)).all()
    assert segment.period.upper is not None
    after = segment.period.upper + timedelta(days=10)
    later = datetime(after.year, after.month, after.day, 12, tzinfo=RHODE_ISLAND)
    db_session.rollback()
    run = PersonBundle(db_session).write(uuid.UUID(person), after, later)
    savings = next(
        c
        for c in of_kind(run.bundle, "Coverage")
        if c["type"]["text"] == "Medicare Savings Program"
    )
    assert "end" not in savings["period"]
    monkeypatch.setattr(records.RenewalReader, "goes_on", lambda *_: False)
    with pytest.raises(ExchangeRefusedError, match="no Medicaid"):
        PersonBundle(db_session).write(uuid.UUID(person), after, later)


@db
def test_a_representative_is_a_consent_and_snap_stays_out(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    person = ann(api, worker, db_session)
    url = f"/v1/people/{person}/representatives"
    for said in (reps.medicaid(), reps.medicaid(basis="guardianship", name="Lee Example")):
        assert api.post(url, json=said, headers=worker).status_code == 201
    assert api.post(url, json=reps.snap(), headers=worker).status_code == 201
    today = datetime.now(RHODE_ISLAND)
    db_session.rollback()
    run = PersonBundle(db_session).write(uuid.UUID(person), today.date(), today)
    assert run.left_out == {"snap_representative": 1}
    assert "Sky Example" not in json.dumps(run.bundle)
    named = {r["id"]: r for r in of_kind(run.bundle, "RelatedPerson")}
    consents = of_kind(run.bundle, "Consent")
    assert {r["name"][0]["text"] for r in named.values()} == {"Rowan Example", "Lee Example"}
    assert len(consents) == 2
    roles = {}
    for consent in consents:
        [actor] = consent["provision"]["actor"]
        who = named[actor["reference"]["reference"].removeprefix("urn:uuid:")]
        roles[who["name"][0]["text"]] = actor["role"].get("coding", [{}])[0].get("code")
        assert consent["provision"]["type"] == "permit"
        assert consent["provision"]["action"] == [
            {"text": "receive copies of notices and other communications"}
        ]
        assert consent["policy"] == [{"uri": fhir.DESIGNATION}]
    assert roles == {"Rowan Example": "AGNT", "Lee Example": "GUARD"}
    # Who they are to her has a code for a guardian only, so the other is said in words.
    who_they_are = {r["name"][0]["text"]: r["relationship"][0] for r in named.values()}
    assert who_they_are["Rowan Example"] == {"text": "authorized representative: designation"}
    assert who_they_are["Lee Example"]["coding"][0]["code"] == "GUARD"


@db
def test_relatives_only_from_the_medicaid_application(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    couple = granted(api, worker, db_session, msp.couple())
    who = {ref: uuid.UUID(person) for ref, person in couple.items()}
    people, graph = PersonService(db_session), HouseholdGraph(db_session)
    stranger = msp.file(api, worker, msp.body(people=[msp._person("ann", 1)]))["people"][0]
    outside = uuid.UUID(stranger["person_id"])
    start = date(2026, 11, 1)
    graph.relate(outside, who["ann"], RelationshipType.SIBLING, SAID, start)
    graph.relate(who["bo"], who["ann"], RelationshipType.WARD, SAID, start)
    people.add_name(who["ann"], SAID, start, NameIn("Annie", "Example", name_use=NameUse.PREFERRED))
    db_session.commit()
    run = written(db_session, str(who["ann"]))
    assert run.left_out == {"not_on_the_application": 1, "no_relationship_code": 1}
    [spouse] = of_kind(run.bundle, "RelatedPerson")
    assert spouse["relationship"][0]["coding"][0]["code"] == "SPS"
    assert str(outside) not in json.dumps(run.bundle)
    [patient] = of_kind(run.bundle, "Patient")
    assert [n["use"] for n in patient["name"]] == ["official", "usual"]


@db
def test_a_merged_record_is_the_same_person(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    person = ann(api, worker, db_session)
    other = msp.file(api, worker, msp.body(people=[msp._person("ann", 1)]))["people"][0]
    db_session.rollback()
    survivor = uuid.UUID(other["person_id"])
    PersonService(db_session).merge(uuid.UUID(person), survivor, "the same person")
    db_session.commit()
    # Homeless, with no address to give: nothing is said of where the person lives.
    homeless = {
        "kind": "home",
        "living_arrangement": "homeless",
        "address": None,
        "valid_from": "2026-11-01",
        "source": "self_attested",
    }
    done = api.post(f"/v1/people/{survivor}/residences", json=homeless, headers=worker)
    assert done.status_code == 201, done.text
    by_old = written(db_session, person)
    assert of_kind(by_old.bundle, "Patient")[0]["id"] == str(survivor)
    assert "address" not in of_kind(by_old.bundle, "Patient")[0]
    assert "Medicare Savings Program" in {
        c["type"]["text"] for c in of_kind(by_old.bundle, "Coverage")
    }


@db
def test_a_relative_named_on_both_merged_records_is_one(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    couple = granted(api, worker, db_session, msp.couple())
    ann_id, bo = uuid.UUID(couple["ann"]), uuid.UUID(couple["bo"])
    other = msp.file(api, worker, msp.body(people=[msp._person("ann", 1)]))["people"][0]
    survivor = uuid.UUID(other["person_id"])
    db_session.rollback()
    HouseholdGraph(db_session).relate(
        bo, survivor, RelationshipType.SPOUSE, SAID, date(2026, 11, 1)
    )
    PersonService(db_session).merge(ann_id, survivor, "the same person")
    db_session.commit()
    run = written(db_session, str(survivor))
    [spouse] = of_kind(run.bundle, "RelatedPerson")
    assert spouse["relationship"][0]["coding"][0]["code"] == "SPS"
    assert not run.left_out


@db
def test_coverage_decided_on_tax_information_is_left_out(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    person = uuid.UUID(ann(api, worker, db_session))
    registry = RuleRegistry()

    @declare_rule(
        id="toy.eligibility",
        version=1,
        program=Program.NON_MAGI_MEDICAID,
        citation=Citation(source="Test regulation 2.1", url="https://example.org/reg"),
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"TOY-01": "No income"},
        registry=registry,
    )
    def toy(ctx: RuleContext, a: Applicant) -> Criterion:
        """Has income"""
        income = ctx.input("monthly_income", a.monthly_income is not None, a.income_source)
        return ctx.is_true(income, reason_fail="TOY-01")

    service = DeterminationService(db_session, registry)
    dates = EvaluationDates(benefit_month=date(2026, 11, 1), application_date=date(2026, 11, 5))
    with fti_access():
        row = service.determine(
            registry.select("toy.eligibility", dates.benefit_month),
            Applicant(monthly_income=Decimal(900), income_source=EvidenceSource.FDSH_IRS),
            person_id=person,
            dates=dates,
            evidence_as_of=datetime.now(RHODE_ISLAND),
        )
        service.grant(row, date(2026, 11, 1), eligibility_group="ead")
        db_session.commit()
    db_session.expunge_all()
    run = written(db_session, str(person))
    assert run.left_out == {"federal_tax_information": 1}
    assert "Medicaid" not in {c["type"]["text"] for c in of_kind(run.bundle, "Coverage")}


# -- what is refused -----------------------------------------------------------------------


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
    with pytest.raises(ExchangeRefusedError, match="still to come"):
        written(db_session, person, MADE.date() + timedelta(days=1))
    with monkeypatch.context() as patch:
        patch.setattr(RecordReader, "_segments", lambda *_: [(None, False)])
        nameless = PersonBundle(db_session)
        patch.setattr(nameless.reader.people.names, "as_of", lambda *_, **__: [])
        with pytest.raises(ExchangeRefusedError, match="no legal name"):
            nameless.write(uuid.UUID(person), ON, MADE)
    with monkeypatch.context() as patch:
        patch.setitem(fhir.GENDER, next(iter(fhir.GENDER)), "F")
        patch.setattr(fhir, "GENDER", dict.fromkeys(fhir.GENDER, "F"))
        with pytest.raises(ExchangeRefusedError, match=r"not valid FHIR R4: .*gender") as wrong:
            written(db_session, person)
        assert person not in str(wrong.value)
    settings = get_settings().model_copy(update={"environment": Environment.PRODUCTION})
    monkeypatch.setattr(records, "get_settings", lambda: settings)
    for refused in (
        lambda: written(db_session, person),
        lambda: access_history(db_session, uuid.UUID(person), MADE),
    ):
        with pytest.raises(ExchangeRefusedError, match="never in production"):
            refused()


@db
def test_a_social_security_number_is_checked_and_never_sent(
    api: TestClient,
    worker: dict[str, str],
    reviewed: None,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = ann(api, worker, db_session)
    PersonService(db_session).add_identifier(
        uuid.UUID(person), IdentifierType.SSN, "900-01-0001", SAID, date(2026, 11, 1)
    )
    db_session.commit()
    assert db_session.scalars(
        select(PersonIdentifier).where(PersonIdentifier.person_id == uuid.UUID(person))
    ).all()
    text = json.dumps(written(db_session, person).bundle)
    assert "900010001" not in text and "900-01-0001" not in text and "us-ssn" not in text
    monkeypatch.setattr(records, "is_synthetic_ssn", lambda _: False)
    with pytest.raises(ExchangeRefusedError, match="synthetic"):
        written(db_session, person)


@db
def test_a_relative_with_no_name_is_counted(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    db_session.rollback()
    builder = PersonBundle(db_session)
    real = builder.reader.people.names.as_of
    builder.reader.people.names.as_of = (  # type: ignore[method-assign]
        lambda *a, **k: [] if k.get("person_id") == uuid.UUID(who["mom"]) else real(*a, **k)
    )
    run = builder.write(uuid.UUID(who["dad"]), ON, MADE)
    assert run.left_out == {"no_name": 1}
    assert len(of_kind(run.bundle, "RelatedPerson")) == 2


# -- the access history and the command ----------------------------------------------------


@db
def test_the_access_history_says_who_and_why_and_names_nobody_else(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    who = family(api, worker, db_session)
    dad = uuid.UUID(who["dad"])
    events = default_audit_log().access_history(dad)
    run = access_history(db_session, dad, MADE)
    assert problems(run.bundle) == []
    found = of_kind(run.bundle, "AuditEvent")
    assert [e["id"] for e in found] == [str(e.event_id) for e in events]
    assert {"worker-0001"} <= {e["agent"][0]["who"]["identifier"]["value"] for e in found}
    text = json.dumps(run.bundle)
    assert not any(who[other] in text for other in ("mom", "kid", "teen"))
    # Reading it is in it the next time.
    [latest, *_] = default_audit_log().access_history(dad)
    assert (latest.action, latest.resource_type) == (AuditAction.READ, "audit_event")


def test_an_audit_event_keeps_our_words_where_hl7_has_no_code() -> None:
    row = AuditEvent(
        event_id=uuid.uuid4(),
        occurred_at=MADE,
        actor_id="auditor-0001",
        action=AuditAction.REVEAL,
        purpose=Purpose.PROGRAM_INTEGRITY,
        resource_type="person_identifier",
        resource_ids=[],
        subject_person_ids=[],
        data_classes=["pii"],
        fields=["value"],
        outcome=Outcome.DENIED,
        client_ip="192.0.2.1",
    )
    event = fhir.audit_event(row, uuid.UUID(PERSON))
    assert problems(event) == []
    assert event["purposeOfEvent"] == [{"text": "program integrity"}]
    assert (event["action"], event["outcome"]) == ("R", "4")
    assert event["agent"][0]["network"] == {"address": "192.0.2.1", "type": "2"}
    assert event["entity"][0]["detail"] == [
        {"type": "data class", "valueString": "pii"},
        {"type": "field", "valueString": "value"},
    ]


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
    assert cli.main(["fhir", person, today, str(out)]) == 0
    bundle = json.loads(out.read_text(encoding="utf-8"))
    assert problems(bundle) == []
    said = capsys.readouterr()
    name = of_kind(bundle, "Patient")[0]["name"][0]
    assert "FHIR R4 test bundle: " in said.out and "  Patient: 1" in said.out
    for private in (person, name["family"], name["given"][0]):
        assert private not in said.out + said.err
    access = tmp_path / "access.json"
    assert cli.main(["fhir-access", person, str(access)]) == 0
    assert of_kind(json.loads(access.read_text(encoding="utf-8")), "AuditEvent")
    capsys.readouterr()
    assert (
        api.post(
            f"/v1/people/{person}/representatives", json=reps.snap(), headers=worker
        ).status_code
        == 201
    )
    assert cli.main(["fhir", person, today, str(out)]) == 0
    assert "left out, a representative for SNAP only: 1" in capsys.readouterr().out
    gone = tmp_path / "none.json"
    assert cli.main(["fhir", person, "2020-01-01", str(gone)]) == 1
    assert cli.main(["fhir", str(uuid.uuid4()), today, str(gone)]) == 1
    assert not gone.exists()
    for wrong in ([], ["fhir", "x", today, "f"], ["fhir", person, "soon", "f"], ["fhir-access"]):
        assert cli.main(wrong) == 2
    assert db_session.scalars(select(Application)).all()
