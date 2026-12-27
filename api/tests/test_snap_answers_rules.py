"""What the endpoints of #124 accept, refuse, keep and audit: docs/architecture/snap-answers.md."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, Outcome
from app.core.auth import ROLE_PERMISSIONS, Permission
from app.core.config import get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.facts import REGISTRY
from app.models.application import Application
from app.models.audit import AuditEvent
from app.models.financial import Frequency, IncomeType
from app.models.household import INVERSE, LivingArrangement, RelationshipType
from app.models.person import IdentifierType, Person, SexAtBirth
from app.models.status import DisabilitySource, DisabilityType, FacilityType
from app.schemas.snap_answers import MEDICAID_ONLY, RecordKind, WorkStatus
from app.services import snap_answers
from app.services.evidence import Provenance, SameTransactionError
from app.services.person import DemographicsIn, NameIn
from app.services.snap_answers import SSN_ANSWERED
from app.services.snap_open_facts import NO_REQUEST
from app.services.snap_records import FACT_TYPES, NOT_ASKED, Proof, SnapRecords
from tests.auth_helpers import bearer
from tests.snap_answers_helpers import FILED, LATER, PROOF, SAID, Worker
from tests.test_snap_determinations import (
    PROVED,
    URL,
    Body,
    Mint,
    registered,
    reviewed,
    without_ids,
)
from tests.test_snap_determinations import SAID as REPORTED

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db
WORK, EATS = "work-status", "eats-together"
MATCH = "disqualifications"
ANSWERS = ["body", "answers"]


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Worker:
    return Worker(api, db_session, mint)


@pytest.fixture
def filed(worker: Worker) -> Worker:
    worker.file()
    return worker


def _place(*where: str | int) -> list[Any]:
    return [*ANSWERS, *where]


# -- who may do this ---------------------------------------------------------------------------


def _every_request(worker: Worker) -> list[tuple[str, str]]:
    paths = worker.api.get("/openapi.json").json()["paths"]
    start = f"{URL}/{{application_id}}/"
    ids = {
        "application_id": worker.application,
        "person_id": str(worker.ids["ben"]),
        "restoration_id": str(uuid.uuid4()),
    }
    return [
        (method.upper(), path.format(record_id=uuid.uuid4(), match_id="m-1", **ids))
        for path, methods in paths.items()
        for method in methods
        # Deciding, denying for what was not given, and reading decisions and the clock (#159), are
        # tested where they are made.
        if path.startswith(start)
        and not path.endswith(
            ("/determine", "/deny-for-missing-proof", "/determinations", "/clock")
        )
    ]


@pytest.mark.parametrize(
    "role", ["assister", "applicant", "authorized_representative", "policy_admin", "auditor"]
)
def test_only_those_who_decide_may_record(filed: Worker, mint: Mint, role: str) -> None:
    """Assisters file applications, but don't vouch for proof or see a disqualification match."""
    before = filed.records()
    someone = bearer(mint(sub="someone-0001", roles=(role,)))
    requests = _every_request(filed)
    # With who joined and incomes, bills and resources added or ended (#182), restoration (#171),
    # the National Accuracy Clearinghouse (#37), asking electronic sources (#43), and the notice
    # of expiration, the interview, the notice of missed interview and the denial for it, and
    # the migrant reminder letter (#45), and the applicant's race and ethnicity.
    assert len(requests) == 57
    for method, path in requests:
        response = filed.api.request(method, path, json={}, headers=someone)
        assert (response.status_code, response.json()) == (403, {"detail": "Forbidden"}), path
    assert filed.records() == before


def test_workers_and_supervisors_may(filed: Worker, mint: Mint) -> None:
    filed.worker = bearer(mint(sub="supervisor-0001", roles=("supervisor",)))
    (record,) = filed.say("ri-works-coverage", "ben", {"covered": False})
    assert record in filed.records()


def test_whoever_may_record_may_read_decisions() -> None:
    """``GET /records`` gives the id of the latest one."""
    for permissions in ROLE_PERMISSIONS.values():
        if Permission.EVIDENCE_RECORD in permissions:
            assert Permission.DETERMINATION_READ in permissions


# -- ids that are not about this application ---------------------------------------------------


def test_what_is_not_about_the_application_is_not_found(filed: Worker, mint: Mint) -> None:
    """Whether it exists on another application or nowhere makes no difference."""
    other = Worker(filed.api, filed.session, mint)
    other.file()
    strangers = [str(uuid.uuid4()), str(other.ids["ben"])]
    records = [str(uuid.uuid4()), *(r["record_id"] for r in other.records())]
    wages, rent = other.record("income"), filed.record("expenses", type="dependent_care")
    savings, ana = filed.record("resources"), str(filed.ids["ana"])

    def missing(path: str, body: Body) -> None:
        assert filed.post(path, body, 404) == {"detail": "not found"}, path

    for person in strangers:
        missing(f"/people/{person}/{WORK}", {"answers": {"unfit": True}} | SAID)
        missing(f"/people/{person}/ssn", {"answers": {"number": "000-12-3456"}} | SAID)
        for a, b in ((ana, person), (person, ana)):
            missing("/relationships", {"answers": {"a": a, "b": b, "kind": "spouse"}} | SAID)
        missing(f"/expenses/{rent['record_id']}", {"answers": {"for_person_id": person}} | SAID)
        owners = [{"person_id": person, "share": "1", "can_access": True}]
        missing(f"/resources/{savings['record_id']}", {"answers": {"owners": owners}} | SAID)
    for record in records:
        body = {"version": wages["version"], "source": "document", "verified_on": LATER}
        for action in ("verify", "rule-out"):
            missing(f"/records/{record}/{action}", body)
        for kind in ("income", "expenses", "resources"):
            missing(
                f"/{kind}/{record}",
                {"answers": {"amount": "1"}} | SAID
                if kind != "resources"
                else {"answers": {"value": "1"}} | SAID,
            )
    # A record of another kind is none of that kind.
    missing(f"/income/{rent['record_id']}", {"answers": {"amount": "1"}} | SAID)
    filed.application = str(uuid.uuid4())
    missing("/household", {"answers": {"farmworker": False}} | SAID)
    response = filed.api.get(f"{URL}/{filed.application}/records", headers=filed.worker)
    assert (response.status_code, response.json()) == (404, {"detail": "not found"})


def test_nothing_is_recorded_once_a_person_was_merged_into_another(filed: Worker) -> None:
    ben = filed.ids["ben"]
    copy = Person()
    filed.session.add(copy)
    filed.session.flush()
    filed.people.merge(ben, copy.id, "the same person twice")
    filed.session.commit()
    body = {"answers": {"farmworker": False}} | SAID
    (problem,) = filed.post("/household", body, 409)["detail"]
    assert (problem["type"], problem["loc"]) == ("person_merged", ["path", "application_id"])


# -- what is on record -------------------------------------------------------------------------


def test_what_the_records_show(filed: Worker) -> None:
    """Kinds without a request of their own, and nothing sensitive or that names anyone."""
    ben = filed.ids["ben"]
    filed.status.admit(
        ben, FacilityType.SUBSTANCE_USE_TREATMENT, "Synthetic Center", REPORTED, FILED
    )
    filed.status.record_disability(
        ben, DisabilityType.DISABLED, DisabilitySource.SSA, REPORTED, FILED
    )
    filed.answer("pregnancy", {"expected_due_date": "2027-02-01", "number_expected": 1}, "ana")
    filed.numbers("ana")
    shown = filed.on_record()
    assert shown["latest_determination_id"] is None
    by_kind = {(r["kind"], r["person_id"]): r for r in shown["records"]}
    ana, ben_id = str(filed.ids["ana"]), str(ben)
    stay = by_kind["stay", ben_id]
    assert (stay["answers"], stay["actions"]) == ({}, ["verify", "contradict", "rule-out"])
    assert by_kind["pregnancy", ana]["answers"] == {}
    finding = by_kind["disability-finding", ben_id]
    assert finding["answers"] == {"determined_by": "ssa"}
    number = by_kind["ssn", ana]
    assert number["answers"] == {"on_file": True, "status": None}
    assert number["actions"] == ["answer"]  # nothing waits for SSA to confirm it
    savings = by_kind["resources", None]
    assert savings["answers"]["owed"] is None  # the form doesn't ask
    (owner,) = savings["answers"]["owners"]
    assert owner == {"person_id": ana, "share": "1", "can_access": None}
    assert by_kind["resource-ownership", ana]["answers"] == {
        "resource_id": savings["record_id"],
        "share": "1",
        "can_access": None,
    }
    assert all(r["counts"] and r["valid_from"] == "2026-11-04" for r in shown["records"])

    written = json.dumps(shown).lower()
    for person in filed.home["people"]:
        assert person["given_name"].lower() not in written
        assert person["ssn"][-4:] not in without_ids(written)
    assert "substance" not in written and "center" not in written

    decision = filed.determine()["determination_id"]
    assert filed.on_record()["latest_determination_id"] == decision
    again = filed.determine()["determination_id"]
    assert filed.on_record()["latest_determination_id"] == again


def test_a_place_that_is_not_a_home_is_not_named(filed: Worker) -> None:
    filed.at_home("ben", arrangement=LivingArrangement.SHELTER)
    home = filed.record("home", "ben")
    assert home["answers"] == {"living_arrangement": None, "address": None}


def _answers(value: Any) -> Any:
    """Only what is answered, also within the owners."""
    if isinstance(value, dict):
        return {k: _answers(v) for k, v in value.items() if v is not None}
    return [_answers(v) for v in value] if isinstance(value, list) else value


HOME_IS_AT = {"line1": "12 EXAMPLE ST", "city": "PROVIDENCE", "state": "RI", "zip5": "02903"}
BY_ITSELF: list[tuple[str, Body]] = [
    ("birth-date", {"birth_date": "1988-02-03"}),
    ("home", {"living_arrangement": "homeless"}),
    ("home", {"living_arrangement": "private_residence", "address": HOME_IS_AT}),
    ("living-situation", {"arrangement": "foster"}),
    ("lives-together", {"together": False}),
    ("eats-together", {"together": False}),
    ("ssn", {"status": "applied"}),
    ("immigration-status", {"status": "refugee"}),
    ("status-declined", {"declined": True}),
    (
        "immigration-history",  # none of its answers can be left out
        {
            "earlier_statuses": [],
            "qualified_since": "none",
            "groups": [],
            "military_connection": False,
            "lawfully_residing_on_august_22_1996": False,
        },
    ),
    ("disability-benefits", {"benefit": "ssi"}),
    (MATCH, {MATCH: []}),
    ("student-status", {"enrollment": "not_enrolled"}),
    ("identity", {"confirmed": True}),
    ("ri-works-coverage", {"covered": False}),
    ("energy-assistance", {"received": False}),
    ("heating-or-cooling", {"billed": False}),
    ("interview", {"outcome": "held", "on": "2026-11-20", "method": "telephone"}),
    ("race-ethnicity", {"race": ["asian", "white"]}),
    ("race-ethnicity", {"ethnicity": "declined"}),
    *(
        ("household", {name: False})
        for name in ("tanf_funded_service", "farmworker", "destitute", "average_expenses")
    ),
    *(
        (WORK, {name: value})
        for name, value in (
            *(
                (name, False)
                for name, field in WorkStatus.model_fields.items()
                if "bool" in str(field)
            ),
            ("weekly_hours", "0"),
            ("unpaid_hours", "0"),
            ("program_hours", "0"),
            ("countable_months", []),
        )
    ),
    ("income", {"amount": "10.00"}),
    ("expenses", {"amount": "10.00"}),
    ("resources", {"value": "10.00"}),
    ("relationships", {"kind": "parental_control"}),
]


