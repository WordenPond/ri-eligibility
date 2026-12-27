"""Version 2 of the SNAP application contract (#125), through the API as the API's own role."""

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY as FACT_TYPES
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import Income
from app.models.household import Residence
from app.schemas.snap_application import SnapApplicationIn
from app.schemas.snap_application_v2 import SnapApplicationV2In
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from app.services.snap_applications import _content_hash
from tests.auth_helpers import bearer
from tests.db_helpers import DemoMode
from tests.figures import draft_figures

pytestmark = pytest.mark.db

V1, V2 = "/v1/snap/applications", "/v2/snap/applications"
FILED = "2026-11-04"
FIXTURES = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"
Body = dict[str, Any]

ADDRESS = {"line1": "100 SYNTHETIC ST", "city": "PROVIDENCE", "state": "RI", "zip5": "02903"}
STUDENT = {"enrollment": "half_time", "level": "post_secondary", "work_study": True}
WORK = {"weekly_hours": "22.5", "unfit": False, "pregnant": False, "indian": False}
HOUSEHOLD = {
    "ethnicity": "not_hispanic_or_latino",
    "race": ["asian", "white"],
    "home": {"living_arrangement": "private_residence", "address": ADDRESS},
    "heating_or_cooling_billed": True,
    "energy_assistance_received": False,
    "tanf_funded_service": False,
    "farmworker": False,
}


