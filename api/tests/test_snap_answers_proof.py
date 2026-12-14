"""What a record of several answers is worth when only some of them are proved (#124): the table in
docs/architecture/snap-answers.md, case by case, and any order of requests."""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.facts import PersonFact
from app.rules.programs.snap.facts import FACTS
from app.schemas.snap_answers import AnswerIn, RecordKind, WorkStatus
from app.services.evidence import Provenance
from app.services.snap_answers import (
    ASKED_AS,
    NO_PROOF_NEEDED,
    NOTHING_TO_PROVE,
    ONE_FACT,
    AnswerError,
    SnapAnswerService,
)
from app.services.snap_open_facts import REQUESTS
from app.services.snap_records import Record, contradicted
from tests.snap_answers_helpers import PROOF, SAID, Worker
from tests.test_snap_answers_facts import alone
from tests.test_snap_determinations import Body, Mint, registered, reviewed

__all__ = ["registered", "reviewed"]  # the fixtures

CASES = yaml.safe_load((Path(__file__).parent / "snap_proof_cases.yaml").read_text())
WORK = "work-status"


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Worker:
    worker = Worker(api, db_session, mint)
    worker.file()
    return worker


def _send(worker: Worker, step: Body) -> Any:
    """The record afterwards, or the error if the request is refused."""
    kind = step.get("to", WORK)
    about = worker.record("income")["record_id"] if kind == "income" else "ana"
    how = SAID | ({"wait_for_proof": True} if step.get("wait") else {})
    if "proof" in step:
        how = PROOF | {"reported_on": str(step["proof"])}
    if "from" in step:
        how = how | {"changed_on": str(step["from"])}
    if known := worker.records(kind, "ana"):
        how = how | {"version": known[0]["version"]}
    body = {"answers": step["say"]} | how
    url = f"/v1/snap/applications/{worker.application}{worker.path(kind, about)}"
    response = worker.api.post(url, json=body, headers=worker.worker)
    if response.status_code == 409:
        (problem,) = response.json()["detail"]
        return problem["type"]
    assert response.status_code == 200, response.text
    (record,) = response.json()["records"]
    return record


@pytest.mark.db
@pytest.mark.parametrize("case", CASES, ids=[f"{n:02}" for n in range(1, len(CASES) + 1)])
def test_each_case_of_the_table(worker: Worker, case: Body) -> None:
    if {"decide": True} in case["given"]:  # at her age, by herself, the work rules apply
        alone()(worker)
        worker.say("student-status", "ana", {"enrollment": "not_enrolled"})
        worker.say(WORK, "ana", {"pregnant": False}, PROOF)
    last: Any = None
    for step in case["given"]:
        if "decide" in step:
            worker.determine()
        elif "do" in step:
            (last,) = worker.act(last, step["do"])["records"]
        else:
            last = _send(worker, step)
            assert isinstance(last, dict), last
    kind = case["request"].get("to", WORK)
    after = _send(worker, case["request"])
    if case["is"] == "refused":
        assert after == "proof_on_record"
        assert worker.record(kind, "ana") == last
        return
    if case["is"] == "nothing new":
        assert after == last
        return
    extra = {"pregnant"} if {"decide": True} in case["given"] else set()
    after["proved"] = [name for name in after["proved"] if name not in extra]
    assert {name: after[name] for name in case["is"]} == case["is"]
    if "before" in case:
        counts = worker.record(kind, "ana")
        assert {name: counts[name] for name in case["before"]} == case["before"]
    else:
        assert worker.record(kind, "ana")["verification"] == after["verification"]


# -- any order of requests ---------------------------------------------------------------------

DAY = date(2026, 11, 5)
VALUES: dict[str, list[Any]] = {
    "unfit": [None, False, True],
    "weekly_hours": [None, "0", "9", "12"],
    "program_hours": [None, "0", "12"],
    "pregnant": [None, False, True],
}