@pytest.mark.parametrize("how", [SAID, PROOF], ids=["said", "proved"])
@pytest.mark.parametrize(
    ("kind", "answers"), BY_ITSELF, ids=[f"{k}-{'-'.join(a)}" for k, a in BY_ITSELF]
)
def test_what_nobody_was_asked_is_not_shown_as_an_answer(
    filed: Worker, kind: str, answers: Body, how: Body
) -> None:
    """One answer at a time. Whatever else the record shows was on the form."""
    if kind in ("interview", "race-ethnicity") and how is PROOF:  # nothing could prove them
        assert filed.refused(kind, None, answers, how) == ("answers_conflict", ["body", "source"])
        return
    before: Body = {}
    if kind == "relationships":
        filed.file(relationships=[])
        answers = answers | {"a": str(filed.ids["ben"]), "b": str(filed.ids["leo"])}
    about, more = "ben", {}
    if kind in ("income", "expenses", "resources"):
        which = {"type": "dependent_care"} if kind == "expenses" else {}
        record = filed.record(kind, **which)
        about, before, more = record["record_id"], record["answers"], {"version": record["version"]}
        if kind == "resources" and how is PROOF:
            owners = [o | {"can_access": True} for o in before["owners"]]
            answers = answers | {"owed": "0.00", "owners": owners}  # all of it has to be proved
    elif known := filed.records(kind, "ben"):
        more = {"version": known[0]["version"]}
    if kind == "resources":
        assert (before["owed"], before["owners"][0]["can_access"]) == (None, None)
    expected = _answers(before | answers) | ({"on_file": False} if kind == "ssn" else {})
    shown = [r for r in filed.say(kind, about, answers, how, **more) if r["kind"] == kind]
    read = [r for r in filed.records(kind) if r["record_id"] in {s["record_id"] for s in shown}]
    assert len(shown) == 1 and read == shown
    (record,) = shown
    if kind == "relationships":
        assert record["answers"] == expected
    assert _answers(record["answers"]) == expected
    assert set(record["proved"]) | set(record["without_proof"]) <= set(answers)


def test_every_request_is_tried_by_itself() -> None:
    assert {kind for kind, _ in BY_ITSELF} == set(RecordKind) - NO_REQUEST - MEDICAID_ONLY
    # The extended months come with ``lost_regaining_work``, tested below.
    tried = {name for kind, answers in BY_ITSELF if kind == WORK for name in answers}
    assert tried == WorkStatus.model_fields.keys() - {"extension_months"}


def test_every_placeholder_of_a_registered_fact_is_known() -> None:
    """A field that is neither required nor empty by default would be shown as an answer."""
    found: Body = {}
    for code in FACT_TYPES.values():
        for name, about in REGISTRY.get(code).model.model_fields.items():
            default = about.get_default(call_default_factory=True)
            if not about.is_required() and default is not None:
                found[name] = default
    assert found == NOT_ASKED | {"number_expected": 1}  # of a pregnancy, which is never shown


def test_a_real_none_is_shown_where_the_record_can_tell(filed: Worker) -> None:
    (record,) = filed.say(WORK, "ana", {"lost_regaining_work": True, "extension_months": []})
    assert record["answers"]["extension_months"] == []
    version = {"version": record["version"]}
    (record,) = filed.say(WORK, "ana", {"lost_regaining_work": None, "unfit": True}, **version)
    assert record["answers"]["extension_months"] == []  # it was given, and not taken back

    savings = filed.record("resources")
    owner = {"person_id": str(filed.ids["ana"]), "share": "1", "can_access": True}
    everything = {"value": "812.40", "owed": "0", "owners": [owner]}
    filed.say("resources", savings["record_id"], everything, PROOF)
    version = {"version": filed.record("resources")["version"]}
    filed.say("resources", savings["record_id"], {"value": "900.00"}, **version)
    worth = filed.record("resources")  # what was proved about the rest is still known
    assert (worth["verification"], worth["proved"]) == ("unverified", ["owed", "type"])
    assert (worth["answers"]["owed"], worth["answers"]["owners"]) == ("0.00", [owner])


def test_answers_that_were_recorded_some_other_way(filed: Worker) -> None:
    """By a script, for example. No month was extended, which goes together with the yes. What is
    recorded about the household counts only if it is about the applicant."""
    regained = {"lost_regaining_work": True, "extension_months": []}
    filed.answer("snap_work_status", regained, "ana")
    assert filed.record(WORK, "ana")["answers"]["extension_months"] == []
    filed.answer("snap_work_status", {"lost_regaining_work": False}, "ben")
    assert filed.record(WORK, "ben")["answers"]["extension_months"] is None
    filed.answer("snap_household", {"farmworker": True}, "ben")
    assert filed.records("household") == []


def test_only_the_months_go_together_with_a_yes_to_the_work_lost() -> None:
    """``fact_answers`` takes an empty list as an answer because of that yes. If a work record
    held another answer that can be a placeholder, it would have to be told apart by itself."""
    assert NOT_ASKED.keys() & WorkStatus.model_fields.keys() == {"extension_months"}


def test_a_validation_error_has_no_values_in_it() -> None:
    """It can reach a log."""
    with pytest.raises(ValidationError) as caught:
        WorkStatus.model_validate({"weekly_hours": "synthetic value"})
    assert "weekly_hours" in str(caught.value)
    assert "synthetic value" not in str(caught.value)


@pytest.mark.parametrize("proof", [False, True])
def test_a_no_to_including_someone_is_told_from_no_answer(filed: Worker, proof: bool) -> None:
    living, how = "living-situation", PROOF if proof else SAID
    (unasked,) = filed.say(living, "ben", {"arrangement": "foster"}, how)
    assert unasked["answers"]["joins_household"] is None
    (record,) = filed.say(living, "ben", {"joins_household": False}, how)
    assert record["version"] != unasked["version"]
    assert record["answers"]["joins_household"] is False
    assert record["verification"] == ("verified" if proof else "unverified")
    assert filed.say(living, "ben", {"joins_household": False}) == [record]  # nothing new
    (record,) = filed.act(record, "contradict")["records"]
    assert record["answers"]["joins_household"] is False
    (record,) = filed.act(record, "verify")["records"]
    assert (record["answers"]["joins_household"], record["verification"]) == (False, "verified")
    for answer in (True, None):  # a household can change its mind, or the answer was a mistake
        sent = {"joins_household": answer}
        (record,) = filed.say(living, "ben", sent, version=record["version"])
        assert record["answers"]["joins_household"] is answer
        assert filed.records(living) == [record]