@pytest.fixture(autouse=True)
def registered(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    owner_session.commit()


@pytest.fixture
def drafts(owner_session: Session) -> None:
    load_parameters(owner_session, draft_figures())
    owner_session.commit()


@pytest.fixture
def body() -> Body:
    """As version 1 takes it: a mother (p1) and her child (p2), generated and synthetic."""
    households = json.loads(FIXTURES.read_text())["households"]
    people = next(h for h in households if h["household_ref"] == "hh003")["people"][1:3]
    refs = [f"p{n}" for n in range(1, len(people) + 1)]
    return {
        "application_date": FILED,
        "applicant": "p1",
        "people": [
            {
                "ref": ref,
                "given_name": p["given_name"],
                "family_name": p["family_name"],
                "birth_date": p["date_of_birth"],
                "citizenship_status": "us_citizen",
                "disabled": False,
            }
            for ref, p in zip(refs, people, strict=True)
        ],
        "relationships": [{"kind": "parent", "a": "p1", "b": "p2"}],
        "living_together": [refs],
        "purchase_and_prepare_together": [refs],
        "income": [],
        "expenses": [],
        "resources": [],
    }


@pytest.fixture
def answered(body: Body) -> Body:
    first, second = body["people"]
    first |= {"ssn_status": "applied", "receives_ri_works": True, "student": STUDENT, "work": WORK}
    second |= {"receives_ri_works": False}
    return body | {"household": HOUSEHOLD}


@pytest.fixture
def worker(mint: Callable[..., str]) -> dict[str, str]:
    return bearer(mint(sub="worker-0125"))


def _file(api: TestClient, body: Body, worker: dict[str, str], url: str = V2) -> str:
    response = api.post(url, json=body, headers=worker)
    assert response.status_code == 201, response.text
    return str(response.json()["application_id"])


def _reported(shown: Body) -> Body:
    """What was read back, without what the server added."""
    out = {k: v for k, v in shown.items() if k not in {"application_id", "status", "submitted_at"}}
    out["people"] = [{k: v for k, v in p.items() if k != "person_id"} for p in out["people"]]
    return out


def test_every_new_answer_reads_back_as_given(
    api: TestClient, answered: Body, worker: dict[str, str]
) -> None:
    number = _file(api, answered, worker)
    shown = api.get(f"{V2}/{number}", headers=worker)
    assert shown.status_code == 200
    assert _reported(shown.json()) == answered


def test_the_answers_are_self_attested_evidence_of_the_day_of_application(
    api: TestClient, answered: Body, worker: dict[str, str], db_session: Session
) -> None:
    _file(api, answered, worker)
    facts = list(db_session.scalars(select(PersonFact)))
    home = db_session.scalars(select(Residence)).one()
    assert sorted(f.fact_type_code for f in facts) == sorted(
        [
            "ssn_status",
            "ri_works_coverage",
            "ri_works_coverage",
            "student_status",
            "snap_work_status",
            "snap_household",
            "heating_or_cooling",
            "energy_assistance",
            "race_ethnicity",
        ]
    )
    for row in [*facts, home]:
        assert row.source is EvidenceSource.SELF_ATTESTED
        own = isinstance(row, PersonFact) and row.fact_type_code == "race_ethnicity"
        waits = VerificationStatus.NOT_REQUIRED if own else VerificationStatus.UNVERIFIED
        assert row.verification_status is waits
        assert row.valid_period.lower.isoformat() == FILED
    assert len({row.recorded_period.lower for row in [*facts, home]}) == 1


def test_what_nobody_answered_is_not_recorded_and_not_a_no(
    api: TestClient, body: Body, worker: dict[str, str], db_session: Session
) -> None:
    body["people"][0] |= {"ssn_status": None, "receives_ri_works": None, "work": {"unfit": None}}
    number = _file(api, body | {"household": {"farmworker": None}}, worker)
    assert db_session.scalars(select(PersonFact)).all() == []
    assert db_session.scalars(select(Residence)).all() == []
    assert "household" not in api.get(f"{V2}/{number}", headers=worker).json()


def test_the_decision_asks_for_what_stayed_open_and_not_for_what_was_answered(
    api: TestClient,
    body: Body,
    mint: Callable[..., str],
    drafts: None,
    demo_mode: DemoMode,
) -> None:
    worker = bearer(mint(sub="worker-0125", roles=["eligibility_worker"]))
    body |= {"people": body["people"][:1], "relationships": []}
    body |= {"living_together": [["p1"]], "purchase_and_prepare_together": [["p1"]]}

    def needed(more: Body, about: Body) -> set[str]:
        sent = body | more | {"people": [body["people"][0] | about]}
        decided = api.post(
            f"{V2}/{_file(api, sent, worker)}/determine".replace("/v2", "/v1"), headers=worker
        )
        assert decided.status_code == 201, decided.text
        return {f["fact"] for f in decided.json()["facts_needed"]}

    nothing = needed({}, {})
    student = {"enrollment": "not_enrolled"}
    said = needed({"household": HOUSEHOLD}, {"ssn_status": "applied", "student": student})
    settled = {"ssn", "enrolled_half_time", "living_arrangement"}
    assert settled <= nothing, nothing
    assert "tanf_funded_service" not in said
    assert not (settled - {"ssn"}) & said, said  # that they applied still has to be verified


@pytest.mark.parametrize(
    ("where", "value", "code", "loc"),
    [
        (("people", 0, "student"), {"enrollment": "full_time"}, "answer_needed", ["level"]),
        (
            ("people", 0, "student"),
            {"enrollment": "not_enrolled", "level": "secondary"},
            "answers_conflict",
            ["level"],
        ),
        (("people", 0, "work"), {"weekly_hours": "169"}, "too_many_hours", ["weekly_hours"]),
        (("people", 0, "work"), {"unfit": "no"}, "bool_type", ["unfit"]),
        (("people", 0, "work"), {"countable_months": []}, "extra_forbidden", ["countable_months"]),
        (("people", 0, "ssn_status"), "provided", "literal_error", []),
        (("household",), {"race": ["white", "declined"]}, "answers_conflict", ["race"]),
        (("household",), {"race": ["asian", "asian"]}, "answers_conflict", ["race"]),
        (("household",), {"race": []}, "too_short", ["race"]),
        (("household",), {"race": ["other"]}, "literal_error", ["race", 0]),
        (("household",), {"ethnicity": "asian"}, "literal_error", ["ethnicity"]),
        (
            ("household",),
            {"home": {"living_arrangement": "private_residence"}},
            "answer_needed",
            ["home", "address"],
        ),
        (
            ("household",),
            {"home": {"living_arrangement": "homeless", "address": ADDRESS}},
            "answers_conflict",
            ["home", "address"],
        ),
        (
            ("household",),
            {
                "home": {
                    "living_arrangement": "private_residence",
                    "address": ADDRESS | {"line1": "--"},
                }
            },
            "address_not_usable",
            ["home", "address"],
        ),
    ],
)
def test_an_answer_that_cannot_be_recorded_names_its_field_and_saves_nothing(
    api: TestClient,
    body: Body,
    worker: dict[str, str],
    db_session: Session,
    where: tuple[str | int, ...],
    value: Any,
    code: str,
    loc: list[str],
) -> None:
    place: Any = body
    for step in where[:-1]:
        place = place[step]
    place[where[-1]] = value
    response = api.post(V2, json=body, headers=worker)
    assert response.status_code == 422
    (problem,) = response.json()["detail"]
    assert (problem["type"], problem["loc"]) == (code, ["body", *where, *loc])
    assert set(problem) == {"type", "loc", "msg"}
    assert db_session.scalar(text("SELECT count(*) FROM application")) == 0


def test_race_and_ethnicity_are_the_applicants_own_and_open_until_someone_says(
    api: TestClient, body: Body, worker: dict[str, str], db_session: Session
) -> None:
    """7 CFR 272.6(g). FNS-101 counts whoever applies, so nobody else is said to have answered.
    Choosing not to say is kept apart from never having been asked."""

    def recorded(household: Body | None) -> list[Body]:
        number = _file(api, body | ({"household": household} if household else {}), worker)
        shown = api.get(f"{V2}/{number}", headers=worker).json()
        assert shown.get("household") == household
        ids = [uuid.UUID(p["person_id"]) for p in shown["people"]]
        rows = db_session.scalars(
            select(PersonFact).where(
                PersonFact.person_id.in_(ids), PersonFact.fact_type_code == "race_ethnicity"
            )
        ).all()
        assert all(r.person_id == ids[0] for r in rows)
        assert all(r.verification_status is VerificationStatus.NOT_REQUIRED for r in rows)
        return [{k: v for k, v in r.attributes.items() if v is not None} for r in rows]

    assert recorded(None) == []
    several = {"ethnicity": "hispanic_or_latino", "race": ["asian", "white"]}
    assert recorded(several) == [several]
    declined = {"ethnicity": "declined", "race": ["declined"]}
    assert recorded(declined) == [declined]
    assert recorded({"race": ["white"]}) == [{"race": ["white"]}]


def test_race_and_ethnicity_change_no_decision_and_are_in_none(
    api: TestClient,
    body: Body,
    mint: Callable[..., str],
    drafts: None,
    demo_mode: DemoMode,
    db_session: Session,
) -> None:
    """The form tells the applicant so (7 CFR 272.6(g))."""
    worker = bearer(mint(sub="worker-0125", roles=["eligibility_worker"]))

    def decided(more: Body) -> Body:
        number = _file(api, body | {"household": HOUSEHOLD | more}, worker)
        response = api.post(f"{V1}/{number}/determine", headers=worker)
        assert response.status_code == 201, response.text
        row = db_session.get_one(Determination, uuid.UUID(response.json()["determination_id"]))
        kept = json.dumps([row.public_input, row.public_trace], default=str)
        for word in ("race", "ethnicity", "asian", "hispanic_or_latino"):
            assert f'"{word}"' not in kept
        found: Body = response.json()
        return {
            "outcome": found["outcome"],
            "needed": sorted(f["fact"] for f in found["facts_needed"]),
        }

    said = {"ethnicity": "hispanic_or_latino", "race": ["asian"]}
    assert decided(said) == decided({"ethnicity": None, "race": None})


def test_version_1_still_refuses_and_hides_the_new_answers(
    api: TestClient, body: Body, answered: Body, worker: dict[str, str]
) -> None:
    refused = api.post(V1, json=answered, headers=worker)
    assert refused.status_code == 422
    assert {p["type"] for p in refused.json()["detail"]} == {"extra_forbidden"}
    number = _file(api, answered, worker)
    shown = api.get(f"{V1}/{number}", headers=worker).json()
    assert "household" not in shown
    assert not {"ssn_status", "student", "work", "receives_ri_works"} & set(shown["people"][0])


def test_each_version_reads_what_the_other_filed(
    api: TestClient, body: Body, worker: dict[str, str]
) -> None:
    assert _reported(api.get(f"{V2}/{_file(api, body, worker, V1)}", headers=worker).json()) == body


def test_a_retry_is_the_same_application_and_a_changed_answer_is_not(
    api: TestClient, answered: Body, worker: dict[str, str]
) -> None:
    answered["submission_key"] = str(uuid.uuid4())
    number = _file(api, answered, worker)
    again = api.post(V2, json=answered, headers=worker)
    assert (again.status_code, again.json()["application_id"]) == (200, number)
    answered["household"] = HOUSEHOLD | {"farmworker": True}
    assert api.post(V2, json=answered, headers=worker).status_code == 409


def test_without_new_answers_both_versions_count_as_the_same_content(body: Body) -> None:
    one, two = SnapApplicationIn.model_validate(body), SnapApplicationV2In.model_validate(body)
    assert _content_hash(one) == _content_hash(two)


def test_reading_is_audited_without_any_answer(
    api: TestClient, answered: Body, worker: dict[str, str], db_session: Session
) -> None:
    number = _file(api, answered, worker)
    api.get(f"{V2}/{number}", headers=worker)
    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.actor_id == "worker-0125", AuditEvent.action == AuditAction.READ
        )
    ).all()
    assert {"person_fact", "residence", "address"} <= {e.resource_type for e in events}
    kept = " ".join(str(vars(e)) for e in events)
    assert "SYNTHETIC ST" not in kept and "post_secondary" not in kept


