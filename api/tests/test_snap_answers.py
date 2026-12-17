"""Recording answers and proof after a SNAP application is filed (#124), through the API as its
own role: docs/architecture/snap-answers.md."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.snap_answers_helpers import PROOF, Worker
from tests.test_snap_determinations import Body, Mint, registered, reviewed

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Worker:
    return Worker(api, db_session, mint)


def _wages(amount: str) -> Body:
    return {"person": "ana", "type": "wages", "amount": amount, "frequency": "monthly"}


# -- from filing to a decision, with nothing but the API ---------------------------------------


def test_an_approval(worker: Worker) -> None:
    """The household of test_an_eligible_household, whose benefit is worked out there."""
    first = worker.file().determine()
    assert first["outcome"] == "unknown"
    asked = {f["fact"]: f for f in first["facts_needed"]}
    assert asked["living_arrangement"]["answer_with"][0] == {
        "request": "home",
        "person_id": str(worker.ids["ana"]),
        "record_id": None,
    }
    worker.answer_everything()
    for ref in ("ana", "ben"):
        worker.say("student-status", ref, {"enrollment": "not_enrolled"})
    second = worker.determine()
    assert (second["outcome"], second["facts_needed"]) == ("pending_verification", [])
    assert worker.eligible() == {}
    worker.settle_proof(second)
    last = worker.determine()
    assert (last["outcome"], last["facts_to_verify"]) == ("pass", [])
    assert Decimal(last["values"]["monthly_allotment"]) == 668
    assert set(worker.eligible()) == set(worker.ids)


def test_a_denial(worker: Worker) -> None:
    worker.file(income=[_wages("9000.00")])
    worker.answer_everything()
    for ref in ("ana", "ben"):
        worker.say("student-status", ref, {"enrollment": "not_enrolled"})
    waits = worker.determine()
    assert waits["outcome"] == "pending_verification"
    assert "income" in {f["fact"] for f in waits["facts_to_verify"]}
    worker.settle_proof(waits)
    last = worker.determine()
    assert (last["outcome"], last["reason_codes"]) == ("fail", ["SNAP-GROSS-OVER", "SNAP-NET-OVER"])
    assert worker.eligible() == {}


def _approved(worker: Worker, wages: str = "3100.00") -> Body:
    worker.file(income=[_wages(wages)])
    worker.answer_everything()
    for ref in ("ana", "ben"):
        worker.say("student-status", ref, {"enrollment": "not_enrolled"})
    worker.settle_proof(worker.determine())
    shown = worker.determine()
    assert shown["outcome"] == "pass"
    return shown


def test_a_disqualification(worker: Worker) -> None:
    """A match is a lead: it holds up the decision, and bars Ben only once it is verified.
    The others are within the limit for three people."""
    before = Decimal(_approved(worker, "2400.00")["values"]["monthly_allotment"])
    nothing_found = worker.record("disqualifications", "ben")
    (match,) = worker.say(
        "disqualifications",
        "ben",
        {"disqualifications": ["fleeing_felon"]},
        PROOF | {"verified": False},
        version=nothing_found["version"],
    )
    assert match["verification"] == "pending"
    waits = worker.determine()
    assert waits["outcome"] == "pending_verification"
    (open_fact,) = waits["facts_to_verify"]
    assert (open_fact["fact"], open_fact["fact_id"]) == ("disqualifications", match["record_id"])
    assert open_fact["record_actions"] == ["verify", "contradict"]

    worker.act(match, "verify")
    # A fleeing felon bars the TANF-funded service every household has (RICR 1.4(G)(1)(a); C19),
    # so the limits on what the household owns apply, and that has to be proved first.
    worker.settle_proof(worker.determine())
    barred = worker.determine()
    assert barred["outcome"] == "pass"
    assert list(barred["values"]["ineligible_members"]) == [str(worker.ids["ben"])]
    assert Decimal(barred["values"]["monthly_allotment"]) < before

    # The records were wrong: with the proof, he takes part again.
    verified = worker.record("disqualifications", "ben")
    worker.say(
        "disqualifications", "ben", {"disqualifications": []}, PROOF, version=verified["version"]
    )
    cleared = worker.determine()
    assert cleared["values"]["ineligible_members"] == {}
    assert Decimal(cleared["values"]["monthly_allotment"]) == before


def test_a_contradicted_fact(worker: Worker) -> None:
    """Wage records disagree. The decision waits, and the proof settles it either way."""
    _approved(worker)
    wages = worker.record("income")
    (doubted,) = worker.act(wages, "contradict")["records"]
    assert doubted["answers"] == wages["answers"]  # what the household said stays
    waits = worker.determine()
    assert waits["outcome"] == "pending_verification"
    (income,) = [f for f in waits["facts_to_verify"] if f["fact"] == "income"]
    assert income["answer_with"][0]["record_id"] == wages["record_id"]
    assert worker.eligible() != {}  # what was decided before stands until it is decided again

    worker.say(
        "income", wages["record_id"], {"amount": "3500.00"}, PROOF, version=doubted["version"]
    )
    still = worker.determine()  # only the amount was proved
    assert still["outcome"] == "pending_verification"
    everything = {"type": "wages", "amount": "3500.00", "frequency": "monthly"}
    version = worker.record("income")["version"]
    worker.say("income", wages["record_id"], everything, PROOF, version=version)
    last = worker.determine()
    assert last["outcome"] == "pass"
    assert Decimal(last["values"]["gross_income"]) == 3500
