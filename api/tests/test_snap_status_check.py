"""Asking SAVE about the noncitizens on a SNAP application (#43), through the API:
docs/architecture/snap-answers.md#electronic-status-checks."""

import uuid
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource
from app.models.facts import PersonFact
from app.models.status import ImmigrationStatus
from app.services import snap_status_check
from app.services.facts import current_attributes
from app.services.status_data import StatusFound, SyntheticStatusData, get_status_data_client
from tests.snap_answers_helpers import Worker
from tests.test_snap_determinations import URL, Body, Mint, registered, reviewed
from tests.test_ssi_assets import Recorder

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

STATUS = "immigration-status"
REFUGEE = ImmigrationStatus.REFUGEE


class Checker(Worker):
    save: SyntheticStatusData

    def knows(self, ref: str, status: ImmigrationStatus, since: date | None = None) -> None:
        number: str = self.home["people"][list(self.ids).index(ref)]["ssn"]
        self.save.records[number.replace("-", "")] = StatusFound(status, since)

    def check(self) -> Body:
        return self.post("/status-check", {})

    def immigration(self, ref: str = "ben") -> Body:
        return self.record(STATUS, ref)

    def filed(self, status: str = "refugee", *numbers: str) -> "Checker":
        """Ben has this status. Everyone has a number, or only ``numbers``."""
        body = self.body()
        body["people"][1]["citizenship_status"] = status
        self.file(people=body["people"])
        for ref, person in zip(self.ids, self.home["people"], strict=True):
            if ref in (numbers or self.ids):
                self.say("ssn", ref, {"number": person["ssn"]})
        return self


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Iterator[Checker]:
    household = Checker(api, db_session, mint)
    save = get_status_data_client()
    assert isinstance(save, SyntheticStatusData)
    household.save = save
    yield household
    save.records.clear()
    save.asked = 0


def counts(asked: int, confirmed: int, without_ssn: int = 0) -> Body:
    return {"asked": asked, "confirmed": confirmed, "without_ssn": without_ssn}


def checks(session: Session) -> list[PersonFact]:
    found = session.scalars(
        select(PersonFact).where(
            PersonFact.fact_type_code.in_(("snap_status_check", "status_check"))
        )
    )
    return list(found)


def test_a_status_save_confirms_is_verified(worker: Checker, db_session: Session) -> None:
    """With the date it gives. The three citizens aren't asked about."""
    worker.filed()
    assert worker.immigration()["verification"] == "unverified"
    worker.knows("ben", REFUGEE, date(2021, 5, 4))
    assert worker.check() == counts(1, 1)
    assert worker.save.asked == 1
    record = worker.immigration()
    assert (record["verification"], record["source"]) == ("verified", "fdsh_vlp")
    assert record["answers"]["status"] == "refugee"
    assert record["answers"]["granted_on"] == "2021-05-04"
    (check,) = checks(db_session)
    # Never MAGI's ``status_check``, which begins a reasonable opportunity period.
    assert (check.fact_type_code, check.person_id) == ("snap_status_check", worker.ids["ben"])
    assert current_attributes(check)["found"] == "confirmed"
    assert check.source is EvidenceSource.FDSH_VLP
    assert worker.check() == counts(0, 0)  # it is verified already


def test_without_a_date_the_one_said_stays(worker: Checker) -> None:
    """It was confirmed without its date, so only the status is proved."""
    worker.filed()
    worker.say(STATUS, "ben", {"granted_on": "2020-01-02"})
    worker.knows("ben", REFUGEE)
    assert worker.check() == counts(1, 1)
    record = worker.immigration()
    assert record["answers"]["granted_on"] == "2020-01-02"
    assert (record["verification"], record["proved"]) == ("unverified", ["status"])


@pytest.mark.parametrize(
    ("found", "result"),
    [
        (ImmigrationStatus.ASYLEE, "not_confirmed"),
        (ImmigrationStatus.US_CITIZEN, "not_confirmed"),
        (None, "no_record"),
    ],
)
def test_a_status_save_does_not_confirm_is_for_uscis(
    worker: Checker, db_session: Session, found: ImmigrationStatus | None, result: str
) -> None:
    """Nothing changes, and nothing says that Form G-845 was sent: the worker sends and records
    it. While USCIS has it, SAVE isn't asked again."""
    worker.filed()
    before = worker.immigration()
    if found is not None:
        worker.knows("ben", found)
    assert worker.check() == counts(1, 0)
    assert worker.immigration() == before
    (check,) = checks(db_session)
    assert current_attributes(check)["found"] == result
    worker.act(before, "uscis-check")
    assert worker.check() == counts(0, 0)
    assert worker.immigration()["verification"] == "pending"


def test_only_those_who_can_be_asked_about_are(worker: Checker) -> None:
    worker.filed("refugee", "ana")
    worker.knows("ben", REFUGEE)
    assert worker.check() == counts(0, 0, 1)  # no number: documents prove it
    proved = worker.immigration()
    worker.act(proved, "verify")
    assert worker.check() == counts(0, 0)


def test_nobody_is_asked_about_who_chose_not_to_say(worker: Checker) -> None:
    """They take no part, and USCIS isn't contacted about them (273.2(f)(1)(ii)(A))."""
    worker.filed()
    worker.knows("ben", REFUGEE)
    worker.say("status-declined", "ben", {"declined": True})
    assert worker.check() == counts(0, 0)
    assert worker.save.asked == 0


def test_a_contradicted_status_is_settled_by_save(worker: Checker) -> None:
    worker.filed()
    worker.act(worker.immigration(), "contradict")
    worker.knows("ben", REFUGEE)
    assert worker.check() == counts(1, 1)
    assert worker.immigration()["verification"] == "verified"


def test_production_never_asks_the_synthetic_data(
    worker: Checker, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker.filed()
    worker.knows("ben", REFUGEE)
    before = worker.records()
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    (problem,) = worker.post("/status-check", {}, 409)["detail"]
    assert problem["type"] == "refused"
    assert worker.save.asked == 0
    assert worker.records() == before and checks(db_session) == []


def test_an_unknown_application_is_404(worker: Checker) -> None:
    url = f"{URL}/{uuid.uuid4()}/status-check"
    assert worker.api.post(url, headers=worker.worker).status_code == 404


def test_someone_who_joined_later_is_asked_about_from_then(
    worker: Checker, db_session: Session
) -> None:
    worker.filed("us_citizen")
    joined: dict[str, Any] = {
        "given_name": "Robin",
        "family_name": "Sample",
        "birth_date": "1950-02-03",
        "citizenship_status": "refugee",
        "disabled": False,
        "eats_together": True,
        "since": "2026-11-10",
        "reported_on": "2026-11-12",
    }
    robin = worker.post("/joined", joined, 201)["person_id"]
    worker.say("ssn", robin, {"number": "987-41-0193"})
    worker.save.records["987410193"] = StatusFound(REFUGEE, date(2022, 1, 1))
    assert worker.check() == counts(1, 1)
    (check,) = checks(db_session)
    assert check.valid_period.lower == date(2026, 11, 10)


def test_the_log_has_only_the_application(worker: Checker, monkeypatch: pytest.MonkeyPatch) -> None:
    worker.filed()
    logged = Recorder()
    monkeypatch.setattr(snap_status_check, "log", logged)
    worker.check()
    assert logged.events == [("snap_status_checked", {"application_id": worker.application})]