def test_an_unknown_application_is_not_found(api: TestClient, worker: dict[str, str]) -> None:
    assert api.get(f"{V2}/{uuid.uuid4()}", headers=worker).status_code == 404


def test_the_ages_come_from_the_figures_in_force(
    api: TestClient,
    worker: dict[str, str],
    drafts: None,
    demo_mode: DemoMode,
) -> None:
    ages = api.get("/v2/snap/intake-ages", params={"on": FILED}, headers=worker).json()["ages"]
    assert ages == {
        "student": {"start": 18, "under": 50},
        "time_limit": {"start": 18, "under": 65},
        "no_time_limit_with_child_under": 14,
        "child_care": {"start": 6, "under": 12},
        "student_earnings_under": 18,
        "elderly_from": 60,
    }
    early = api.get("/v2/snap/intake-ages", params={"on": "2001-01-01"}, headers=worker)
    assert early.json() == {"ages": None}


def test_figures_that_nobody_has_reviewed_narrow_nothing_down(
    api: TestClient,
    worker: dict[str, str],
    drafts: None,
    demo_mode: DemoMode,
) -> None:
    demo_mode(False)
    shown = api.get("/v2/snap/intake-ages", params={"on": FILED}, headers=worker)
    assert shown.json() == {"ages": None}