def test_another_answer_does_not_turn_an_old_placeholder_into_a_no(
    filed: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Version 1 held ``false`` when nobody had asked. The next version of the record must not."""
    get = REGISTRY.get
    monkeypatch.setattr(REGISTRY, "get", lambda code, version=None: get(code, version or 1))
    filed.answer("snap_living_situation", {"arrangement": "foster"}, "ben")
    monkeypatch.undo()
    assert filed.record("living-situation", "ben")["answers"]["joins_household"] is None
    (record,) = filed.say("living-situation", "ben", {"place": "home"}, PROOF)
    assert record["answers"]["joins_household"] is None


# -- answers that are added, changed and taken back --------------------------------------------


def test_answers_on_one_record_are_kept(filed: Worker) -> None:
    (first,) = filed.say(WORK, "ana", {"pregnant": True})
    (second,) = filed.say(WORK, "ana", {"weekly_hours": "25.0"})
    assert (second["record_id"], second["kind"]) == (first["record_id"], WORK)
    assert second["version"] != first["version"]
    known = {k: v for k, v in second["answers"].items() if v not in (None, [])}
    assert known == {"pregnant": True, "weekly_hours": "25"}
    assert second["answers"]["unfit"] is None  # unknown, and not a "no"


def test_changing_an_answer_takes_the_version_that_was_seen(filed: Worker) -> None:
    (first,) = filed.say(WORK, "ana", {"weekly_hours": "25"})
    wrong = ("record_changed", ["body", "version"])
    assert filed.refused(WORK, "ana", {"weekly_hours": "10"}, status=409) == wrong
    (second,) = filed.say(WORK, "ana", {"indian": False})
    stale = {"version": first["version"]}
    assert filed.refused(WORK, "ana", {"weekly_hours": "10"}, status=409, **stale) == wrong
    (third,) = filed.say(WORK, "ana", {"weekly_hours": "10"}, version=second["version"])
    assert third["answers"]["weekly_hours"] == "10"
    assert third["answers"]["indian"] is False
    (same,) = filed.say(WORK, "ana", {"weekly_hours": "10"})
    assert same == third  # said again: nothing new is recorded


def test_an_answer_can_be_taken_back(filed: Worker) -> None:
    (said,) = filed.say(WORK, "ana", {"unfit": True, "indian": True})
    (back,) = filed.say(WORK, "ana", {"unfit": None}, version=said["version"])
    assert (back["answers"]["unfit"], back["answers"]["indian"]) == (None, True)
    assert (back["verification"], back["proved"]) == ("unverified", [])
    assert filed.refused(WORK, "ana", {"unfit": None}) == ("nothing_answered", ANSWERS)
    assert filed.refused(WORK, "ben", {"unfit": None}) == ("nothing_answered", ANSWERS)
    assert filed.refused("household", None, {}) == ("nothing_answered", ANSWERS)


@pytest.mark.parametrize(
    ("before", "sent", "after"),
    [
        # Each: the answers and whether they are proved, then status and answers without proof.
        (({"unfit": True}, True), ({"weekly_hours": "9"}, True), ("verified", [])),
        (({"unfit": True}, True), ({"pregnant": True}, False), ("verified", ["pregnant"])),
        (({"unfit": True}, True), ({"workfare": False}, False), ("verified", ["workfare"])),
        (({"unfit": True}, True), ({"workfare": True}, False), "proof_on_record"),
        (({"unfit": True}, True), ({"unfit": False}, False), ("unverified", [])),
        (({"unfit": True}, True), ({"unfit": True}, False), ("verified", [])),
        (({"indian": True}, True), ({"unfit": True}, False), ("unverified", [])),
        (({"unfit": True}, False), ({"unfit": True}, True), ("verified", [])),
        (({"unfit": True}, False), ({"weekly_hours": "9"}, True), ("unverified", [])),
        (({"pregnant": True}, False), ({"weekly_hours": "9"}, True), ("verified", ["pregnant"])),
        (({"unfit": False}, False), ({"weekly_hours": "9"}, True), ("verified", ["unfit"])),
    ],
)
def test_proof_is_neither_lost_nor_made_up(
    filed: Worker, before: tuple[Body, bool], sent: tuple[Body, bool], after: Any
) -> None:
    (record,) = filed.say(WORK, "ana", before[0], PROOF if before[1] else SAID)
    how = (PROOF if sent[1] else SAID) | {"version": record["version"]}
    if isinstance(after, str):
        (name,) = sent[0]
        assert filed.refused(WORK, "ana", sent[0], how, 409) == (after, _place(name))
        return
    (record,) = filed.say(WORK, "ana", sent[0], how)
    assert (record["verification"], record["without_proof"]) == after


@pytest.mark.parametrize(
    "answer", sorted(WorkStatus.model_fields.keys() - {"unfit", "extension_months"})
)
def test_which_work_answers_need_proof_beside_one_that_is_proved(
    filed: Worker, answer: str
) -> None:
    """The rest is taken on the household's word, so it doesn't put in doubt what is proved."""
    hours = {"weekly_hours", "unpaid_hours", "program_hours"}
    value: Any = "9" if answer in hours else True
    sent = {answer: ["2026-10-01"] if answer.endswith("_months") else value}
    if answer == "lost_regaining_work":  # these go together
        sent["extension_months"] = ["2026-10-01"]
    filed.say(WORK, "ana", {"unfit": True}, PROOF)
    if answer in hours | {"workfare", "worked_80_hours_in_30_days"}:
        error = filed.refused(WORK, "ana", sent, status=409)
        assert error == ("proof_on_record", _place(answer))
    else:
        (record,) = filed.say(WORK, "ana", sent)
        assert (record["verification"], record["without_proof"]) == ("verified", sorted(sent))


def test_an_answer_without_proof_can_be_proved_later(filed: Worker) -> None:
    filed.say(WORK, "ana", {"unfit": True}, PROOF)
    filed.say(WORK, "ana", {"pregnant": True, "indian": True})
    (record,) = filed.say(WORK, "ana", {"pregnant": True}, PROOF)
    assert (record["verification"], record["without_proof"]) == ("verified", ["indian"])
    (record,) = filed.say(WORK, "ana", {"indian": None}, version=record["version"])
    assert (record["verification"], record["without_proof"]) == ("verified", [])


def test_proof_of_one_answer_after_the_other(filed: Worker) -> None:
    """Nothing has to be proved twice."""
    filed.say(WORK, "ana", {"unfit": True, "weekly_hours": "9", "indian": True})
    (half,) = filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF)
    assert (half["verification"], half["proved"]) == ("unverified", ["weekly_hours"])
    (more,) = filed.say(WORK, "ana", {"pregnant": True})
    assert (more["verification"], more["proved"]) == ("unverified", ["weekly_hours"])
    (both,) = filed.say(WORK, "ana", {"unfit": True}, PROOF)
    assert (both["verification"], both["proved"]) == ("verified", [])
    assert both["without_proof"] == ["indian", "pregnant"]


@pytest.mark.parametrize("instead", [None, False])
def test_proof_counts_again_once_an_unproved_answer_is_taken_back(
    filed: Worker, instead: bool | None
) -> None:
    filed.say(WORK, "ana", {"unfit": True, "weekly_hours": "9"})
    (half,) = filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF)
    later = SAID | {"reported_on": "2026-11-25"}
    (again,) = filed.say(WORK, "ana", {"indian": True}, later)
    assert (again["source"], again["proved"]) == ("self_attested", half["proved"])
    (back,) = filed.say(WORK, "ana", {"unfit": instead}, later, version=again["version"])
    assert (back["verification"], back["source"]) == ("verified", "document")
    assert back["reported_on"] == LATER  # when the proof was seen
    assert back["without_proof"] == ["indian", *([] if instead is None else ["unfit"])]


def test_the_latest_proof_of_what_is_left_is_named(filed: Worker) -> None:
    """And who reported it, as before."""
    three = {"unfit": True, "weekly_hours": "9", "unpaid_hours": "3"}
    (said,) = filed.say(WORK, "ana", three)
    (row,) = filed.facts.facts.as_of(FILED, fact_id=uuid.UUID(said["record_id"]))
    ben = filed.ids["ben"]
    filed.facts.facts.correct(row.fact_id, replace(REPORTED, reported_by_person_id=ben))
    filed.session.commit()
    filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF | {"reported_on": "2026-11-21"})
    other = PROOF | {"source": "collateral_contact", "reported_on": "2026-11-22"}
    (half,) = filed.say(WORK, "ana", {"unpaid_hours": "3"}, other)
    (back,) = filed.say(WORK, "ana", {"unfit": None}, version=half["version"])
    assert (back["verification"], back["source"]) == ("verified", "collateral_contact")
    assert back["reported_on"] == "2026-11-22"
    (row,) = filed.facts.facts.as_of(FILED, fact_id=uuid.UUID(said["record_id"]))
    assert row.reported_by_person_id == ben
    filed.session.commit()


def test_the_same_proof_again_is_nothing_new_on_a_contradicted_record(filed: Worker) -> None:
    (record,) = filed.say(WORK, "ana", {"unfit": True, "weekly_hours": "9"})
    filed.act(record, "contradict")
    (half,) = filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF)
    assert filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF) == [half]


def test_a_check_that_is_still_open_stays_open_until_everything_is_proved(filed: Worker) -> None:
    """Only a status is sent to USCIS here, but another record can be waiting for a check too."""
    (said,) = filed.say(WORK, "ana", {"unfit": True, "weekly_hours": "9"})
    waiting = replace(REPORTED, verification_status=VerificationStatus.PENDING)
    filed.facts.facts.correct(uuid.UUID(said["record_id"]), waiting)
    filed.session.commit()
    (half,) = filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF)
    assert (half["verification"], half["proved"]) == ("pending", ["weekly_hours"])
    (both,) = filed.say(WORK, "ana", {"unfit": True}, PROOF)
    assert both["verification"] == "verified"


def test_a_worker_can_record_an_answer_and_wait_for_its_proof(filed: Worker) -> None:
    (proved,) = filed.say(WORK, "ana", {"unfit": True}, PROOF)
    error = filed.refused(WORK, "ana", {"weekly_hours": "9"}, status=409)
    assert error == ("proof_on_record", _place("weekly_hours"))
    (waits,) = filed.say(WORK, "ana", {"weekly_hours": "9"}, wait_for_proof=True)
    assert (waits["verification"], waits["proved"]) == ("unverified", ["unfit"])
    assert waits["record_id"] == proved["record_id"]
    (both,) = filed.say(WORK, "ana", {"weekly_hours": "9"}, PROOF)
    assert (both["verification"], both["without_proof"]) == ("verified", [])


def test_proof_and_a_report_at_the_same_time(filed: Worker) -> None:
    """Whoever comes first, neither is lost, and the report doesn't pass for proved."""
    sent: list[tuple[Body, Body, Body]] = [
        ({"unfit": True}, PROOF, {}),
        ({"weekly_hours": "9"}, SAID, {"wait_for_proof": True}),
    ]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda one: filed.say(WORK, "ana", one[0], one[1], **one[2]), sent))
    record = filed.record(WORK, "ana")
    assert (record["answers"]["unfit"], record["answers"]["weekly_hours"]) == (True, "9")
    assert (record["verification"], record["proved"]) == ("unverified", ["unfit"])


def test_what_was_proved_before_uscis_checks_the_status_stays_proved(filed: Worker) -> None:
    status = "immigration-status"
    version = filed.record(status, "ben")["version"]
    said = {"status": "refugee", "granted_on": "2020-05-01"}
    filed.say(status, "ben", said, version=version)
    (record,) = filed.say(status, "ben", {"granted_on": "2020-05-01"}, PROOF)
    (checking,) = filed.act(record, "uscis-check")["records"]
    assert (checking["verification"], checking["proved"]) == ("pending", ["granted_on"])
    (confirmed,) = filed.say(status, "ben", {"status": "refugee"}, PROOF | {"source": "fdsh_vlp"})
    assert (confirmed["verification"], confirmed["source"]) == ("verified", "fdsh_vlp")


def test_the_household_can_say_something_else_about_one_income(filed: Worker) -> None:
    wages = filed.record("income")
    (proved,) = filed.act(wages, "verify")["records"]
    (said,) = filed.say("income", wages["record_id"], {"amount": "2000"}, version=proved["version"])
    assert (said["answers"]["amount"], said["verification"]) == ("2000.00", "unverified")
    (proved,) = filed.say("income", wages["record_id"], {"amount": "2000"}, PROOF)
    assert proved["verification"] == "verified"  # the rest was proved already


# -- what changed after the application --------------------------------------------------------


def test_a_change_afterwards_does_not_touch_the_application(filed: Worker) -> None:
    filed.say(WORK, "ana", {"weekly_hours": "25"})
    before = filed.record(WORK)
    version = before["version"]
    (later,) = filed.say(
        WORK, "ana", {"weekly_hours": "0"}, changed_on="2026-11-15", version=version
    )
    assert (later["counts"], later["valid_from"], later["valid_to"]) == (False, "2026-11-15", None)
    assert later["record_id"] != before["record_id"]
    now = filed.record(WORK)
    assert (now["answers"], now["valid_to"]) == (before["answers"], "2026-11-15")
    # A correction for the application date leaves the change as it is.
    filed.say(WORK, "ana", {"weekly_hours": "30"}, version=now["version"])
    assert filed.record(WORK)["valid_to"] == "2026-11-15"


def test_an_answer_for_the_application_date_ends_where_a_later_one_begins(filed: Worker) -> None:
    filed.say("ri-works-coverage", "ben", {"covered": True}, changed_on="2026-11-15")
    assert filed.records("ri-works-coverage") == []
    (first,) = filed.say("ri-works-coverage", "ben", {"covered": False})
    assert (first["counts"], first["valid_to"]) == (True, "2026-11-15")


def test_income_that_changed_afterwards(filed: Worker) -> None:
    wages = filed.record("income")
    change = {"amount": "0"}, SAID | {"changed_on": "2026-11-10"}
    (ended,) = filed.say("income", wages["record_id"], *change, version=wages["version"])
    assert (ended["answers"]["amount"], ended["counts"]) == ("0.00", False)
    assert filed.record("income")["answers"] == wages["answers"]