@dataclass
class OnRecord:
    """A record as the service sees it, and what a careful reader of the requests would say."""

    row: PersonFact | None = None
    answers: Body = field(default_factory=dict)
    shown: dict[str, date] = field(default_factory=dict)  # the proof of each value on record

    @property
    def record(self) -> Record | None:
        return self.row and Record(RecordKind.WORK_STATUS, self.row, uuid.uuid4(), self.answers)

    def keep(self, new: Provenance) -> None:
        self.row = PersonFact(
            id=uuid.uuid4(),
            source=new.source,
            verification_status=new.verification_status,
            reported_by_person_id=new.reported_by_person_id,
            reported_on=new.reported_on,
            change_reason=new.change_reason,
        )


steps = st.lists(
    st.one_of(
        st.just("contradict"),
        st.tuples(
            st.fixed_dictionaries({}, optional={n: st.sampled_from(v) for n, v in VALUES.items()}),
            st.booleans(),
        ),
    ),
    min_size=1,
    max_size=9,
)


@settings(max_examples=400, deadline=None)
@given(steps)
def test_proof_counts_for_what_it_was_given_for_and_is_never_lost(sent: list[Any]) -> None:
    service = object.__new__(SnapAnswerService)
    now = OnRecord()
    doubted = False
    for n, step in enumerate(sent):
        today = DAY + timedelta(days=n)
        if step == "contradict":
            if now.row is not None:
                reason = contradicted(EvidenceSource.SWICA, today)
                said = VerificationStatus.DISCREPANT
                now.keep(Provenance(now.row.source, said, None, now.row.reported_on, reason))
                now.shown, doubted = {}, True
            continue
        answers, verified = step
        body = AnswerIn[WorkStatus](
            answers=WorkStatus(**answers),
            source="document" if verified else "self_attested",
            reported_on=today,
            verified=verified,
            version=now.row.id if now.row else None,
            wait_for_proof=True,
        )
        proved_before = now.record is not None and now.record.accepted
        try:
            new = service._provenance(now.record, body, now.answers, answers)
        except AnswerError as exc:
            assert exc.code == "nothing_answered"
            continue
        now.shown = {
            k: d for k, d in now.shown.items() if answers.get(k, now.answers[k]) == now.answers[k]
        }
        now.answers = {k: None for k in VALUES} | now.answers | answers
        if verified:
            now.shown |= {k: today for k, v in answers.items() if v is not None}
        if new is not None:
            now.keep(new)
        record = now.record
        assert record is not None

        answered = {k for k, v in now.answers.items() if v is not None}
        need = {k for k in answered - {"pregnant"} if now.answers[k] not in (False, "0")}
        doubted = doubted and not answered <= now.shown.keys()
        whole = bool(now.shown) and need <= now.shown.keys() and not doubted
        assert record.accepted is whole
        assert record.discrepant is doubted
        assert {k: p.seen_on for k, p in record.proved.items()}.keys() == now.shown.keys()
        assert record.without_proof == (answered - now.shown.keys() if whole else set())
        if whole:  # it names a proof that was given for something still on record
            assert (record.row.source, record.row.reported_on in now.shown.values()) == (
                "document",
                True,
            )
        else:  # each with the day that its proof was seen
            assert {k: p.seen_on for k, p in record.proved.items()} == now.shown
            if not doubted and not (verified and proved_before):  # proof of nothing that is left
                assert record.row.source == "self_attested"


# -- the names -------------------------------------------------------------------------------


def test_answers_that_need_proof_are_asked_for_by_a_name_that_exists() -> None:
    """Or a report would be refused although the decision asked for it."""
    for kind in (RecordKind.WORK_STATUS, RecordKind.IMMIGRATION_STATUS):
        assert kind not in ONE_FACT
    asked = {fact for fact, requests in REQUESTS.items() if RecordKind.WORK_STATUS in requests}
    need = WorkStatus.model_fields.keys() - NO_PROOF_NEEDED[RecordKind.WORK_STATUS]
    assert {ASKED_AS.get(name, name) for name in need} <= asked
    assert set(ASKED_AS.values()) <= set(FACTS)
    assert None in NOTHING_TO_PROVE