def test_other_roles_are_refused(api: TestClient, mint: Callable[..., str], body: Body) -> None:
    applicant = bearer(mint(sub="applicant-0125", roles=["applicant"]))
    assert api.post(V2, json=body, headers=applicant).status_code == 403
    assert api.get(f"{V2}/{uuid.uuid4()}", headers=applicant).status_code == 403
    ages = api.get("/v2/snap/intake-ages", params={"on": FILED}, headers=applicant)
    assert ages.status_code == 403


# -- a status the household chose not to give (#126) ----------------------------------------------


def test_a_household_may_choose_not_to_give_a_status_which_is_never_recorded_as_one(
    api: TestClient, body: Body, worker: dict[str, str], db_session: Session
) -> None:
    body["people"][1]["citizenship_status"] = "declined"
    number = _file(api, body, worker)
    (fact,) = db_session.scalars(select(PersonFact))
    assert (fact.fact_type_code, fact.source) == ("immigration_status_declined", "self_attested")
    statuses = db_session.scalar(text("SELECT count(*) FROM immigration_status"))
    assert statuses == 1  # the mother's only
    shown = api.get(f"{V2}/{number}", headers=worker).json()
    assert [p["citizenship_status"] for p in shown["people"]] == ["us_citizen", "declined"]
    assert _reported(shown) == body
    in_v1 = api.get(f"{V1}/{number}", headers=worker).json()
    assert in_v1["people"][0]["citizenship_status"] == "us_citizen"
    assert "citizenship_status" not in in_v1["people"][1]  # version 1 has no word for it
    refused = api.post(V1, json=body, headers=worker)
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["loc"] == ["body", "people", 1, "citizenship_status"]


