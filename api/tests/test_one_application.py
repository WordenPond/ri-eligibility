"""One application for several programs (#42), through the API as its own role: the household is
recorded once, and each program decides its own application from it.

The policy figures are loaded as if a person had reviewed them, in the test database only.
"""

import json
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.facts import REGISTRY as FACT_TYPES
from app.models.application import Application, ApplicationFiling, ApplicationPerson
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import Expense, Income, ResourceOwnership, ResourceValuation
from app.models.household import MealGroupMember, TaxDependentClaim, TaxFilingIntent
from app.models.person import Person
from app.models.status import ImmigrationStatusFact
from app.rules import Program
from app.services.facts import current_attributes, sync_registry
from app.services.one_application import OneApplicationService
from app.services.parameters import load_parameters
from tests.auth_helpers import bearer
from tests.figures import reviewed_figures

pytestmark = pytest.mark.db

URL = "/v1/applications"
FILED = "2026-11-04"
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Mint = Callable[..., str]
Body = dict[str, Any]
NO_MEDICARE = {"part_a": "none", "part_b": False}
ADDRESS = {"line1": "100 SYNTHETIC ST", "city": "PROVIDENCE", "state": "RI", "zip5": "02903"}


def _person(ref: str, n: int, **answers: Any) -> Body:
    """Someone from the generated synthetic households (python -m app.synthetic)."""
    households = json.loads(FIXTURES.read_text())["households"]
    p = next(h for h in households if h["household_ref"] == "hh002")["people"][n]
    return {
        "ref": ref,
        "given_name": p["given_name"],
        "family_name": p["family_name"],
        "birth_date": p["date_of_birth"],
        "citizenship_status": "us_citizen",
        "disabled": False,
        "applying_for": [],
    } | answers


def household(**changes: Any) -> Body:
    """A couple of 1955, a working parent and a child, who live and eat together: the couple ask
    for EAD and MSP, the others for MAGI Medicaid, and all for SNAP. The parent files."""
    old = {"applying_for": ["ead", "msp"], "birth_date": "1955-02-10"}
    with_medicare = {"medicare": {"part_a": "premium_free", "part_b": True}}
    magi = {"applying_for": ["magi"], "medicare": NO_MEDICARE}
    everyone = ["parent", "child", "gran", "gramps"]
    return {
        "application_date": FILED,
        "applicant": "parent",
        "people": [
            _person("parent", 0, **magi, taxes="single"),
            _person("child", 2, **magi, taxes="not_filing", claimed_by="parent"),
            _person("gran", 1, **old, **with_medicare),
            _person("gramps", 3, **old, **with_medicare),
        ],
        "relationships": [
            {"kind": "parent", "a": "parent", "b": "child"},
            {"kind": "spouse", "a": "gran", "b": "gramps"},
            {"kind": "parent", "a": "gran", "b": "parent"},
        ],
        "living_together": [everyone],
        "income": [
            {"person": "parent", "type": "wages", "amount": "400.00", "frequency": "biweekly"},
            {
                "person": "gran",
                "type": "social_security",
                "amount": "700.00",
                "frequency": "monthly",
            },
        ],
        "resources": [{"owners": ["gran", "gramps"], "type": "checking", "value": "900.01"}],
        "snap": {
            "purchase_and_prepare_together": [everyone],
            "expenses": [
                {"type": "rent", "amount": "1150.00", "frequency": "monthly", "paid_by": "parent"}
            ],
            "household": {
                "home": {"living_arrangement": "private_residence", "address": ADDRESS},
                "heating_or_cooling_billed": True,
            },
        },
    } | changes


def alone(**answers: Any) -> Body:
    """Someone on their own, asking for nothing yet."""
    return household(
        people=[_person("parent", 0, **answers)],
        relationships=[],
        living_together=[],
        income=[],
        resources=[],
        snap=None,
    )


SNAP: Body = {"purchase_and_prepare_together": [], "expenses": []}


