"""Asking wage data and SSA about the people on a SNAP application (#43), through the API:
docs/architecture/snap-answers.md#electronic-income-checks. What the rule does with wages that
only wage data found is in api/golden/snap/eligibility.yaml."""

import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Environment, get_settings
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.facts import PersonFact
from app.services import snap_income_check
from app.services.benefit_data import (
    BenefitsFound,
    SyntheticBenefitData,
    get_benefit_data_client,
)
from app.services.facts import current_attributes
from app.services.income_data import (
    DataSource,
    IncomeFound,
    SyntheticIncomeData,
    get_income_data_client,
)
from app.services.state_benefit_data import (
    StateBenefitDataRefusedError,
    StateBenefitsFound,
    SyntheticStateBenefitData,
    get_state_benefit_data_client,
)
from tests.auth_helpers import bearer
from tests.snap_answers_helpers import PROOF, Worker
from tests.test_snap_determinations import URL, Body, Mint, registered, reviewed
from tests.test_ssi_assets import Recorder

__all__ = ["registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


class Checker(Worker):
    """The household of ``Family``, and what the synthetic sources know about it."""

    ssa: SyntheticBenefitData
    state: SyntheticStateBenefitData
    wages: SyntheticIncomeData

    def digits(self, ref: str) -> str:
        number: str = self.home["people"][list(self.ids).index(ref)]["ssn"]
        return number.replace("-", "")

    def paid(self, ref: str, social_security: str = "0", ssi: str = "0") -> None:
        found = BenefitsFound(Decimal(social_security), Decimal(ssi))
        self.ssa.records[self.digits(ref)] = found

    def paid_by_state(self, ref: str, unemployment: str = "0", tanf: str = "0") -> None:
        found = StateBenefitsFound(Decimal(unemployment), Decimal(tanf))
        self.state.records[self.digits(ref)] = found

    def earned(self, ref: str, amount: str, source: DataSource = "swica") -> None:
        self.wages.records[self.digits(ref)] = IncomeFound(Decimal(amount), source)

    def check(self) -> Body:
        return self.post("/income-check", {})

    def income(self, ref: str, **answers: Any) -> Body:
        return self.record("income", ref, **answers)


@pytest.fixture
def worker(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Iterator[Checker]:
    household = Checker(api, db_session, mint)
    ssa, wages = get_benefit_data_client(), get_income_data_client()
    assert isinstance(ssa, SyntheticBenefitData) and isinstance(wages, SyntheticIncomeData)
    state = get_state_benefit_data_client()
    assert isinstance(state, SyntheticStateBenefitData)
    household.ssa, household.wages, household.state = ssa, wages, state
    yield household
    for client in (ssa, wages, state):
        client.records.clear()
        client.asked = 0


def said(ref: str, kind: str, amount: str, frequency: str = "monthly") -> Body:
    return {"person": ref, "type": kind, "amount": amount, "frequency": frequency}


def filed(worker: Checker, *income: Body) -> Checker:
    """On an application with this income, with everyone's number and the rest answered."""
    worker.file(income=list(income))
    worker.answer_everything()
    for ref in ("ana", "ben"):
        worker.say("student-status", ref, {"enrollment": "not_enrolled"})
    return worker


def status(record: Body) -> tuple[str, str, str | None]:
    return record["verification"], record["source"], record["contradicted_by"]


# -- what SSA pays, verified upon receipt ------------------------------------------------------


def test_what_ssa_pays_proves_what_was_reported(worker: Checker) -> None:
    """To the dollar, which is how SNAP counts income."""
    filed(worker, said("ben", "social_security", "900.00"))
    worker.paid("ben", "900.40")
    assert worker.check() == {"asked": 4, "without_ssn": 0}
    record = worker.income("ben")
    assert status(record) == ("verified", "ssa_sves", None)
    assert record["answers"]["amount"] == "900.00"
    shown = worker.determine()
    assert "income" not in {f["fact"] for f in shown["facts_to_verify"]}


def test_what_ssa_pays_corrects_what_was_reported(worker: Checker) -> None:
    filed(worker, said("ben", "ssi", "200.00", "weekly"))
    worker.paid("ben", ssi="914.00")
    worker.check()
    record = worker.income("ben")
    assert status(record) == ("verified", "ssa_sves", None)
    assert (record["answers"]["amount"], record["answers"]["frequency"]) == ("914.00", "monthly")


def test_what_ssa_pays_is_added_if_nobody_reported_it(worker: Checker) -> None:
    filed(worker)
    worker.paid("ana", "1200.00", "50.00")
    worker.check()
    pension = worker.income("ana", type="social_security")
    assert (pension["answers"]["amount"], status(pension)) == (
        "1200.00",
        ("verified", "ssa_sves", None),
    )
    assert worker.income("ana", type="ssi")["answers"]["amount"] == "50.00"
    assert len(worker.records("income")) == 2  # and nothing for the others
    worker.check()  # asking again adds nothing
    assert len(worker.records("income")) == 2


def test_ssa_without_a_payment_contradicts_what_was_reported(worker: Checker) -> None:
    """It may have another number for him, so the household can settle it."""
    filed(worker, said("ben", "social_security", "900.00"))
    worker.check()
    record = worker.income("ben")
    assert status(record) == ("discrepant", "self_attested", "ssa_sves")
    assert record["answers"]["amount"] == "900.00"
    assert ("income", "ben") in worker.needed(worker.determine(), "facts_to_verify")


def test_two_benefits_that_do_not_add_up_are_contradicted(worker: Checker) -> None:
    """SSA says what it pays in all, so nobody can tell which of the two is wrong."""
    two = [said("ben", "social_security", amount) for amount in ("600.00", "300.00")]
    filed(worker, *two)
    worker.paid("ben", "1000.00")
    worker.check()
    records = worker.records("income", "ben")
    assert {status(r) for r in records} == {("discrepant", "self_attested", "ssa_sves")}
    assert {r["answers"]["amount"] for r in records} == {"600.00", "300.00"}


def test_two_benefits_that_add_up_are_proved(worker: Checker) -> None:
    two = [said("ben", "social_security", amount) for amount in ("600.00", "300.00")]
    filed(worker, *two)
    worker.paid("ben", "900.00")
    worker.check()
    assert {status(r) for r in worker.records("income", "ben")} == {("verified", "ssa_sves", None)}


def test_documents_that_say_otherwise_are_for_the_worker_to_settle(worker: Checker) -> None:
    """Then what SSA says is in question (273.2(f)(9)(iii)). Once settled, it stays settled."""
    filed(worker, said("ben", "social_security", "900.00"))
    worker.act(worker.income("ben"), "verify")
    worker.paid("ben", "1000.00")
    worker.check()
    doubted = worker.income("ben")
    assert status(doubted) == ("discrepant", "document", "ssa_sves")
    worker.check()  # it is open already
    assert worker.income("ben")["version"] == doubted["version"]
    worker.act(doubted, "verify")
    worker.check()
    assert status(worker.income("ben")) == ("verified", "document", None)


# -- unemployment insurance and TANF, verified upon receipt too --------------------------------


def test_unemployment_is_compared_by_the_month(worker: Checker) -> None:
    """200 a week is 200 x 4.3333 = 866.66 a month, the 867 that was reported."""
    filed(worker, said("ben", "unemployment", "867.00"))
    worker.paid_by_state("ben", unemployment="200.00")
    worker.check()
    record = worker.income("ben")
    assert status(record) == ("verified", "ui_agency", None)
    assert (record["answers"]["amount"], record["answers"]["frequency"]) == ("867.00", "monthly")


def test_unemployment_is_corrected_to_what_is_paid_a_week(worker: Checker) -> None:
    """The same figure, but paid a week and not a month."""
    filed(worker, said("ben", "unemployment", "200.00"))
    worker.paid_by_state("ben", unemployment="200.00")
    worker.check()
    record = worker.income("ben")
    assert status(record) == ("verified", "ui_agency", None)
    assert (record["answers"]["amount"], record["answers"]["frequency"]) == ("200.00", "weekly")


def test_state_benefits_nobody_reported_are_added(worker: Checker) -> None:
    filed(worker)
    worker.paid_by_state("ana", unemployment="310.00", tanf="554.00")
    worker.check()
    claim, cash = (worker.income("ana", type=kind) for kind in ("unemployment", "tanf"))
    assert (claim["answers"]["amount"], claim["answers"]["frequency"]) == ("310.00", "weekly")
    assert (cash["answers"]["amount"], cash["answers"]["frequency"]) == ("554.00", "monthly")
    assert status(claim) == ("verified", "ui_agency", None)
    assert status(cash) == ("verified", "tanf_agency", None)
    assert {i.type.value for i in worker.read().income if not i.lead} == {"unemployment", "tanf"}
    worker.check()
    assert len(worker.records("income")) == 2


def test_each_agency_contradicts_only_its_own_benefit(worker: Checker) -> None:
    """Neither pays anything, and SSA has nothing to say about either."""
    filed(
        worker,
        said("ben", "unemployment", "200.00", "weekly"),
        said("ana", "tanf", "554.00"),
    )
    worker.check()
    assert status(worker.income("ben")) == ("discrepant", "self_attested", "ui_agency")
    assert status(worker.income("ana")) == ("discrepant", "self_attested", "tanf_agency")


def test_what_each_agency_said_is_kept(worker: Checker, db_session: Session) -> None:
    worker.file(income=[])
    worker.say("ssn", "ben", {"number": worker.home["people"][1]["ssn"]})
    worker.paid_by_state("ben", unemployment="200.00")
    worker.check()
    kept = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == "state_benefit_data")
    ).all()
    says = {row.source: current_attributes(row) for row in kept}
    assert {source: (said["benefit"], said["amount"]) for source, said in says.items()} == {
        EvidenceSource.UI_AGENCY: ("unemployment", "200.00"),
        EvidenceSource.TANF_AGENCY: ("tanf", "0"),
    }