def test_the_others_still_get_snap_and_nobody_asks_for_the_status_again(
    api: TestClient,
    body: Body,
    mint: Callable[..., str],
    drafts: None,
    demo_mode: DemoMode,
) -> None:
    worker = bearer(mint(sub="worker-0126", roles=["eligibility_worker"]))
    body["people"][1]["citizenship_status"] = "declined"
    number = _file(api, body, worker)
    child = api.get(f"{V2}/{number}", headers=worker).json()["people"][1]["person_id"]

    def decide() -> Body:
        decided = api.post(f"{V1}/{number}/determine", headers=worker)
        assert decided.status_code == 201, decided.text
        return dict(decided.json())

    first = decide()
    assert "SNAP-STATUS-NOT-GIVEN" in json.dumps(first["trace"])
    assert not [f for f in first["facts_needed"] if f["fact"] == "immigration_status"]

    # A status given after all decides instead.
    said = {"answers": {"status": "us_citizen"}, "reported_on": FILED}
    url = f"{V1}/{number}/people/{child}/immigration-status"
    assert api.post(url, json=said, headers=worker).status_code == 200
    filed = api.get(f"{V2}/{number}", headers=worker).json()  # as it was filed
    assert filed["people"][1]["citizenship_status"] == "declined"
    assert "SNAP-STATUS-NOT-GIVEN" not in json.dumps(decide()["trace"])


# -- foster care and guardianship payments (#164) ----------------------------------------------

FOSTER = {"person": "p1", "type": "foster_care", "amount": "900.00", "frequency": "monthly"}


def test_a_foster_care_payment_says_whom_it_is_for(
    api: TestClient, body: Body, worker: dict[str, str], db_session: Session
) -> None:
    """7 CFR 273.9(b)(2)(ii), (c)(15); RICR 1.5.3(A)(24): it counts only for a member."""
    body["income"] = [FOSTER | {"for_person": "p2"}]
    number = _file(api, body, worker)
    shown = api.get(f"{V2}/{number}", headers=worker).json()
    assert _reported(shown) == body
    child = shown["people"][1]["person_id"]
    (row,) = db_session.scalars(select(Income))
    assert (str(row.for_person_id), row.income_type) == (child, "foster_care")
    in_v1 = api.get(f"{V1}/{number}", headers=worker).json()
    assert in_v1["income"] == [FOSTER]  # version 1 has no word for whom it is for
    refused = api.post(V1, json=body, headers=worker)
    assert refused.status_code == 422
    without = body | {"income": [FOSTER]}
    (problem,) = api.post(V1, json=without, headers=worker).json()["detail"]
    assert (problem["type"], problem["loc"]) == ("version_2_needed", ["body", "income", 0, "type"])


@pytest.mark.parametrize(
    ("item", "code"),
    [
        (FOSTER, "for_person_required"),
        (FOSTER | {"type": "wages", "for_person": "p2"}, "for_person_not_foster_care"),
        (FOSTER | {"for_person": "p9"}, "unknown_ref"),
        (FOSTER | {"for_person": "p1"}, "same_person"),
    ],
)
def test_whom_a_payment_is_for_is_checked_before_anything_is_saved(
    api: TestClient,
    body: Body,
    worker: dict[str, str],
    db_session: Session,
    item: Body,
    code: str,
) -> None:
    body["income"] = [item]
    response = api.post(V2, json=body, headers=worker)
    assert response.status_code == 422
    (problem,) = response.json()["detail"]
    assert (problem["type"], problem["loc"]) == (code, ["body", "income", 0, "for_person"])
    assert db_session.scalar(text("SELECT count(*) FROM application")) == 0