@pytest.fixture(autouse=True)
def reviewed(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0042"))


def file(api: TestClient, worker: dict[str, str], body: Body) -> Body:
    response = api.post(URL, json=body, headers=worker)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def refusals(api: TestClient, worker: dict[str, str], body: Body) -> list[tuple[str, list[Any]]]:
    response = api.post(URL, json=body, headers=worker)
    assert response.status_code == 422, response.text
    return [(e["type"], e["loc"][1:]) for e in response.json()["detail"]]


def count(session: Session, model: Any) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def facts(session: Session) -> dict[tuple[str, str], Body]:
    """What was said, by person and kind of fact, without the answers nobody gave."""
    return {
        (str(f.person_id), f.fact_type_code): {
            k: v for k, v in current_attributes(f).items() if v is not None
        }
        for f in session.scalars(select(PersonFact))
    }


def number(created: Body, kind: str) -> str:
    return next(str(a["application_id"]) for a in created["applications"] if a["kind"] == kind)


def test_the_household_is_recorded_once_for_every_program(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    created = file(api, worker, household())
    who = {p["ref"]: p["person_id"] for p in created["people"]}
    everyone = [who[r] for r in ("parent", "child", "gran", "gramps")]
    couple = [who["gran"], who["gramps"]]
    assert [(a["kind"], a["applicant"], a["people"]) for a in created["applications"]] == [
        ("snap", who["parent"], everyone),
        ("magi", who["parent"], everyone),
        ("ead", who["gran"], couple),
        ("msp", who["gran"], couple),
    ]
    assert {
        m.__name__: count(db_session, m)
        for m in (Person, ApplicationFiling, Application, ImmigrationStatusFact, Income, Expense)
    } == {
        **{"Person": 4, "ApplicationFiling": 1, "Application": 4},
        **{"ImmigrationStatusFact": 4, "Income": 2, "Expense": 1},
    }
    assert count(db_session, MealGroupMember) == 4
    assert count(db_session, TaxFilingIntent) == 2
    assert count(db_session, TaxDependentClaim) == 1
    said = facts(db_session)
    assert said[who["gran"], "ead_answers"] == {"applying": True}
    assert said[who["gran"], "magi_answers"]["applying"] is False
    assert said[who["child"], "magi_answers"] == {"applying": True, "without_medicare": True}


def test_each_program_decides_its_application_from_the_same_evidence(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    created = file(api, worker, household())
    who = {p["person_id"]: p["ref"] for p in created["people"]}
    found: dict[str, list[tuple[str, str]]] = {}
    for a in created["applications"]:
        url = f"/v1/{a['kind']}/applications/{a['application_id']}/determine"
        response = api.post(url, headers=worker)
        assert response.status_code == 201, response.text
        rows = db_session.scalars(
            select(Determination).where(Determination.application_id == a["application_id"])
        )
        found[a["kind"]] = sorted((who[str(r.person_id)], r.rule_id) for r in rows)
    assert found == {
        "snap": [("parent", "snap.eligibility")],
        "magi": [("child", "magi.application"), ("parent", "magi.application")],
        "ead": [("gramps", "abd.ead_application"), ("gran", "abd.ead_application")],
        "msp": [("gramps", "msp.application"), ("gran", "msp.application")],
    }


def test_proof_given_for_one_program_counts_for_the_others(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    created = file(api, worker, household())
    gran = next(p["person_id"] for p in created["people"] if p["ref"] == "gran")
    proved = f"/v1/ead/applications/{number(created, 'ead')}/income-proof"
    waiting = f"/v1/msp/applications/{number(created, 'msp')}/income-proof"
    assert api.post(proved, json={"person_id": gran}, headers=worker).status_code == 204
    again = api.post(waiting, json={"person_id": gran}, headers=worker)
    assert again.status_code == 409
    assert "nothing_to_prove" in again.text


def test_the_filing_and_each_application_read_back(api: TestClient, worker: dict[str, str]) -> None:
    created = file(api, worker, household())
    # As the first application, SNAP's, lists them, though others have an order of their own.
    assert [p["ref"] for p in created["people"]] == ["parent", "child", "gran", "gramps"]
    shown = api.get(f"{URL}/{created['filing_id']}", headers=worker)
    assert shown.status_code == 200
    read = shown.json()
    assert read.pop("application_date") == FILED
    assert read.pop("submitted_at")
    assert read.pop("signature") is None  # filed by a worker, not online
    now = [{k: v for k, v in a.items() if k != "waiting"} for a in created["applications"]]
    assert read == created | {"applications": now}
    snap = api.get(f"/v2/snap/applications/{number(created, 'snap')}", headers=worker).json()
    # Owned together: each has half, and the two halves are the whole, rounded to the cent.
    assert [(r["owner"], r["value"]) for r in snap["resources"]] == [
        ("gran", "450.00"),
        ("gramps", "450.00"),
    ]
    assert snap["household"]["heating_or_cooling_billed"] is True
    magi = api.get(f"/v1/magi/applications/{number(created, 'magi')}", headers=worker).json()
    assert {p["ref"]: p["applying"] for p in magi["people"]} == {
        **{"parent": True, "child": True},
        **{"gran": False, "gramps": False},
    }
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=worker).status_code == 404


def test_what_leaves_the_server_is_audited(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    created = file(api, worker, household())
    events = list(
        db_session.scalars(select(AuditEvent).where(AuditEvent.actor_id == "worker-0042"))
    )
    made = [e for e in events if e.action is AuditAction.CREATE]
    read = [e for e in events if e.action is AuditAction.READ]
    assert [str(i) for e in made if e.resource_type == "application_filing" for i in e.resource_ids]
    assert {e.resource_type for e in read} == {
        "application_filing",
        "application",
        "application_person",
    }
    everyone = {p["person_id"] for p in created["people"]}
    told = next(e for e in read if e.resource_type == "application_person")
    assert {str(p) for p in told.subject_person_ids} == everyone


def test_someone_can_file_for_a_child_and_not_for_themselves(
    api: TestClient, worker: dict[str, str]
) -> None:
    body = household(snap=None, resources=None)
    body["people"] = body["people"][:2]
    body["people"][0] |= {"applying_for": [], "citizenship_status": "declined"}
    body["relationships"] = body["relationships"][:1]
    body["living_together"] = [["parent", "child"]]
    body["income"] = body["income"][:1]
    created = file(api, worker, body)
    who = {p["ref"]: p["person_id"] for p in created["people"]}
    (magi,) = created["applications"]
    assert (magi["kind"], magi["applicant"]) == ("magi", who["child"])
    decided = api.post(f"/v1/magi/applications/{magi['application_id']}/determine", headers=worker)
    assert decided.status_code == 201, decided.text
    assert len(decided.json()["determinations"]) == 1


def test_a_status_not_given_is_recorded_as_declined(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    file(api, worker, alone(citizenship_status="declined") | {"snap": SNAP})
    assert count(db_session, ImmigrationStatusFact) == 0
    assert [code for _, code in facts(db_session)] == ["immigration_status_declined"]


def test_every_answer_about_a_person_is_recorded_once(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = alone(
        applying_for=["magi", "ead", "msp"],
        citizenship_status="lawful_permanent_resident",
        status_since="2015-03-01",
        prior_status="refugee",
        disabled=True,
        findings=[{"type": "disabled", "found_by": "ssa"}],
        pregnancy={"due_date": "2027-02-01", "expected": 2},
        school={"enrollment": "half_time", "level": "post_secondary", "work_study": True},
        medicare={"part_a": "none", "part_b": True, "may_buy_part_a_after_work": True},
        taxes="single",
        required_to_file=True,
        extra_help_filed_on="2026-10-01",
        objected_to_msp_application=False,
        receives_ri_works=False,
        ssn="900-01-0001",
    )
    body["living_together"] = [["parent"]]
    body["snap"] = SNAP
    created = file(api, worker, body)
    assert [a["kind"] for a in created["applications"]] == ["snap", "magi", "ead", "msp"]
    assert {code: said for (_, code), said in facts(db_session).items()} == {
        "pregnancy": {"expected_due_date": "2027-02-01", "number_expected": 2},
        "student_status": body["people"][0]["school"],
        "ri_works_coverage": {"covered": False},
        "magi_answers": {"applying": True, "required_to_file": True},
        "ead_answers": {"applying": True},
        "msp_answers": {
            **{"applying": True, "without_part_a": True, "may_buy_part_a_after_work": True},
            **{"extra_help_filed_on": "2026-10-01", "objected_to_msp_application": False},
        },
    }
    status = db_session.scalars(select(ImmigrationStatusFact)).one()
    assert status.prior_status == "refugee"


def test_who_asked_about_race_is_recorded_for_each_person(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """Medicaid only of who is on one of its applications: SNAP's answers may go to few others
    (7 CFR 272.1(c)(1)). The household said none of it, so nobody is shown it as theirs."""

    def asked(body: Body) -> dict[str, list[str]]:
        for person in body["people"]:
            person["race_ethnicity"] = {"race": ["white"]}
        filed = file(api, worker, body)
        db_session.rollback()
        said = facts(db_session)
        return {
            p["ref"]: said[p["person_id"], "race_ethnicity"]["asked_by"] for p in filed["people"]
        }

    couple = ("gran", "gramps")
    both = household()
    assert set(map(tuple, asked(both).values())) == {("medicaid", "snap")}
    for_the_couple = household()
    for person in for_the_couple["people"]:
        if person["ref"] not in couple:
            kept = (
                "ref",
                "given_name",
                "family_name",
                "birth_date",
                "citizenship_status",
                "disabled",
            )
            answers = {k: v for k, v in person.items() if k in kept}
            person.clear()
            person.update(answers, applying_for=[])
    assert asked(for_the_couple) == {
        ref: ["medicaid", "snap"] if ref in couple else ["snap"]
        for ref in ("parent", "child", *couple)
    }
    no_snap = alone(applying_for=["magi"], medicare=NO_MEDICARE, taxes="not_filing")
    assert asked(no_snap) == {"parent": ["medicaid"]}


def test_school_is_recorded_without_snap_too(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    school = {"enrollment": "full_time", "level": "secondary"}
    created = file(api, worker, alone(applying_for=["magi"], school=school))
    assert facts(db_session)[created["people"][0]["person_id"], "student_status"] == school


def test_two_who_apply_apart_have_an_application_each(
    api: TestClient, worker: dict[str, str]
) -> None:
    """Gran and the parent aren't a couple; a spouse who lives elsewhere isn't on either."""
    body = household(living_together=[["parent", "child", "gran"]], resources=[])
    body["people"][0]["applying_for"] = ["magi", "msp"]
    body["people"][3]["applying_for"] = []
    created = file(api, worker, body)
    who = {p["person_id"]: p["ref"] for p in created["people"]}
    msp = [a for a in created["applications"] if a["kind"] == "msp"]
    assert sorted([who[p] for p in a["people"]] for a in msp) == [["gran"], ["parent"]]


def test_a_retry_returns_the_same_filing(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = household(submission_key=str(uuid.uuid4()))
    body["people"][0]["ssn"] = "900-01-0001"
    created = file(api, worker, body)
    again = api.post(URL, json=body, headers=worker)
    assert (again.status_code, again.json()) == (200, created)
    # Another number is another answer, though the number is hidden in what is compared.
    body["people"][0]["ssn"] = "900-01-0002"
    changed = api.post(URL, json=body, headers=worker)
    assert changed.status_code == 409
    assert changed.json()["detail"][0]["type"] == "submission_changed"
    assert count(db_session, ApplicationFiling) == 1
    assert count(db_session, Person) == 4


def test_two_attempts_at_once_record_one_filing(
    api: TestClient, worker: dict[str, str], db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second attempt's first look misses, as in a true race: the unique index stops it."""
    body = household(submission_key=str(uuid.uuid4()))
    created = file(api, worker, body)
    real, calls = OneApplicationService._by_key, []

    def blind_once(self: OneApplicationService, key: uuid.UUID) -> Any:
        calls.append(key)
        return None if len(calls) == 1 else real(self, key)

    monkeypatch.setattr(OneApplicationService, "_by_key", blind_once)
    again = api.post(URL, json=body, headers=worker)
    assert (again.status_code, again.json()) == (200, created)
    assert len(calls) == 2
    assert (count(db_session, Person), count(db_session, Application)) == (4, 4)


def test_nothing_is_kept_when_part_of_it_cannot_be_recorded(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = household()
    body["snap"]["household"]["home"]["address"] = ADDRESS | {"line1": "---"}
    where = ["snap", "household", "home", "address"]
    assert refusals(api, worker, body) == [("address_not_usable", where)]
    body = household()
    body["resources"][0]["licensed"] = True
    assert refusals(api, worker, body) == [("answers_conflict", ["resources", 0, "licensed"])]
    assert (count(db_session, Person), count(db_session, ApplicationPerson)) == (0, 0)


@pytest.mark.parametrize(
    ("answers", "problem"),
    [
        ({"citizenship_status": "declined"}, ("answer_needed", ["citizenship_status"])),
        ({"status_since": "2020-01-01"}, ("answers_conflict", ["citizenship_status"])),
        (
            {"citizenship_status": "asylee", "prior_status": "refugee"},
            ("answers_conflict", ["prior_status"]),
        ),
        (
            {"citizenship_status": "lawful_permanent_resident", "prior_status": "us_citizen"},
            ("answers_conflict", ["prior_status"]),
        ),
        (
            {"citizenship_status": "asylee", "status_since": "2026-11-05"},
            ("date_after_application", ["status_since"]),
        ),
        (
            {"pregnancy": {"due_date": "2026-11-03"}},
            ("date_before_application", ["pregnancy", "due_date"]),
        ),
        (
            {"pregnancy": {"due_date": "2027-01-03"}, "work": {"pregnant": False}},
            ("answers_conflict", ["work", "pregnant"]),
        ),
        ({"ssn": "900-01-0001", "ssn_status": "applied"}, ("answers_conflict", ["ssn_status"])),
        ({"ssn": "123"}, ("ssn_invalid", ["ssn"])),
        ({"applying_for": ["magi", "magi"]}, ("duplicate_kind", ["applying_for"])),
        (
            {"findings": [{"type": "blind", "found_by": "ssa"}] * 2},
            ("duplicate_finding", ["findings", 1, "type"]),
        ),
        (
            {"findings": [{"type": "blind", "found_by": "self_reported"}]},
            ("answers_conflict", ["findings", 0, "found_by"]),
        ),
        (
            {"extra_help_filed_on": "2026-11-05"},
            ("date_after_application", ["extra_help_filed_on"]),
        ),
        (
            {"objected_to_msp_application": True},
            ("answers_conflict", ["objected_to_msp_application"]),
        ),
        (
            {"medicare": {"part_a": "bought", "may_buy_part_a_after_work": True}},
            ("answers_conflict", ["medicare", "may_buy_part_a_after_work"]),
        ),
        ({"birth_date": "2026-11-05"}, ("birth_after_application", ["birth_date"])),
        ({"taxes": "married_filing_jointly"}, ("answers_conflict", ["files_jointly_with"])),
        ({"claimed_by": "nobody"}, ("unknown_ref", ["claimed_by"])),
    ],
)
def test_answers_about_a_person_that_cannot_be_true(
    api: TestClient, worker: dict[str, str], answers: Body, problem: tuple[str, list[Any]]
) -> None:
    body = alone(**{"applying_for": ["magi", "ead", "msp"]} | answers) | {"snap": SNAP}
    code, where = problem
    assert refusals(api, worker, body) == [(code, ["people", 0, *where])]


@pytest.mark.parametrize(
    ("answers", "where"),
    [
        ({"taxes": "single"}, ["taxes"]),
        ({"ssn_status": "applied"}, ["ssn_status"]),
        ({"extra_help_filed_on": "2026-10-01"}, ["extra_help_filed_on"]),
        ({"medicare": {"part_b": True}}, ["medicare", "part_b"]),
    ],
)
def test_an_answer_no_program_asks_for_is_refused(
    api: TestClient, worker: dict[str, str], answers: Body, where: list[Any]
) -> None:
    """It is never quietly dropped. Here only EAD is asked for."""
    body = alone(applying_for=["ead"], **answers)
    assert refusals(api, worker, body) == [("not_asked", ["people", 0, *where])]


def test_the_household_has_to_hold_together(api: TestClient, worker: dict[str, str]) -> None:
    body = household(applicant="nobody", living_together=[["parent", "child"], ["child"], []])
    body["people"][3]["ref"] = "gran"
    body["people"][2]["ssn"] = body["people"][0]["ssn"] = "900-01-0001"
    body["relationships"] += [
        {"kind": "spouse", "a": "gran", "b": "parent"},
        {"kind": "sibling", "a": "child", "b": "child"},
    ]
    body["income"][1]["person"] = "gramps"
    body["resources"][0]["owners"] = ["gran", "gran"]
    assert sorted(refusals(api, worker, body), key=str) == sorted(
        [
            ("duplicate_ref", ["people", 3, "ref"]),
            ("unknown_ref", ["applicant"]),
            ("unknown_ref", ["relationships", 1, "b"]),
            ("duplicate_relationship", ["relationships", 3]),
            ("same_person", ["relationships", 4, "b"]),
            ("already_in_group", ["living_together", 1, 0]),
            ("empty_group", ["living_together", 2]),
            ("unknown_ref", ["income", 1, "person"]),
            ("same_person", ["resources", 0, "owners"]),
            ("duplicate_ssn", ["people", 2, "ssn"]),
        ],
        key=str,
    )


def test_something_has_to_be_applied_for_and_everyone_listed_for_a_reason(
    api: TestClient, worker: dict[str, str]
) -> None:
    assert refusals(api, worker, alone()) == [("nothing_applied_for", ["people"])]
    body = household(snap=None)
    for person in body["people"][:2]:
        person |= {"applying_for": [], "taxes": None, "claimed_by": None, "medicare": {}}
    body["applicant"], body["income"] = "gran", body["income"][1:]
    assert refusals(api, worker, body) == [
        ("not_asked", ["people", 0]),
        ("not_asked", ["people", 1]),
    ]


def test_what_they_own_is_asked_except_for_magi_alone(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    for program in (alone(applying_for=["ead"]), alone() | {"snap": SNAP}):
        assert refusals(api, worker, program | {"resources": None}) == [
            ("answer_needed", ["resources"])
        ]
    file(api, worker, alone(applying_for=["magi"]) | {"resources": None})
    assert count(db_session, ResourceOwnership) == 0


def test_business_expenses_count_for_every_program(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = household()
    body["income"][0] |= {"type": "self_employment", "business_expenses": "150.00"}
    file(api, worker, body)
    earned = select(Income).where(Income.business_expenses.is_not(None))
    assert db_session.scalars(earned).one().business_expenses == Decimal("150.00")


def test_only_those_who_record_applications_may_file(api: TestClient, mint: Mint) -> None:
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    assert api.post(URL, json=household(), headers=auditor).status_code == 403
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=auditor).status_code == 403
    assert api.post(URL, json=household()).status_code == 401


def test_applications_filed_alone_have_no_filing(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    file(api, worker, household())
    linked = set(db_session.scalars(select(Application.filing_id)))
    assert linked == {db_session.scalars(select(ApplicationFiling.id)).one()}
    assert {a.program for a in db_session.scalars(select(Application))} == {
        *(Program.SNAP, Program.MAGI_MEDICAID, Program.NON_MAGI_MEDICAID, Program.MSP)
    }


def waiting(created: Body) -> dict[str, list[list[Any]]]:
    """What each application waits on, by kind: where it was said."""
    found: dict[str, list[list[Any]]] = {}
    for a in created["applications"]:
        assert {w["type"] for w in a["waiting"]} <= {"not_taken_yet"}
        found.setdefault(a["kind"], []).extend(w["loc"][1:] for w in a["waiting"])
    return found


def decide(api: TestClient, worker: dict[str, str], created: Body, kind: str) -> Any:
    return api.post(f"/v1/{kind}/applications/{number(created, kind)}/determine", headers=worker)


def test_a_program_refuses_at_the_place_it_was_said(
    api: TestClient, worker: dict[str, str]
) -> None:
    """What each program's own contract refuses, with this contract's names and places, also
    when something else on the list is only set aside."""
    body = household()
    body["relationships"].insert(0, {"kind": "parental_control", "a": "gran", "b": "child"})
    body["people"][0] |= {"taxes": "married_filing_jointly", "files_jointly_with": "gran"}
    body["income"].insert(0, body["income"][0] | {"type": "pension"})
    body["snap"]["expenses"][0]["frequency"] = "hourly"
    assert refusals(api, worker, body) == [
        ("hourly_not_supported", ["snap", "expenses", 0, "frequency"]),
        ("not_spouses", ["people", 0, "files_jointly_with"]),
    ]


def test_income_a_program_cannot_count_yet_does_not_hold_up_anyone(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """Every application is filed and keeps its date; only the program concerned waits."""
    body = household(submission_key=str(uuid.uuid4()))
    pay = {"amount": "90.00", "frequency": "monthly"}
    body["income"] += [
        {"person": "parent", "type": "pension", **pay},
        {"person": "gramps", "type": "rental", **pay},
        {"person": "parent", "type": "wages", "amount": "90.00", "frequency": "quarterly"},
        {"person": "gran", "type": "foster_care", "for_person": "child", **pay},
        {"person": "parent", "type": "self_employment", "business_expenses": "95.00", **pay},
    ]
    created = file(api, worker, body)
    for_magi = [["income", 4, "frequency"], ["income", 2, "type"], ["income", 3, "type"]]
    for_magi += [["income", 5, "type"], ["income", 6, "business_expenses"]]
    for_couple = [["income", 3, "type"], ["income", 5, "type"]]
    assert waiting(created) == {
        **{"snap": [], "magi": for_magi},
        **{"ead": for_couple, "msp": for_couple},
    }
    again = api.post(URL, json=body, headers=worker)
    assert (again.status_code, again.json()) == (200, created)
    assert count(db_session, Income) == 7
    filed = set(db_session.scalars(select(Application.application_date)))
    assert {d.isoformat() for d in filed} == {FILED}
    assert decide(api, worker, created, "snap").status_code == 201
    for kind in ("magi", "ead", "msp"):
        refused = decide(api, worker, created, kind)
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"][0]["type"] == "income_not_taken"


def test_something_owned_with_someone_else_waits_for_the_couple_only(
    api: TestClient, worker: dict[str, str]
) -> None:
    body = household()
    body["resources"].append({"owners": ["gran", "parent"], "type": "savings", "value": "50.00"})
    created = file(api, worker, body)
    both = [["resources", 1, "owners"]]
    assert waiting(created) == {"snap": [], "magi": [], "ead": both, "msp": both}
    assert decide(api, worker, created, "snap").status_code == 201
    refused = decide(api, worker, created, "ead")
    assert (refused.status_code, refused.json()["detail"][0]["type"]) == (409, "resource_not_taken")


def test_several_spouses_at_home_are_refused(api: TestClient, worker: dict[str, str]) -> None:
    body = household()
    body["relationships"][2] = {"kind": "spouse", "a": "gran", "b": "parent"}
    assert ("several_spouses", ["people", 2, "applying_for"]) in refusals(api, worker, body)


def test_more_people_than_the_magi_form_takes(api: TestClient, worker: dict[str, str]) -> None:
    body = alone(applying_for=["magi"], medicare=NO_MEDICARE)
    body["people"] += [_person(f"p{n}", 2) for n in range(13)]
    created = file(api, worker, body)
    assert len(created["applications"][0]["people"]) == 14
    decided = decide(api, worker, created, "magi")
    assert decided.status_code == 201, decided.text


def test_what_is_owed_on_something_is_recorded_with_it(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    """More may be owed than it is worth: that is no mistake."""
    body = household()
    body["resources"][0] |= {"owed": "1000.00"}
    file(api, worker, body)
    worth = db_session.scalars(select(ResourceValuation)).one()
    assert (worth.fair_market_value, worth.encumbrance) == (Decimal("900.01"), Decimal("1000.00"))


@pytest.mark.parametrize(
    ("change", "code", "name"),
    [
        ({"frequency": "hourly"}, "hours_required", "hours_per_week"),
        ({"hours_per_week": "20"}, "hours_not_hourly", "hours_per_week"),
        ({"business_expenses": "5.00"}, "answers_conflict", "business_expenses"),
        (
            {"type": "self_employment", "business_expenses": "5.00"}
            | {"frequency": "hourly", "hours_per_week": "20"},
            "answers_conflict",
            "business_expenses",
        ),
        ({"type": "foster_care"}, "for_person_required", "for_person"),
        ({"for_person": "child"}, "for_person_not_foster_care", "for_person"),
        ({"type": "foster_care", "for_person": "parent"}, "same_person", "for_person"),
        ({"type": "foster_care", "for_person": "nobody"}, "unknown_ref", "for_person"),
    ],
)
def test_an_income_that_contradicts_itself_is_refused(
    api: TestClient, worker: dict[str, str], change: Body, code: str, name: str
) -> None:
    body = household()
    body["income"][0] |= change
    assert refusals(api, worker, body) == [(code, ["income", 0, name])]


def test_whom_a_foster_payment_is_for_is_recorded(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    body = household()
    body["income"] = [
        {"person": "parent", "type": "foster_care", "amount": "90.00", "frequency": "monthly"}
        | {"for_person": "child"}
    ]
    created = file(api, worker, body)
    child = next(p["person_id"] for p in created["people"] if p["ref"] == "child")
    assert str(db_session.scalars(select(Income)).one().for_person_id) == child


# -- authorized representatives (#42) -------------------------------------------------------

REPRESENTATIVE: Body = {
    "program": "medicaid",
    "person": "gran",
    "name": "Rowan Example",
    "basis": "power_of_attorney",
    "signed_on": "2026-10-01",
    "all_matters": True,
}


def test_representatives_said_on_the_application_are_recorded(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    household_rep = {
        "program": "snap",
        "person": "parent",
        "name": "Sky Example",
        "basis": "designation",
        "signed_on": FILED,
        "for_benefits": True,
    }
    created = file(api, worker, household(representatives=[REPRESENTATIVE, household_rep]))
    filing = db_session.get(ApplicationFiling, uuid.UUID(created["filing_id"]))
    assert filing is not None
    designations = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "authorized_representative")
    ).all()
    found = {current_attributes(f)["program"]: f for f in designations}
    assert found["snap"].person_id == filing.applicant_person_id
    assert current_attributes(found["medicaid"])["all_matters"] is True
    assert str(found["medicaid"].valid_period.lower) == "2026-10-01"
    assert {f.source.value for f in designations} == {"self_attested"}
    listed = api.get(
        f"/v1/people/{found['medicaid'].person_id}/representatives", headers=worker
    ).json()["representatives"]
    assert [r["name"] for r in listed] == ["Rowan Example"]


@pytest.mark.parametrize(
    ("change", "code", "where"),
    [
        ({"person": "nobody"}, "unknown_ref", ["representatives", 0, "person"]),
        (
            {"person": "gramps", "program": "snap", "all_matters": False, "for_application": True},
            "not_applying",
            ["representatives", 0, "person"],
        ),
        ({"signed_on": "2099-01-01"}, "after_application", ["representatives", 0, "signed_on"]),
        (
            {"provider_or_staff": True},
            "confidentiality_not_affirmed",
            ["representatives", 0, "confidentiality_affirmed"],
        ),
    ],
)
def test_a_representative_the_law_does_not_allow_is_refused(
    api: TestClient, worker: dict[str, str], change: Body, code: str, where: list[Any]
) -> None:
    said = household(representatives=[REPRESENTATIVE | change])
    assert (code, where) in refusals(api, worker, said)


def test_a_medicaid_representative_for_someone_not_applying(
    api: TestClient, worker: dict[str, str]
) -> None:
    said = alone(applying_for=[]) | {"snap": SNAP}
    said["representatives"] = [REPRESENTATIVE | {"person": "parent"}]
    assert ("not_applying", ["representatives", 0, "person"]) in refusals(api, worker, said)