def test_the_synthetic_state_benefit_data_takes_no_real_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = SyntheticStateBenefitData()
    with pytest.raises(StateBenefitDataRefusedError, match="only synthetic") as refused:
        data.benefits("123456789")  # outside the synthetic ranges, as a real one would be
    assert "123" not in str(refused.value)
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    with pytest.raises(StateBenefitDataRefusedError, match="production"):
        data.benefits("900123456")
    assert data.asked == 0


# -- wage data, which is only a lead -----------------------------------------------------------


def test_wages_nobody_reported_wait_for_proof(worker: Checker, db_session: Session) -> None:
    filed(worker, said("ana", "wages", "3100.00"))
    worker.act(worker.income("ana"), "verify")
    worker.settle_proof(worker.determine())
    assert worker.determine()["outcome"] == "pass"
    worker.earned("ben", "2000.00", "work_number")
    worker.earned("ana", "3100.00")
    worker.check()
    lead = worker.income("ben")
    assert status(lead) == ("unverified", "work_number", None)
    assert (lead["answers"]["type"], lead["answers"]["amount"]) == ("wages", "2000.00")
    assert {i.person: i.lead for i in worker.read().income} == {"ana": False, "ben": True}
    waits = worker.determine()
    assert waits["outcome"] == "pending_verification"
    assert worker.needed(waits, "facts_to_verify") == {("income", "ben")}
    worker.check()  # no second one, and no contradiction of itself
    assert worker.income("ben")["version"] == lead["version"]

    # He left that job: a letter shows it, so it counts for nothing and isn't asked about again.
    gone = {"type": "wages", "amount": "0", "frequency": "monthly"}
    worker.say("income", lead["record_id"], gone, PROOF, version=lead["version"])
    worker.check()
    assert status(worker.income("ben")) == ("verified", "document", None)
    assert worker.determine()["outcome"] == "pass"