@pytest.mark.parametrize(
    ("how", "error"),
    [
        ({"changed_on": "2026-11-04"}, ("change_not_after_application", ["body", "changed_on"])),
        ({"changed_on": "2999-01-01"}, ("date_in_future", ["body", "changed_on"])),
        ({"reported_on": "2999-01-01"}, ("date_in_future", ["body", "reported_on"])),
        ({"verified": True}, ("proof_needed", ["body", "source"])),
        ({"source": "fdsh_irs"}, ("literal_error", ["body", "source"])),
        ({"note": "x"}, ("extra_forbidden", ["body", "note"])),
    ],
)
def test_how_an_answer_is_sent(filed: Worker, how: Body, error: Any) -> None:
    assert filed.refused("household", None, {"farmworker": True}, SAID | how) == error


# -- two at once -------------------------------------------------------------------------------


def test_two_workers_at_once_keep_both_answers(
    filed: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No answer is lost. Waiting too long is ``test_one_at_a_time``: here each may wait longer
    than its 2 seconds, which four requests in a row can take on a busy machine."""
    monkeypatch.setattr(snap_answers, "TRIES", 300)
    sent: list[Body] = [{"unfit": True}, {"indian": False}, {"pregnant": False}, {"workfare": True}]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda answers: filed.say(WORK, "ana", answers), sent))
    answers = filed.record(WORK, "ana")["answers"]
    assert {k: v for each in sent for k, v in each.items()}.items() <= answers.items()


def test_one_at_a_time(
    filed: Worker, owner_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(snap_answers, "TRIES", 2)
    lock = func.hashtextextended(filed.application, 0)
    owner_session.execute(select(func.pg_advisory_xact_lock(lock)))
    error = filed.refused("household", None, {"farmworker": True}, status=409)
    assert error == ("being_changed", ["path", "application_id"])
    owner_session.rollback()
    filed.say("household", None, {"farmworker": True})


def test_it_tries_again_after_what_was_recorded_meanwhile(
    filed: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    fact, tries = snap_answers.SnapAnswerService.fact, []

    def first_too_early(self: Any, *args: Any) -> Any:
        tries.append(1)
        if len(tries) == 1:
            raise SameTransactionError("recorded later than this transaction began")
        return fact(self, *args)

    monkeypatch.setattr(snap_answers.SnapAnswerService, "fact", first_too_early)
    filed.say("household", None, {"farmworker": True})
    assert (len(tries), len(filed.records("household"))) == (2, 1)


# -- proof and contradictions ------------------------------------------------------------------


def test_a_contradiction_names_the_source_and_keeps_what_was_said(filed: Worker) -> None:
    wages = filed.record("income")
    (doubted,) = filed.act(wages, "contradict", contradicted_by="work_number")["records"]
    assert doubted["verification"] == "discrepant"
    assert (doubted["contradicted_by"], doubted["contradicted_on"]) == ("work_number", LATER)
    same = ("answers", "source", "reported_on", "record_id")
    assert {k: doubted[k] for k in same} == {k: wages[k] for k in same}
    # What the household says again does not settle it, and neither does it count against them.
    for answers in ({"amount": "2900"}, {"type": "wages", "amount": "1", "frequency": "monthly"}):
        version = filed.record("income")["version"]
        (still,) = filed.say("income", wages["record_id"], answers, version=version)
        assert (still["verification"], still["contradicted_by"]) == ("discrepant", "work_number")
    (proved,) = filed.act(still, "verify")["records"]
    assert (proved["verification"], proved["source"]) == ("verified", "document")
    assert (proved["contradicted_by"], proved["reported_on"]) == (None, LATER)


def test_a_contradiction_recorded_some_other_way_names_no_source(filed: Worker) -> None:
    (row,) = filed.money.income.as_of(FILED)
    other = Provenance(
        EvidenceSource.SELF_ATTESTED, VerificationStatus.DISCREPANT, change_reason="seen on a form"
    )
    filed.money.income.correct(row.fact_id, other)
    filed.session.commit()
    wages = filed.record("income")
    assert (wages["verification"], wages["contradicted_by"]) == ("discrepant", None)


def test_an_action_takes_the_version_that_was_seen(filed: Worker) -> None:
    wages = filed.record("income")
    filed.act(wages, "verify")
    for action in ("verify", "contradict"):
        (problem,) = filed.act(wages, action, 409)["detail"]
        assert (problem["type"], problem["loc"]) == ("record_changed", ["body", "version"])


def test_what_a_record_does_not_allow(filed: Worker) -> None:
    filed.numbers("ana")
    filed.act(filed.record("income"), "verify")
    refused = [
        (filed.record("ssn"), "verify"),
        (filed.record("ssn"), "contradict"),
        (filed.record("income"), "verify"),  # it is already
        (filed.record("income"), "rule-out"),  # recorded as zero instead
        (filed.record("resources"), "verify"),  # with what is owed, and who can get at it
        (filed.record("immigration-status", "ana"), "uscis-check"),  # a citizen
    ]
    for record, action in refused:
        assert action not in record["actions"]
        (problem,) = filed.act(record, action, 409)["detail"]
        assert (problem["type"], problem["loc"]) == ("not_for_this_record", ["path", "record_id"])


@pytest.mark.parametrize(
    ("action", "field", "value"),
    [
        ("contradict", "contradicted_by", "fdsh_irs"),
        ("contradict", "contradicted_by", "self_attested"),
        ("verify", "source", "fdsh_irs"),
        ("verify", "source", "self_attested"),
        ("rule-out", "source", "fdsh_irs"),
    ],
)
def test_sources_that_prove_nothing_here(
    filed: Worker, action: str, field: str, value: str
) -> None:
    """The IRS: what it says is federal tax information, and so is that it disagrees."""
    (problem,) = filed.act(filed.record("income"), action, 422, **{field: value})["detail"]
    assert (problem["type"], problem["loc"]) == ("literal_error", ["body", field])
    assert "input" not in problem and value not in problem["msg"]


def test_a_status_that_uscis_is_checking(filed: Worker) -> None:
    """7 CFR 273.2(f)(10)(iii): nobody is delayed or denied over it."""
    citizen = filed.record("immigration-status", "ben")
    (status,) = filed.say(
        "immigration-status", "ben", {"status": "refugee"}, version=citizen["version"]
    )
    assert "uscis-check" in status["actions"]
    (checking,) = filed.act(status, "uscis-check")["records"]
    assert (checking["verification"], checking["source"]) == ("pending", "self_attested")
    assert checking["actions"] == ["answer", "verify"]
    assert filed.act(checking, "contradict", 409)["detail"][0]["type"] == "not_for_this_record"
    waits = filed.determine()
    assert "immigration_status" not in {f["fact"] for f in waits["facts_to_verify"]}
    (more,) = filed.say("immigration-status", "ben", {"granted_on": "2020-05-01"})
    assert more["verification"] == "pending"  # still being checked
    other = {"status": "asylee"}
    (changed,) = filed.say("immigration-status", "ben", other, version=more["version"])
    assert (changed["verification"], changed["answers"]["granted_on"]) == ("unverified", None)
    (checking,) = filed.act(changed, "uscis-check")["records"]
    (proved,) = filed.act(checking, "verify", source="fdsh_vlp")["records"]
    assert (proved["verification"], proved["source"]) == ("verified", "fdsh_vlp")


def test_what_is_ruled_out_keeps_the_proof(filed: Worker) -> None:
    """A hearing officer can see what it rested on."""
    ben = filed.ids["ben"]
    found = filed.status.record_disability(
        ben, DisabilityType.DISABLED, DisabilitySource.SSA, PROVED, FILED
    )
    filed.session.commit()
    finding = filed.record("disability-finding")
    assert filed.act(finding, "rule-out", source="fdsh_ssa") == {"records": []}
    assert filed.records("disability-finding") == []
    filed.session.expire_all()
    *_, believed, closing = filed.status.disability.history(found.fact_id)
    assert believed.recorded_period.upper is not None
    assert closing.recorded_period.isempty
    assert (closing.source, closing.reported_on) == ("fdsh_ssa", date(2026, 11, 20))
    assert closing.change_reason == f"ruled out by fdsh_ssa on {LATER}"
    assert closing.person_id == ben
    filed.session.commit()


# -- Social Security numbers -------------------------------------------------------------------


def test_a_number_is_stored_by_the_identity_service_and_never_shown(
    filed: Worker, capsys: pytest.CaptureFixture[str]
) -> None:
    ben, number = filed.ids["ben"], filed.home["people"][1]["ssn"]
    (record,) = filed.say("ssn", "ben", {"number": number})
    assert record["answers"] == {"on_file": True, "status": None}
    (row,) = filed.people.identifiers.as_of(FILED, person_id=ben, id_type=IdentifierType.SSN)
    assert filed.people.reveal_identifier(row).replace("-", "") == number.replace("-", "")
    filed.session.commit()
    assert filed.say("ssn", "ben", {"number": number}) == [record]  # nothing new
    digits = number.replace("-", "")
    shown = without_ids(json.dumps(filed.on_record()))
    log = capsys.readouterr()
    for private in (number, digits, digits[-4:]):
        assert private not in without_ids(log.out + log.err) and private not in shown


def test_another_number_replaces_one_on_record(filed: Worker) -> None:
    first, second = (p["ssn"] for p in filed.home["people"][:2])
    (record,) = filed.say("ssn", "ben", {"number": first})
    stale = filed.refused("ssn", "ben", {"number": second}, status=409)
    assert stale == ("record_changed", ["body", "version"])
    (after,) = filed.say("ssn", "ben", {"number": second}, PROOF, version=record["version"])
    assert (after["record_id"], after["verification"]) == (record["record_id"], "verified")
    (row,) = filed.people.identifiers.as_of(FILED, person_id=filed.ids["ben"])
    assert filed.people.reveal_identifier(row).replace("-", "") == second.replace("-", "")
    filed.session.commit()


def test_a_number_takes_the_place_of_the_reason_there_was_none(filed: Worker) -> None:
    filed.say("ssn", "ben", {"status": "applied"}, PROOF)
    filed.say("ssn", "ben", {"number": filed.home["people"][1]["ssn"]})
    assert filed.record("ssn", "ben")["answers"]["on_file"] is True
    error = filed.refused("ssn", "ben", {"status": "refused"})
    assert error == ("answers_conflict", _place("status"))


def test_nothing_of_a_refused_answer_is_kept(
    filed: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not even if it is refused after something was written already."""
    answer = snap_answers.SnapAnswerService.eats_together

    def refuse(service: Any, *about: Any) -> None:
        answer(service, *about)
        raise snap_answers.AnswerError("answers_conflict", ("body", "answers"), "Refused")

    before = filed.on_record()
    monkeypatch.setattr(snap_answers.SnapAnswerService, "eats_together", refuse)
    version = filed.record(EATS, "ben")["version"]
    error = filed.refused(EATS, "ben", {"together": False}, version=version)
    assert error == ("answers_conflict", ["body", "answers"])
    assert filed.on_record() == before
    filed.say(WORK, "ana", {"unfit": True})  # and nothing of it is saved by the next one
    assert filed.records(EATS) == [r for r in before["records"] if r["kind"] == EATS]


def test_a_number_that_is_on_record_for_someone_else(filed: Worker) -> None:
    number = filed.home["people"][0]["ssn"]
    filed.say("ssn", "ana", {"number": number})
    error = filed.refused("ssn", "ben", {"number": number}, status=409)
    assert error == ("ssn_in_use", _place("number"))
    # Each number given is a search; the one refused is about Ben, not whose number it is.
    searches = filed.session.scalars(
        select(AuditEvent).where(AuditEvent.action == AuditAction.SEARCH).order_by(AuditEvent.seq)
    ).all()
    assert [e.subject_person_ids for e in searches] == [[filed.ids["ana"]], [filed.ids["ben"]]]
    filed.session.commit()


def test_a_user_may_give_only_so_many_numbers(
    filed: Worker, mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whether a number is on record is not for guessing (S5): a user may give only so many
    in a window, and once they have, every number is refused alike, on record or not."""
    monkeypatch.setattr(get_settings(), "ssn_answer_limit", 3)
    monkeypatch.setattr(get_settings(), "ssn_answer_window_minutes", 60)
    ana, ben = (p["ssn"] for p in filed.home["people"][:2])
    filed.say("ssn", "ana", {"number": ana})
    assert filed.refused("ssn", "ben", {"number": ana}, status=409)[0] == "ssn_in_use"
    filed.refused("ssn", "ben", {"number": "000-00-0000"})  # not a number: still counted
    filed.say("ssn", "ben", {"status": "applied"})  # no number, nothing compared: not counted

    before = filed.on_record()
    for number in (ana, ben, "900-02-0003"):  # on someone else's record, or on nobody's
        url = f"{URL}/{filed.application}{filed.path('ssn', 'ben')}"
        refused = filed.api.post(
            url, json={"answers": {"number": number}} | SAID, headers=filed.worker
        )
        assert refused.status_code == 429
        assert [(p["type"], p["loc"]) for p in refused.json()["detail"]] == [
            ("too_many_numbers", _place("number"))
        ]
        assert 1 <= int(refused.headers["Retry-After"]) <= 3601
    assert filed.on_record() == before
    events = filed.session.scalars(
        select(AuditEvent.outcome)
        .where(AuditEvent.action == AuditAction.SEARCH)
        .where(AuditEvent.fields.contains(SSN_ANSWERED))
        .order_by(AuditEvent.seq)
    ).all()
    assert events == [Outcome.SUCCESS] * 3 + [Outcome.DENIED] * 3
    filed.session.commit()

    # Someone else may still; and so may this user once the window has passed.
    other = bearer(mint(sub="worker-0002"))
    filed.post(filed.path("ssn", "ben"), {"answers": {"number": ben}} | SAID, **other)

    class Later(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Later":
            return cast(Later, datetime.now(tz) + timedelta(minutes=61))

    monkeypatch.setattr(snap_answers, "datetime", Later)
    filed.say("ssn", "ana", {"number": ana})


def test_one_number_at_a_time_from_each_user(
    filed: Worker, owner_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two numbers from the same user at the same moment are counted one after the other."""
    monkeypatch.setattr(snap_answers, "TRIES", 2)
    lock = func.hashtextextended("ssn-answer:worker-0001", 0)
    owner_session.execute(select(func.pg_advisory_xact_lock(lock)))
    number = filed.home["people"][0]["ssn"]
    error = filed.refused("ssn", "ana", {"number": number}, status=409)
    assert error == ("being_changed", ["path", "application_id"])
    counted = select(func.count()).where(AuditEvent.fields.contains(SSN_ANSWERED))
    assert filed.session.scalar(counted) == 0
    owner_session.rollback()
    filed.say("ssn", "ana", {"number": number})
    assert filed.session.scalar(counted) == 1
    filed.session.commit()


@pytest.mark.parametrize(
    ("answers", "error"),
    [
        ({"number": "000-00-0000"}, ("ssn_invalid", "number")),
        ({"number": "12"}, ("ssn_invalid", "number")),
        ({"number": "000-12-3456", "status": "applied"}, ("answers_conflict", "status")),
        ({}, ("answers_conflict", "status")),
        ({"status": "deemed"}, ("literal_error", "status")),
    ],
)
def test_a_number_that_cannot_be(filed: Worker, answers: Body, error: tuple[str, str]) -> None:
    assert filed.refused("ssn", "ben", answers) == (error[0], _place(error[1]))


# -- disqualifications -------------------------------------------------------------------------


def test_a_match_is_a_lead_until_it_is_verified(filed: Worker) -> None:
    (lead,) = filed.say(MATCH, "ben", {MATCH: ["fleeing_felon"]})
    assert (lead["verification"], lead["reported_on"]) == ("pending", LATER)
    version = {"version": lead["version"]}
    where = _place(MATCH)
    # Nobody is barred by one request, and a match is not taken off on somebody's word.
    both = {MATCH: ["felony_not_in_compliance", "fleeing_felon"]}
    assert filed.refused(MATCH, "ben", both, PROOF, **version) == ("verify_separately", where)
    assert filed.refused(MATCH, "ana", both, PROOF) == ("verify_separately", where)
    assert filed.refused(MATCH, "ben", {MATCH: []}, **version) == ("proof_needed", where)
    stale = filed.refused(MATCH, "ben", {MATCH: []}, PROOF, 409)
    assert stale == ("record_changed", ["body", "version"])
    (more,) = filed.say(MATCH, "ben", both, **version)
    assert (more["verification"], more["answers"]) == ("pending", both)
    (verified,) = filed.act(more, "verify")["records"]
    assert verified["verification"] == "verified"
    # A third one without proof would leave the two in doubt, so it waits.
    three = {MATCH: [*both[MATCH], "work_requirement"]}
    version = {"version": verified["version"]}
    assert filed.refused(MATCH, "ben", three, **version) == ("proof_needed", where)
    (all_three,) = filed.say(MATCH, "ben", three, PROOF, **version)
    assert (len(all_three["answers"][MATCH]), all_three["verification"]) == (3, "verified")
    (none,) = filed.say(MATCH, "ben", {MATCH: []}, PROOF, version=all_three["version"])
    assert (none["answers"], none["verification"], none["source"]) == (
        {MATCH: []},
        "verified",
        "document",
    )


def test_a_contradicted_match_stays_contradicted(filed: Worker) -> None:
    (lead,) = filed.say(MATCH, "ben", {MATCH: ["fleeing_felon"]})
    (doubted,) = filed.act(lead, "contradict", contradicted_by="caseworker")["records"]
    both = {MATCH: ["felony_not_in_compliance", "fleeing_felon"]}
    (still,) = filed.say(MATCH, "ben", both, version=doubted["version"])
    assert (still["verification"], still["contradicted_by"]) == ("discrepant", "caseworker")


def test_a_check_that_found_nothing(filed: Worker) -> None:
    (checked,) = filed.say(MATCH, "ben", {MATCH: []})
    assert checked["answers"] == {MATCH: []}
    assert filed.say(MATCH, "ben", {MATCH: []}) == [checked]


# -- disability --------------------------------------------------------------------------------

BENEFITS = "disability-benefits"


def test_each_disability_benefit_is_a_record(filed: Worker) -> None:
    (none,) = filed.say(BENEFITS, "ben", {"benefit": "none"})
    assert "rule-out" not in none["actions"]
    stale = filed.refused(BENEFITS, "ben", {"benefit": "ssi"}, status=409)
    assert stale == ("record_changed", ["body", "version"])
    (first,) = filed.say(BENEFITS, "ben", {"benefit": "ssi"}, version=none["version"])
    assert first["record_id"] == none["record_id"]  # it took the place of "none"
    (second,) = filed.say(BENEFITS, "ben", {"benefit": "state_supplement"}, PROOF)
    assert len(filed.records(BENEFITS, "ben")) == 2
    assert filed.say(BENEFITS, "ben", {"benefit": "ssi"}) == [first]
    error = filed.refused(BENEFITS, "ben", {"benefit": "none"}, PROOF)
    assert error == ("answers_conflict", _place("benefit"))
    for record in (first, second):
        filed.act(record, "rule-out")
    (none,) = filed.say(BENEFITS, "ben", {"benefit": "none"}, PROOF)
    assert filed.records(BENEFITS, "ben") == [none]


def test_what_someone_says_about_a_disability_is_not_verified(filed: Worker) -> None:
    people = [p | {"disabled": p["ref"] == "ben"} for p in filed.body()["people"]]
    filed.file(people=people)
    said = filed.record("disability-finding", "ben")
    assert (said["answers"], said["actions"]) == ({"determined_by": "self_reported"}, [])


# -- status, school and work -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("request_name", "answers", "error", "field"),
    [
        ("immigration-status", {"prior_status": "refugee"}, "answers_conflict", "prior_status"),
        (
            "immigration-status",
            {"status": "lawful_permanent_resident", "prior_status": "us_citizen"},
            "answers_conflict",
            "prior_status",
        ),
        (
            "immigration-status",
            {"qualifying_quarters": 201},
            "less_than_equal",
            "qualifying_quarters",
        ),
        (
            "immigration-status",
            {"military_connection": False},
            "literal_error",
            "military_connection",
        ),
        ("immigration-status", {"granted_on": "2999-01-01"}, "date_in_future", "granted_on"),
        ("immigration-history", {"groups": []}, "answer_needed", "earlier_statuses"),
        ("student-status", {"work_study": True}, "answer_needed", "enrollment"),
        ("student-status", {"enrollment": "half_time"}, "answer_needed", "level"),
        (
            "student-status",
            {"enrollment": "not_enrolled", "level": "secondary"},
            "answers_conflict",
            "level",
        ),
        ("living-situation", {"place": "home"}, "answer_needed", "arrangement"),
        (WORK, {"weekly_hours": "169"}, "too_many_hours", "weekly_hours"),
        (WORK, {"weekly_hours": "-1"}, "string_pattern_mismatch", "weekly_hours"),
        (WORK, {"unfit": "yes"}, "bool_type", "unfit"),
        (WORK, {"lost_regaining_work": True}, "answer_needed", "extension_months"),
        (WORK, {"treatment_program": True}, "extra_forbidden", "treatment_program"),
        ("birth-date", {"birth_date": "2026-11-05"}, "birth_after_application", "birth_date"),
        ("birth-date", {"birth_date": "1826-11-05"}, "birth_too_early", "birth_date"),
        ("birth-date", {"birth_date": "11/05/1990"}, "date_format", "birth_date"),
        ("home", {"living_arrangement": "private_residence"}, "answer_needed", "address"),
        ("home", {"living_arrangement": "shelter"}, "literal_error", "living_arrangement"),
        (BENEFITS, {"benefit": "other"}, "enum", "benefit"),
    ],
)
def test_answers_that_cannot_be_recorded(
    filed: Worker, request_name: str, answers: Body, error: str, field: str
) -> None:
    assert filed.refused(request_name, "ben", answers) == (error, _place(field))


def test_places_of_errors_in_lists(filed: Worker) -> None:
    months = {"countable_months": ["2026-10-01", "2026-11-04"]}
    error = filed.refused(WORK, "ana", months)
    assert error == ("first_of_month", _place("countable_months", 1))
    error = filed.refused(MATCH, "ana", {MATCH: ["something"]})
    assert error == ("enum", _place(MATCH, 0))
    history = {"qualified_since": "soon", "groups": [], "earlier_statuses": []}
    error = filed.refused("immigration-history", "ana", history)
    assert error == ("date_format", _place("qualified_since"))


def test_a_status_takes_what_belongs_to_it_along(filed: Worker) -> None:
    status = "immigration-status"
    citizen = filed.record(status, "ben")
    resident = {
        "status": "lawful_permanent_resident",
        "prior_status": "refugee",
        "granted_on": "2020-05-01",
        "qualifying_quarters": 12,
        "military_connection": True,
    }
    (record,) = filed.say(status, "ben", resident, PROOF, version=citizen["version"])
    assert record["answers"] == resident
    (record,) = filed.say(status, "ben", {"status": "us_citizen"}, PROOF, version=record["version"])
    assert record["answers"] == resident | {
        "status": "us_citizen",
        "prior_status": None,
        "granted_on": None,
    }


def test_a_status_nobody_has_recorded(filed: Worker) -> None:
    """Not possible through the form, which asks for it."""
    ben = filed.record("immigration-status", "ben")
    filed.status.immigration.retract(uuid.UUID(ben["record_id"]))
    filed.session.commit()
    error = filed.refused("immigration-status", "ben", {"qualifying_quarters": 3})
    assert error == ("answer_needed", _place("status"))
    (record,) = filed.say("immigration-status", "ben", {"status": "refugee"})
    assert record["answers"]["military_connection"] is None  # unknown, and not a "no"


def test_a_household_may_choose_not_to_document_a_status_in_doubt(filed: Worker) -> None:
    """7 CFR 273.4(b)(2): another source contradicts Ben's status, and the household won't show
    proof. The status stays on record, and the decline outweighs it. It can only be ruled out."""
    filed.act(filed.record("immigration-status", "ben"), "contradict")
    (record,) = filed.say("status-declined", "ben", {"declined": True})
    assert (record["kind"], record["answers"]) == ("status-declined", {"declined": True})
    assert record["actions"] == ["rule-out"]
    assert filed.record("immigration-status", "ben")["verification"] == "discrepant"
    filed.act(record, "rule-out")
    assert filed.records("status-declined", "ben") == []


def test_nothing_is_left_to_decline_beside_a_verified_status(filed: Worker) -> None:
    filed.act(filed.record("immigration-status", "ben"), "verify")
    error = filed.refused("status-declined", "ben", {"declined": True})
    assert error == ("answers_conflict", _place("declined"))


def test_a_status_given_after_all_ends_the_choice_not_to_give_it(filed: Worker) -> None:
    ben = filed.record("immigration-status", "ben")
    filed.status.immigration.retract(uuid.UUID(ben["record_id"]))
    filed.session.commit()
    (declined,) = filed.say("status-declined", "ben", {"declined": True})
    filed.say("immigration-status", "ben", {"status": "us_citizen"})
    assert filed.records("status-declined", "ben") == []
    history = filed.api.get(
        f"/v1/snap/applications/{filed.application}/history", headers=filed.worker
    )
    assert history.status_code == 200
    found = [r for r in history.json()["records"] if r["record_id"] == declined["record_id"]]
    assert [r["kind"] for r in found] == ["status-declined"]


def test_leaving_school_clears_its_level(filed: Worker) -> None:
    school = "student-status"
    (record,) = filed.say(school, "ana", {"enrollment": "half_time", "level": "post_secondary"})
    (record,) = filed.say(school, "ana", {"enrollment": "not_enrolled"}, version=record["version"])
    assert (record["answers"]["enrollment"], record["answers"]["level"]) == ("not_enrolled", None)


# -- home and family ---------------------------------------------------------------------------

STREET = {"line1": "12 Example St", "city": "Providence", "state": "RI", "zip5": "02903"}


def test_where_someone_lives(filed: Worker) -> None:
    home = {"living_arrangement": "private_residence", "address": STREET}
    (record,) = filed.say("home", "ana", home)
    stored = {"line1": "12 EXAMPLE ST", "city": "PROVIDENCE", "line2": None}
    assert record["answers"] == home | {"address": STREET | stored}
    same = {"living_arrangement": "private_residence"}  # the address on record stays
    (verified,) = filed.say("home", "ana", same, PROOF)
    assert (verified["answers"], verified["verification"]) == (record["answers"], "verified")
    homeless = {"living_arrangement": "homeless"}
    error = filed.refused("home", "ana", homeless | {"address": STREET})
    assert error == ("answers_conflict", _place("address"))
    (record,) = filed.say("home", "ana", homeless, version=verified["version"])
    assert record["answers"] == homeless | {"address": None}
    blank = STREET | {"line1": "   "}
    error = filed.refused("home", "ana", {"living_arrangement": "homeless", "address": blank})
    assert error == ("string_too_short", _place("address", "line1"))


@pytest.mark.parametrize("kind", ["lives-together", "eats-together"])
def test_who_lives_and_eats_together(filed: Worker, kind: str) -> None:
    ben = filed.record(kind, "ben")
    assert ben["answers"] == {"together": True}
    (apart,) = filed.say(kind, "ben", {"together": False}, version=ben["version"])
    assert (apart["answers"], apart["record_id"]) == ({"together": False}, ben["record_id"])
    assert [r["answers"]["together"] for r in filed.records(kind)].count(True) == 3
    (again,) = filed.say(kind, "ben", {"together": True}, PROOF, version=apart["version"])
    assert again["answers"] == {"together": True}
    assert all(r["answers"]["together"] for r in filed.records(kind))
    assert filed.say(kind, "ben", {"together": True}) == [again]


def test_what_is_said_about_the_applicant_and_the_others(filed: Worker) -> None:
    where = ("answers_conflict", _place("together"))
    assert filed.refused("lives-together", "ana", {"together": False}) == where
    ana = filed.record("eats-together", "ana")
    (alone,) = filed.say("eats-together", "ana", {"together": False}, version=ana["version"])
    assert alone["answers"] == {"together": False}
    assert filed.refused("eats-together", "ana", {"together": True}) == where


def _eats(filed: Worker, ref: str) -> tuple[bool, str, str]:
    record = filed.record(EATS, ref)
    return record["answers"]["together"], record["verification"], record["source"]


def _eat(filed: Worker, ref: str, together: bool, how: Body = SAID) -> Body:
    version = filed.record(EATS, ref)["version"]
    (record,) = filed.say(EATS, ref, {"together": together}, how, version=version)
    return record


def test_proof_that_the_applicant_eats_alone_does_not_prove_the_opposite(filed: Worker) -> None:
    _eat(filed, "ana", False, PROOF)
    _eat(filed, "ben", True)
    assert _eats(filed, "ana") == (True, "unverified", "self_attested")
    _eat(filed, "kim", True, PROOF)  # one proved yes is enough
    assert _eats(filed, "ana") == (True, "verified", "document")
    _eat(filed, "kim", False)
    _eat(filed, "ben", False)
    assert _eats(filed, "ana") == (False, "verified", "document")  # as was proved at first


def test_proof_that_someone_eats_with_the_applicant_does_not_prove_the_opposite(
    filed: Worker,
) -> None:
    filed.act(filed.record(EATS, "ben"), "verify")
    _eat(filed, "ana", False)
    assert _eats(filed, "ben") == (False, "unverified", "self_attested")
    _eat(filed, "ana", False, PROOF)
    assert _eats(filed, "ben") == (False, "verified", "document")


def test_whose_proof_stands_behind_an_answer_that_someone_else_changed(filed: Worker) -> None:
    """Proof of the applicant's "no" never passes for proof of the "yes", not even by name."""
    _eat(filed, "ana", False, PROOF | {"source": "collateral_contact"})
    _eat(filed, "ben", True, PROOF)
    application = filed.session.get_one(Application, uuid.UUID(filed.application))
    found = SnapRecords(filed.session, application, [*filed.ids.values()]).on()
    (ana,) = [r for r in found if (r.kind, r.person_id) == (EATS, filed.ids["ana"])]
    assert ana.proved == {"together": Proof(EvidenceSource.DOCUMENT, date.fromisoformat(LATER))}
    filed.session.commit()


def test_that_nobody_eats_with_the_applicant_takes_proof_about_everyone(filed: Worker) -> None:
    filed.act(filed.record(EATS, "ana"), "verify")
    _eat(filed, "ben", False, PROOF)
    _eat(filed, "kim", False, PROOF)
    assert _eats(filed, "ana") == (True, "verified", "document")  # leo still does
    _eat(filed, "leo", False)
    assert _eats(filed, "ana") == (False, "unverified", "self_attested")
    _eat(filed, "leo", False, PROOF)
    assert _eats(filed, "ana") == (False, "verified", "document")


def test_an_answer_that_someone_else_changed_is_proved_or_contradicted_itself(
    filed: Worker,
) -> None:
    _eat(filed, "ana", False, PROOF)
    seen = filed.record(EATS, "ana")
    ben = _eat(filed, "ben", True)
    stale = filed.record(EATS, "ana") | {"version": seen["version"]}
    assert filed.act(stale, "contradict", 409)["detail"][0]["type"] == "record_changed"
    filed.act(ben, "contradict")
    assert _eats(filed, "ana") == (True, "unverified", "self_attested")
    filed.act(filed.record(EATS, "ana"), "contradict")
    assert _eats(filed, "ana") == (True, "discrepant", "self_attested")
    filed.act(filed.record(EATS, "ana"), "verify")
    assert _eats(filed, "ana") == (True, "verified", "document")
    assert _eats(filed, "ben") == (True, "discrepant", "self_attested")


def test_nobody_has_said_who_eats_together(filed: Worker) -> None:
    body = filed.body()
    filed.file(purchase_and_prepare_together=[["kim", "leo"]], living_together=[["ana", "ben"]])
    assert filed.records("eats-together", "ana") == []
    (ben,) = filed.say("eats-together", "ben", {"together": True})
    assert ben["answers"] == {"together": True}
    assert filed.record("eats-together", "ana")["answers"] == {"together": True}
    assert len(body["people"]) == 4


def _related(worker: Worker) -> set[tuple[str, str, str]]:
    refs = {str(i): ref for ref, i in worker.ids.items()}
    said = [r["answers"] for r in worker.records("relationships")]
    return {(refs[s["a"]], s["kind"], refs[s["b"]]) for s in said}


@pytest.mark.parametrize("turned", [False, True])
def test_how_people_are_related(filed: Worker, turned: bool) -> None:
    """Whichever way round the pair is stored."""
    a, b = ("kim", "ana") if turned else ("ana", "kim")
    ids = {"a": str(filed.ids[a]), "b": str(filed.ids[b])}
    pair = {str(filed.ids["ana"]), str(filed.ids["kim"])}

    def now() -> Body:
        (record,) = [
            r
            for r in filed.records("relationships")
            if {r["answers"]["a"], r["answers"]["b"]} == pair
        ]
        return record

    others = _related(filed) - {("ana", "parent", "kim")}
    stale = filed.refused("relationships", None, ids | {"kind": "none"}, status=409)
    assert stale == ("record_changed", ["body", "version"])
    filed.say("relationships", None, ids | {"kind": "parental_control"}, version=now()["version"])
    assert _related(filed) - others == {(a, "parental_control", b)}
    filed.say("relationships", None, ids | {"kind": "parent"}, PROOF, version=now()["version"])
    assert _related(filed) - others == {(a, "parent", b)}
    assert now()["verification"] == "verified"
    said = filed.refused("relationships", None, ids | {"kind": "none"}, version=now()["version"])
    assert said == ("proof_needed", ["body", "verified"])
    filed.say("relationships", None, ids | {"kind": "spouse"}, PROOF, version=now()["version"])
    assert {kind for _, kind, _ in _related(filed) - others} == {"spouse"}
    filed.say("relationships", None, ids | {"kind": "none"}, PROOF, version=now()["version"])
    assert _related(filed) == others
    filed.say("relationships", None, ids | {"kind": "none"})


def test_a_relationship_nobody_has_mentioned(filed: Worker) -> None:
    filed.file(relationships=[])
    pair = {"a": str(filed.ids["ben"]), "b": str(filed.ids["leo"])}
    assert filed.say("relationships", None, pair | {"kind": "none"}) == []
    (record,) = filed.say("relationships", None, pair | {"kind": "parental_control"})
    assert record["answers"] == pair | {"kind": "parental_control"}
    assert filed.say("relationships", None, pair | {"kind": "parental_control"}) == [record]
    (proved,) = filed.say("relationships", None, pair | {"kind": "parental_control"}, PROOF)
    assert (proved["record_id"], proved["verification"]) == (record["record_id"], "verified")
    same = {"a": pair["a"], "b": pair["a"], "kind": "spouse"}
    assert filed.refused("relationships", None, same) == ("answers_conflict", _place("b"))


def test_a_stepparent_is_a_parent(filed: Worker) -> None:
    filed.file(relationships=[])
    ben, leo = filed.ids["ben"], filed.ids["leo"]
    filed.graph.relate(ben, leo, RelationshipType.STEP_PARENT, REPORTED, FILED)
    filed.session.commit()
    said = {"a": str(ben), "b": str(leo), "kind": "parent"}
    filed.say("relationships", None, said, PROOF)
    pair = [{"from_person_id": a, "to_person_id": b} for a, b in ((ben, leo), (leo, ben))]
    (row,) = [r for p in pair for r in filed.graph.relationships.as_of(FILED, **p)]
    assert RelationshipType.STEP_PARENT in (row.rel_type, INVERSE[row.rel_type])
    assert row.verification_status is VerificationStatus.VERIFIED
    filed.session.commit()


# -- income, bills and resources ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "which", "answers", "error", "field"),
    [
        ("income", {}, {"business_expenses": "1"}, "answers_conflict", "business_expenses"),
        ("income", {}, {"frequency": "hourly"}, "answer_needed", "hours_per_week"),
        ("income", {}, {"hours_per_week": "20"}, "answers_conflict", "hours_per_week"),
        ("income", {}, {"amount": "1.234"}, "string_pattern_mismatch", "amount"),
        (
            "expenses",
            {"type": "rent"},
            {"frequency": "hourly"},
            "hourly_not_supported",
            "frequency",
        ),
        ("resources", {}, {"use": "x"}, "enum", "use"),
        # Savings are never used as a home, and only a vehicle is licensed (#183).
        ("resources", {}, {"use": "home"}, "answers_conflict", "use"),
        ("resources", {}, {"licensed": True}, "answers_conflict", "licensed"),
    ],
)
def test_money_that_cannot_be_recorded(
    filed: Worker, kind: str, which: Body, answers: Body, error: str, field: str
) -> None:
    record = filed.record(kind, **which)
    version = {"version": record["version"]}
    found = filed.refused(kind, record["record_id"], answers, **version)
    assert found == (error, _place(field))