def test_wage_data_does_not_prove_wages(worker: Checker) -> None:
    filed(worker, said("ana", "wages", "3100.00"))
    worker.earned("ana", "3100.00")
    worker.check()
    assert status(worker.income("ana")) == ("unverified", "self_attested", None)


@pytest.mark.parametrize(
    ("wages", "found", "verification"),
    [
        (said("ana", "wages", "3100.00"), "3100.49", "unverified"),  # the same to the dollar
        (said("ana", "wages", "3100.00"), "2500.00", "unverified"),  # no less than was found
        (said("ana", "wages", "3100.00"), "3101.00", "discrepant"),
        (said("ana", "tips", "100.00", "weekly"), "433.00", "unverified"),  # 100 x 4.3333
        (said("ana", "tips", "100.00", "weekly"), "434.00", "discrepant"),
        (
            said("ana", "wages", "20.00", "hourly") | {"hours_per_week": "10"},
            "867.00",  # 20 x 10 x 4.3333 = 866.66
            "unverified",
        ),
        (
            said("ana", "wages", "20.00", "hourly") | {"hours_per_week": "10"},
            "868.00",
            "discrepant",
        ),
        (said("ana", "wages", "3000.00", "quarterly"), "9000.00", "unverified"),  # can't tell
    ],
)
def test_wages_reported_below_what_was_found(
    worker: Checker, wages: Body, found: str, verification: str
) -> None:
    filed(worker, wages)
    worker.earned("ana", found)
    worker.check()
    assert worker.income("ana")["verification"] == verification


def test_wages_that_documents_prove_are_left_alone(worker: Checker) -> None:
    """Nothing more has to be verified (273.2(f)(9)(iv)): state wage data is months old."""
    filed(worker, said("ana", "wages", "500.00"))
    worker.act(worker.income("ana"), "verify")
    before = worker.income("ana")
    worker.earned("ana", "3000.00")
    worker.check()
    assert worker.income("ana") == before


def test_unproved_wage_data_does_not_take_away_expedited_service(worker: Checker) -> None:
    """She reported nothing, so she is entitled to it whatever wage data says. Without the rule
    5,000 a month would be too much."""
    filed(worker)
    assert worker.determine()["values"]["expedited"] is True
    worker.earned("ana", "5000.00")
    worker.check()
    after = worker.determine()
    assert after["values"]["expedited"] is True
    assert ("income", "ana") in worker.needed(after, "facts_to_verify")


# -- asking ------------------------------------------------------------------------------------


def test_what_each_source_said_is_kept(worker: Checker, db_session: Session) -> None:
    worker.file(income=[])
    worker.say("ssn", "ben", {"number": worker.home["people"][1]["ssn"]})
    worker.paid("ben", "700.00")
    assert worker.check() == {"asked": 1, "without_ssn": 3}
    assert (worker.ssa.asked, worker.wages.asked, worker.state.asked) == (1, 1, 1)
    kept = {
        row.fact_type_code: row
        for row in db_session.scalars(
            select(PersonFact).where(PersonFact.fact_type_code.in_(("income_data", "benefit_data")))
        )
    }
    assert {row.person_id for row in kept.values()} == {worker.ids["ben"]}
    assert {row.verification_status for row in kept.values()} == {VerificationStatus.VERIFIED}
    benefits = current_attributes(kept["benefit_data"])
    assert (benefits["social_security"], benefits["ssi"]) == ("700.00", "0")
    assert kept["benefit_data"].source is EvidenceSource.SSA_SVES
    assert current_attributes(kept["income_data"])["monthly_amount"] == "0"
    assert kept["income_data"].source is EvidenceSource.SWICA


def test_production_never_asks_the_synthetic_data(
    worker: Checker, monkeypatch: pytest.MonkeyPatch
) -> None:
    filed(worker, said("ben", "social_security", "900.00"))
    worker.paid("ben", "1000.00")
    before = worker.records()
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    (problem,) = worker.post("/income-check", {}, 409)["detail"]
    assert problem["type"] == "refused"
    assert worker.ssa.asked == worker.wages.asked == worker.state.asked == 0
    assert worker.records() == before


def test_who_may_ask(worker: Checker, api: TestClient, mint: Mint) -> None:
    worker.file()
    url = f"{URL}/{worker.application}/income-check"
    for role in ("auditor", "assister"):
        headers = bearer(mint(sub="other-0001", roles=(role,)))
        assert api.post(url, headers=headers).status_code == 403
    unknown = f"{URL}/{uuid.uuid4()}/income-check"
    assert api.post(unknown, headers=worker.worker).status_code == 404


def test_the_log_has_only_the_application(worker: Checker, monkeypatch: pytest.MonkeyPatch) -> None:
    filed(worker)
    logged = Recorder()
    monkeypatch.setattr(snap_income_check, "log", logged)
    worker.check()
    assert logged.events == [("snap_income_checked", {"application_id": worker.application})]


def test_someone_who_joined_later_is_asked_about_from_then(
    worker: Checker, db_session: Session
) -> None:
    worker.file(income=[])
    joined = {
        "given_name": "Robin",
        "family_name": "Sample",
        "birth_date": "1950-02-03",
        "citizenship_status": "us_citizen",
        "disabled": False,
        "eats_together": True,
        "since": "2026-11-10",
        "reported_on": "2026-11-12",
    }
    robin = worker.post("/joined", joined, 201)["person_id"]
    worker.say("ssn", robin, {"number": "987-41-0193"})
    worker.ssa.records["987410193"] = BenefitsFound(social_security=Decimal("640.00"))
    assert worker.check() == {"asked": 1, "without_ssn": 4}
    assert worker.records("income") == []  # it says nothing about the day they applied
    later = worker.api.get(
        f"{URL}/{worker.application}/records?on=2026-11-10", headers=worker.worker
    ).json()["records"]
    (found,) = [r for r in later if r["kind"] == "income"]
    assert (found["person_id"], found["valid_from"]) == (robin, "2026-11-10")
    starts = {
        row.valid_period.lower.isoformat()
        for row in db_session.scalars(
            select(PersonFact).where(PersonFact.fact_type_code == "benefit_data")
        )
    }
    assert starts == {"2026-11-10"}


def test_more_wage_data_does_not_contradict_wage_data(worker: Checker) -> None:
    """A lead is no report of the household, so there is nothing to contradict."""
    filed(worker)
    worker.earned("ana", "2000.00")
    worker.check()
    lead = worker.income("ana")
    worker.earned("ana", "2500.00")
    worker.check()
    assert worker.income("ana") == lead


def test_verified_wage_data_is_no_lead_any_more(worker: Checker) -> None:
    """Then it counts like any other income, for expedited service as well."""
    filed(worker)
    worker.earned("ana", "5000.00")
    worker.check()
    proof = {"source": "work_number"}
    worker.act(worker.income("ana"), "verify", **proof)
    assert [i.lead for i in worker.read().income] == [False]
    assert worker.determine()["values"]["expedited"] is False