def test_what_goes_with_a_kind_of_income(filed: Worker) -> None:
    wages = filed.record("income")

    def say(**answers: Any) -> Body:
        version = filed.record("income")["version"]
        (record,) = filed.say("income", wages["record_id"], answers, version=version)
        return record["answers"]  # type: ignore[no-any-return]

    hourly = say(frequency="hourly", amount="20", hours_per_week="15")
    assert (hourly["hours_per_week"], hourly["amount"]) == ("15", "20.00")
    assert say(frequency="weekly")["hours_per_week"] is None
    own = say(type="self_employment", business_expenses="40.5")
    assert own["business_expenses"] == "40.50"
    assert say(type="wages")["business_expenses"] is None


def test_whom_a_foster_care_payment_is_for(filed: Worker) -> None:
    """7 CFR 273.9(b)(2)(ii), (c)(15); RICR 1.5.3(A)(24). Who gets it stays who it is about."""
    ben, wages = str(filed.ids["ben"]), filed.record("income")
    error = filed.refused("income", wages["record_id"], {"type": "foster_care"})
    assert error == ("answer_needed", _place("for_person_id"))
    error = filed.refused("income", wages["record_id"], {"for_person_id": ben})
    assert error == ("answers_conflict", _place("for_person_id"))
    own = {"type": "foster_care", "for_person_id": str(filed.ids["ana"])}
    assert filed.refused("income", wages["record_id"], own) == (
        "answers_conflict",
        _place("for_person_id"),
    )
    foster = {"type": "foster_care", "for_person_id": ben}
    (paid,) = filed.say("income", wages["record_id"], foster, version=wages["version"])
    assert (paid["answers"]["type"], paid["answers"]["for_person_id"]) == ("foster_care", ben)
    (again,) = filed.say("income", wages["record_id"], {"amount": "950"}, version=paid["version"])
    assert again["answers"]["for_person_id"] == ben
    (back,) = filed.say("income", wages["record_id"], {"type": "wages"}, version=again["version"])
    assert back["answers"]["for_person_id"] is None


def test_the_pay_of_a_job_stays_pay(filed: Worker) -> None:
    ana = filed.ids["ana"]
    job = filed.money.record_employment(ana, "Synthetic Employer", REPORTED, FILED)
    filed.money.record_income(
        ana,
        IncomeType.TIPS,
        Decimal(50),
        Frequency.WEEKLY,
        REPORTED,
        FILED,
        employment=job,
    )
    filed.session.commit()
    tips = filed.record("income", type="tips")
    version = {"version": tips["version"]}
    error = filed.refused("income", tips["record_id"], {"type": "pension"}, **version)
    assert error == ("answers_conflict", _place("type"))


def test_whose_bill_it_is(filed: Worker) -> None:
    ben = str(filed.ids["ben"])
    care = filed.record("expenses", type="dependent_care")
    (proved,) = filed.act(care, "verify")["records"]
    (record,) = filed.say("expenses", care["record_id"], {"for_person_id": ben})
    assert (record["answers"]["for_person_id"], record["verification"]) == (ben, "verified")
    assert record["without_proof"] == ["for_person_id"]
    (rent,) = filed.say(
        "expenses", care["record_id"], {"type": "water_sewer"}, version=record["version"]
    )
    assert rent["answers"]["for_person_id"] is None
    error = filed.refused("expenses", care["record_id"], {"for_person_id": ben})
    assert error == ("answers_conflict", _place("for_person_id"))
    assert proved["record_id"] == care["record_id"]


def test_a_bill_for_someone_who_is_not_on_the_application(filed: Worker) -> None:
    """Nothing says who it is for, and correcting the bill still works."""
    name, born = (
        NameIn("Synthetic", "Relative"),
        DemographicsIn(date(1950, 1, 1), SexAtBirth.UNKNOWN),
    )
    outsider = filed.people.create_person(REPORTED, FILED, name, born)
    care = filed.record("expenses", type="dependent_care")
    filed.money.expenses.correct(uuid.UUID(care["record_id"]), REPORTED, for_person_id=outsider.id)
    filed.session.commit()
    shown = filed.record("expenses", type="dependent_care")
    assert shown["answers"]["for_person_id"] is None
    assert str(outsider.id) not in json.dumps(filed.on_record())
    (bill,) = filed.say(
        "expenses", care["record_id"], {"type": "water_sewer"}, version=shown["version"]
    )
    assert bill["answers"]["type"] == "water_sewer"
    (row,) = filed.money.expenses.as_of(FILED, fact_id=uuid.UUID(care["record_id"]))
    assert row.for_person_id is None
    filed.session.commit()


def test_proof_of_a_resource_covers_all_of_it(filed: Worker) -> None:
    savings, ana = filed.record("resources"), str(filed.ids["ana"])
    owner = {"person_id": ana, "share": "1", "can_access": True}
    everything = {"value": "812.40", "owed": "0", "owners": [owner]}
    for missing in everything:
        some = {k: v for k, v in everything.items() if k != missing}
        error = filed.refused("resources", savings["record_id"], some, PROOF)
        assert error == ("answer_needed", _place(missing))
    records = filed.say("resources", savings["record_id"], everything, PROOF)
    assert {r["kind"]: r["verification"] for r in records} == {
        "resources": "verified",
        "resource-ownership": "verified",
    }
    (shown,) = [r for r in records if r["kind"] == "resources"]
    assert shown["answers"] == {"type": "savings"} | everything | {
        "owed": "0.00",
        "owners": [owner],
        "use": None,
        "licensed": None,
    }


def test_that_nobody_can_get_at_something_has_to_be_proved_too(filed: Worker) -> None:
    """It is a "no", but the one that keeps the savings from counting."""
    savings, ana = filed.record("resources"), str(filed.ids["ana"])
    owner = {"person_id": ana, "share": "1", "can_access": True}
    everything = {"value": "812.40", "owed": "0", "owners": [owner]}
    filed.say("resources", savings["record_id"], everything, PROOF)
    version = filed.record("resources")["version"]
    locked = {"owners": [owner | {"can_access": False}]}
    filed.say("resources", savings["record_id"], locked, version=version)
    share = filed.record("resource-ownership", "ana")
    assert share["answers"]["can_access"] is False
    assert (share["verification"], share["proved"]) == ("unverified", ["share"])


def test_owners_nobody_has_seen_are_not_overwritten(filed: Worker) -> None:
    """The version of a resource changes with its owners."""
    ana, ben = str(filed.ids["ana"]), str(filed.ids["ben"])
    seen = filed.record("resources")
    half = [{"person_id": p, "share": "0.5", "can_access": True} for p in (ana, ben)]
    filed.say("resources", seen["record_id"], {"owners": half}, version=seen["version"])
    alone = {"owners": [half[0] | {"share": "1"}]}
    stale = filed.refused(
        "resources", seen["record_id"], alone, status=409, version=seen["version"]
    )
    assert stale == ("record_changed", ["body", "version"])
    now = filed.record("resources")
    share = filed.record("resource-ownership", "ben")
    filed.act(share, "contradict")
    assert filed.record("resources")["version"] != now["version"]
    # Whose share another source contradicts is not settled by leaving them out.
    version = {"version": filed.record("resources")["version"]}
    error = filed.refused("resources", seen["record_id"], alone, **version)
    assert error == ("proof_needed", _place("owners"))
    proof = alone | {"value": "812.40", "owed": "0"}
    filed.say("resources", seen["record_id"], proof, PROOF, **version)
    (owner,) = filed.record("resources")["answers"]["owners"]
    assert (owner["person_id"], owner["share"]) == (ana, "1")
    (gone,) = filed.money.ownership.history(uuid.UUID(share["record_id"]))[-1:]
    assert (gone.source, gone.change_reason) == ("document", f"ruled out by document on {LATER}")
    filed.session.commit()


def test_the_share_of_an_owner_changes_only_for_who_has_seen_it(filed: Worker) -> None:
    ana, ben = str(filed.ids["ana"]), str(filed.ids["ben"])
    seen = filed.record("resources")

    def split(of_ana: str, of_ben: str) -> Body:
        shares = ((ana, of_ana), (ben, of_ben))
        return {"owners": [{"person_id": p, "share": s, "can_access": True} for p, s in shares]}

    filed.say("resources", seen["record_id"], split("0.5", "0.5"), version=seen["version"])
    now = filed.record("resources")
    other = split("0.4", "0.6")
    stale = filed.refused(
        "resources", seen["record_id"], other, status=409, version=seen["version"]
    )
    assert stale == ("record_changed", ["body", "version"])
    assert filed.record("resources") == now
    filed.say("resources", seen["record_id"], other, version=now["version"])
    owners = filed.record("resources")["answers"]["owners"]
    assert {o["person_id"]: o["share"] for o in owners} == {ana: "0.4", ben: "0.6"}


def test_owners_that_cannot_be(filed: Worker) -> None:
    ana, ben = str(filed.ids["ana"]), str(filed.ids["ben"])
    savings = filed.record("resources")
    version = {"version": savings["version"]}

    def refused(owners: list[Body]) -> tuple[str, list[Any]]:
        return filed.refused("resources", savings["record_id"], {"owners": owners}, **version)

    one = {"person_id": ana, "share": "0.6", "can_access": True}
    assert refused([one, one]) == ("answers_conflict", _place("owners", 1, "person_id"))
    assert refused([one, one | {"person_id": ben}]) == ("answers_conflict", _place("owners"))
    assert refused([one | {"share": "0"}]) == ("share_range", _place("owners", 0, "share"))
    assert refused([]) == ("proof_needed", _place("owners"))
    # Somebody else's share counts towards the whole, and is never shown.
    born = DemographicsIn(date(1980, 1, 1), SexAtBirth.UNKNOWN)
    name = NameIn("Synthetic", "Owner")
    outsider = filed.people.create_person(REPORTED, FILED, name, born)
    (row,) = filed.money.ownership.as_of(FILED)
    filed.money.ownership.record(
        REPORTED,
        FILED,
        resource_id=row.resource_id,
        person_id=outsider.id,
        ownership_share=Decimal("0.5"),
        can_access=True,
    )
    filed.session.commit()
    assert refused([one]) == ("answers_conflict", _place("owners"))
    assert len(filed.record("resources")["answers"]["owners"]) == 1


# -- audit and logs ----------------------------------------------------------------------------


def _events(worker: Worker, action: AuditAction) -> list[AuditEvent]:
    found = worker.session.scalars(
        select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.seq)
    ).all()
    worker.session.commit()
    return list(found)


def test_recording_and_reading_are_audited_without_values(
    filed: Worker, capsys: pytest.CaptureFixture[str]
) -> None:
    wages = filed.record("income")
    before = {a: len(_events(filed, a)) for a in (AuditAction.CREATE, AuditAction.READ)}
    updates = len(_events(filed, AuditAction.UPDATE))
    capsys.readouterr()
    filed.act(wages, "contradict", contradicted_by="work_number")
    log = capsys.readouterr()
    (written,) = _events(filed, AuditAction.UPDATE)[updates:]
    (shown,) = _events(filed, AuditAction.READ)[before[AuditAction.READ] :]
    for event in (written, shown):
        assert (event.resource_type, event.actor_id) == ("income", "worker-0001")
        assert event.subject_person_ids == [filed.ids["ana"]]
        everything = without_ids(
            str({c.name: getattr(event, c.name) for c in AuditEvent.__table__.columns})
        )
        assert "work_number" not in everything and "3100" not in everything
    assert set(shown.fields or []) >= {"amount", "income_type"}
    assert "work_number" not in log.out + log.err and "3100" not in without_ids(log.out)
    (event,) = [e for e in map(json.loads, log.out.splitlines()) if "snap" in e["event"]]
    assert (event["event"], event["application_id"]) == ("snap_answers_recorded", filed.application)

    reads = len(_events(filed, AuditAction.READ))
    tables = {e.resource_type for e in _events(filed, AuditAction.READ)[reads:]}
    assert tables == set()
    filed.on_record()
    tables = {e.resource_type for e in _events(filed, AuditAction.READ)[reads:]}
    assert {"income", "expense", "immigration_status", "resource_ownership"} <= tables


def test_nothing_is_saved_when_the_disclosure_cannot_be_recorded(
    filed: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = filed.records()

    def refuse(*_: Any, **__: Any) -> None:
        raise RuntimeError("audit log unavailable")

    with monkeypatch.context() as patched:
        patched.setattr("app.services.audit.AuditLog.record_disclosure", refuse)
        with pytest.raises(RuntimeError, match="audit log unavailable"):
            filed.say("household", None, {"farmworker": True})
        with pytest.raises(RuntimeError, match="audit log unavailable"):
            filed.on_record()
    assert filed.records() == before


def test_a_refusal_repeats_nothing_that_was_sent(
    filed: Worker, capsys: pytest.CaptureFixture[str]
) -> None:
    body = {"answers": {"number": "900-12-3456", "note": "Synthetic secret"}} | SAID
    url = f"{URL}/{filed.application}/people/{filed.ids['ben']}/ssn"
    response = filed.api.post(url, json=body, headers=filed.worker)
    assert response.status_code == 422
    log = capsys.readouterr()
    for private in ("900-12", "3456", "Synthetic secret"):
        assert private not in response.text
        assert private not in without_ids(log.out + log.err)


OWN = "race-ethnicity"


def test_the_applicants_race_and_ethnicity_are_added_corrected_and_taken_back(
    filed: Worker,
) -> None:
    """7 CFR 272.6(g). Their word is all there is to it, so nothing waits for proof."""
    (first,) = filed.say(OWN, None, {"race": ["asian"]})
    assert (first["person_id"], first["verification"]) == (None, "not_required")
    assert (first["source"], first["actions"]) == ("self_attested", ["answer"])
    # What nobody has answered yet can be added without having read the record.
    (both,) = filed.say(OWN, None, {"ethnicity": "hispanic_or_latino"})
    assert both["answers"] == {"race": ["asian"], "ethnicity": "hispanic_or_latino"}
    # The same again is not a new version.
    (same,) = filed.say(OWN, None, {"race": ["asian"]})
    assert same["version"] == both["version"]

    changed = {"race": ["asian", "white"]}
    for version in ({}, {"version": first["version"]}):
        found = filed.refused(OWN, None, changed, status=409, **version)
        assert found[0] == "record_changed"
    (now,) = filed.say(OWN, None, changed, version=both["version"])
    assert now["answers"] == {"race": ["asian", "white"], "ethnicity": "hispanic_or_latino"}
    (back,) = filed.say(OWN, None, {"race": None, "ethnicity": None}, version=now["version"])
    assert back["answers"] == {"race": None, "ethnicity": None}
    assert back["record_id"] == first["record_id"]


@pytest.mark.parametrize(
    ("answers", "error"),
    [
        ({}, ("nothing_answered", ["body", "answers"])),
        ({"race": None}, ("nothing_answered", ["body", "answers"])),
        ({"race": []}, ("too_short", ["body", "answers", "race"])),
        ({"race": ["asian", "declined"]}, ("answers_conflict", ["body", "answers", "race"])),
        ({"race": ["asian", "asian"]}, ("answers_conflict", ["body", "answers", "race"])),
        ({"ethnicity": "asian"}, ("literal_error", ["body", "answers", "ethnicity"])),
    ],
)
def test_race_and_ethnicity_that_cannot_be_recorded(
    filed: Worker, answers: Body, error: tuple[str, list[str]]
) -> None:
    assert filed.refused(OWN, None, answers) == error


def test_race_and_ethnicity_touch_no_other_record_and_no_decision(filed: Worker) -> None:
    """A verified date of birth stays verified, and the next decision asks the same."""
    filed.act(filed.record("birth-date", "ana"), "verify")
    before, decided = filed.records(), filed.determine()
    (said,) = filed.say(OWN, None, {"race": ["white"], "ethnicity": "declined"})
    assert [r for r in filed.records() if r["kind"] != OWN] == before
    for action in ("verify", "contradict"):
        problem = filed.act(said, action, status=409)["detail"][0]
        assert problem["type"] == "not_for_this_record"
    again = filed.determine()
    for name in ("outcome", "facts_needed", "facts_to_verify"):
        assert again[name] == decided[name]
