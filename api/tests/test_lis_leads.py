"""Taking in SSA's Extra Help leads as Medicare Savings Program applications (#215), and deciding
them as the application form's are. The people are the generated synthetic households
(python -m app.synthetic). Docs: docs/architecture/lis-leads.md.
"""

import json
import re
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import lis_leads as cli
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application
from app.models.determinations import Determination
from app.models.financial import Frequency, Income, IncomeType, ResourceValuation
from app.models.household import LivingGroupMember
from app.models.person import IdentifierType, PersonIdentifier
from app.models.status import MedicarePart
from app.schemas.lis_lead import LisLead
from app.services.evidence import Provenance
from app.services.lis_leads import LeadError, LisLeadService
from app.services.person import PersonService
from app.services.status import StatusEvidence
from tests.test_msp_applications import (  # noqa: F401 (fixtures)
    FIXTURES,
    decide,
    inputs,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db

FILED = date(2026, 9, 10)  # the Extra Help application
RECEIVED = date(2026, 9, 24)  # the day SSA's file came
URL = "/v1/msp/applications"


@pytest.fixture(autouse=True)
def _facts(registered: None) -> None:  # noqa: F811
    """The registered fact types every lead records."""


def _people(household: str) -> list[dict[str, Any]]:
    households = json.loads(FIXTURES.read_text())["households"]
    return next(h for h in households if h["household_ref"] == household)["people"]  # type: ignore[no-any-return]


def _person(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "ssn": p["ssn"],
        "given_name": p["given_name"],
        "family_name": p["family_name"],
        "birth_date": p["date_of_birth"],
    }


def lead(**changes: Any) -> dict[str, Any]:
    """Someone approved for Extra Help, alone, with Social Security and savings."""
    zero = "0.00"
    return {
        "applicant": _person(_people("hh005")[0]),
        "spouse": None,
        "application_date": FILED.isoformat(),
        "subsidy_approved": True,
        "decided_on": "2026-09-20",
        "denial_reasons": [],
        "stopped_at_question_3": False,
        "bank_accounts": "2400.00",
        "investments": zero,
        "cash": "60.00",
        "real_estate": zero,
        "social_security": "1180.00",
        "railroad_retirement": zero,
        "veterans_benefits": zero,
        "pensions_and_annuities": "150.00",
        "other_unearned": zero,
        "wages": zero,
        "spouse_wages": zero,
        "self_employment": zero,
        "spouse_self_employment": zero,
        "self_employment_loss": zero,
        "spouse_self_employment_loss": zero,
    } | changes


def couple(**changes: Any) -> dict[str, Any]:
    return lead(spouse=_person(_people("hh005")[1]), spouse_wages="6000.00", **changes)


def _incomes(decided: dict[str, Any]) -> dict[str, Any]:
    """Each reported income by its kind: inputs are numbered in the order read, which isn't
    fixed (``income_2_pension``)."""
    return {
        found.group(1): value
        for name, value in inputs(decided).items()
        if (found := re.fullmatch(r"income_\d+_([a-z_]+)", name))
    }


def take(session: Session, said: dict[str, Any], received: date = RECEIVED) -> Any:
    done = LisLeadService(session).take_in(LisLead.model_validate(said), received)
    session.commit()
    return done


def _part_a(session: Session, person: uuid.UUID) -> None:
    """Part A, as CMS's data would show it."""
    cms = Provenance(EvidenceSource.CMS_MMA, VerificationStatus.VERIFIED)
    StatusEvidence(session).record_medicare(
        person, MedicarePart.A, cms, date(2017, 6, 1), premium_free=True
    )
    session.commit()


def test_a_lead_is_an_application_filed_on_the_extra_help_date(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    done = take(db_session, lead())
    assert not done.already and done.numbers_on_record == 0
    application = db_session.get(Application, done.application_id)
    assert application is not None and application.application_date == RECEIVED
    shown = api.get(f"{URL}/{done.application_id}", headers=worker).json()
    [person] = shown["people"]
    assert (person["ref"], person["applying"]) == ("applicant", True)
    assert person["given_name"] == _people("hh005")[0]["given_name"]

    # Nothing says whether there is Part A, so the decision asks; the rest is SSA's.
    [decided] = decide(api, worker, str(done.application_id), month="2026-10-01")
    used = inputs(decided)
    assert used["lis_application_date"] == FILED.isoformat()
    assert used["part_a"] is None
    assert decided["outcome"] == "unknown"

    _part_a(db_session, uuid.UUID(person["person_id"]))
    # Nor does SSA say whether they are a citizen: that is asked too, and denies nobody (#43).
    [decided] = decide(api, worker, str(done.application_id), month="2026-10-01")
    assert decided["outcome"] == "unknown"
    assert inputs(decided)["immigration_status"] is None
    told = {"person_id": person["person_id"], "citizenship_status": "us_citizen"}
    url = f"{URL}/{done.application_id}/status-answer"
    assert api.post(url, json=told, headers=worker).status_code == 204
    [decided] = decide(api, worker, str(done.application_id), month="2026-10-01")
    # Reported by SSA, so nothing waits on proof (CMS SMDL #10-003).
    assert decided["outcome"] == "pass"
    assert decided["values"]["msp_group"] == "qmb"
    reported = _incomes(decided)
    assert reported["social_security"] == "1180.00"
    assert reported["pension"] == "150.00"


def test_its_figures_are_ssas_and_counted_as_the_applicants(db_session: Session) -> None:
    done = take(db_session, couple(veterans_benefits="200.00", real_estate="9000.00"))
    application = db_session.get(Application, done.application_id)
    assert application is not None
    applicant = application.applicant_person_id
    income = db_session.scalars(select(Income)).all()
    assert all(
        (i.source, i.verification_status)
        == (EvidenceSource.SSA_LIS_LEAD, VerificationStatus.VERIFIED)
        for i in income
    )
    found = {(i.person_id == applicant, i.income_type, i.amount, i.frequency) for i in income}
    assert found == {
        (True, IncomeType.SOCIAL_SECURITY, Decimal("1180.00"), Frequency.MONTHLY),
        (True, IncomeType.PENSION, Decimal("150.00"), Frequency.MONTHLY),
        (True, IncomeType.VETERANS_BENEFITS, Decimal("200.00"), Frequency.MONTHLY),
        # A spouse's wages are theirs, for a year (SMDL #10-003, Appendix A).
        (False, IncomeType.WAGES, Decimal("6000.00"), Frequency.ANNUALLY),
    }
    values = sorted(v.fair_market_value for v in db_session.scalars(select(ResourceValuation)))
    assert values == [Decimal("60.00"), Decimal("2400.00"), Decimal("9000.00")]
    # The spouse lives with the applicant and doesn't apply.
    assert db_session.scalar(select(func.count()).select_from(LivingGroupMember)) == 2


def test_a_spouse_at_home_is_listed_and_not_decided(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    done = take(db_session, couple())
    shown = api.get(f"{URL}/{done.application_id}", headers=worker).json()
    assert [(p["ref"], p["applying"]) for p in shown["people"]] == [
        ("applicant", True),
        ("spouse", False),
    ]
    applicant = shown["people"][0]["person_id"]
    _part_a(db_session, uuid.UUID(applicant))
    [decided] = decide(api, worker, str(done.application_id), month="2026-10-01")
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None and str(row.person_id) == applicant
    wages = [v for kind, v in _incomes(decided).items() if kind == "wages"]
    assert wages == ["6000.00"]


@pytest.mark.parametrize(
    "said",
    [
        {"stopped_at_question_3": True},
        {"subsidy_approved": False, "denial_reasons": ["FTC"]},
    ],
    ids=["question 3", "failure to cooperate"],
)
def test_without_its_figures_nothing_is_decided_on_none(
    said: dict[str, Any],
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    done = take(db_session, lead(**said))
    assert db_session.scalar(select(func.count()).select_from(Income)) == 0
    assert db_session.scalar(select(func.count()).select_from(ResourceValuation)) == 0
    [decided] = decide(api, worker, str(done.application_id), month="2026-10-01")
    assert decided["outcome"] == "unknown"
    assert inputs(decided)["income_and_resources_reported"] is None


def test_ssa_finding_no_medicare_is_no_part_a(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    done = take(db_session, lead(subsidy_approved=False, denial_reasons=["NAB"]))
    [decided] = decide(api, worker, str(done.application_id), month="2026-10-01")
    assert inputs(decided)["part_a"] is False


def test_the_same_lead_sent_again_is_the_same_application(db_session: Session) -> None:
    first = take(db_session, lead())
    again = take(db_session, lead(), date(2026, 9, 25))
    assert (again.already, again.application_id) == (True, first.application_id)
    assert db_session.scalar(select(func.count()).select_from(Application)) == 1
    with pytest.raises(LeadError) as changed:
        take(db_session, lead(cash="61.00"))
    assert changed.value.code == "lead_changed"
    # Decided again by SSA, it is another application for the same Extra Help filing.
    other = take(db_session, lead(decided_on="2026-10-02"), date(2026, 10, 5))
    assert not other.already and other.application_id != first.application_id


def test_a_number_already_on_record_is_left_for_a_worker(db_session: Session) -> None:
    first = take(db_session, lead())
    other = take(db_session, lead(decided_on="2026-10-02"), date(2026, 10, 5))
    assert (first.numbers_on_record, other.numbers_on_record) == (0, 1)
    rows = db_session.scalars(
        select(PersonIdentifier).where(PersonIdentifier.id_type == IdentifierType.SSN)
    ).all()
    owner = db_session.get(Application, first.application_id)
    assert owner is not None and [r.person_id for r in rows] == [owner.applicant_person_id]
    assert PersonService(db_session).is_value(rows[0], _people("hh005")[0]["ssn"])


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"decided_on": "2026-09-01"}, "decided_before_filed"),
        ({"subsidy_approved": False}, "answers_conflict"),
        ({"denial_reasons": ["INC"]}, "answers_conflict"),
        ({"subsidy_approved": False, "denial_reasons": ["INC", "INC"]}, "duplicate"),
        ({"spouse_wages": "10.00"}, "no_spouse"),
        (
            {"applicant": _person(_people("hh005")[0]) | {"birth_date": "2027-01-01"}},
            "birth_after_application",
        ),
        ({"spouse": _person(_people("hh005")[0])}, "same_person"),
        ({"phone": "4015550100"}, "extra_forbidden"),
    ],
)
def test_a_lead_that_contradicts_itself_is_refused(changes: dict[str, Any], code: str) -> None:
    with pytest.raises(ValidationError) as refused:
        LisLead.model_validate(lead(**changes))
    assert code in {e["type"] for e in refused.value.errors()}
    assert _people("hh005")[0]["ssn"] not in str(refused.value)


def test_a_lead_is_refused_before_anything_is_recorded(db_session: Session) -> None:
    service = LisLeadService(db_session)
    with pytest.raises(LeadError) as early:
        service.take_in(LisLead.model_validate(lead()), date(2026, 9, 1))
    assert early.value.code == "received_before_filed"
    bad = lead(applicant=_person(_people("hh005")[0]) | {"ssn": "12"})
    with pytest.raises(LeadError) as invalid:
        service.take_in(LisLead.model_validate(bad), RECEIVED)
    assert invalid.value.code == "ssn_invalid"
    assert db_session.scalar(select(func.count()).select_from(Application)) == 0


@pytest.mark.parametrize("argv", [[], ["take-in"], ["load", "f"], ["take-in", "f", "May", "x"]])
def test_the_command_explains_how_to_use_it(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == 2
    assert "usage: python -m app.lis_leads take-in" in capsys.readouterr().err


def test_the_command_counts_and_names_lines_never_people(
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    file = tmp_path / "leads.jsonl"
    lines = [
        json.dumps(lead()),
        json.dumps(lead()),  # sent twice
        "",
        json.dumps(lead(applicant=_person(_people("hh006")[0]), spouse_wages="1.00")),
        "not json",
        json.dumps(lead(applicant=_person(_people("hh006")[1]))),
    ]
    file.write_text("\n".join(lines))
    capsys.readouterr()
    assert cli.main(["take-in", str(file), RECEIVED.isoformat()]) == 1
    out, err = capsys.readouterr()
    assert "September 24, 2026: 2 taken in as applications, 1 taken in before, 2 refused" in out
    assert "line 4: no_spouse at spouse_wages" in out
    assert "line 5: json_invalid" in out
    told = out + err
    for person in (*_people("hh005"), *_people("hh006")):
        for value in (person["given_name"], person["family_name"], person["ssn"]):
            assert value not in told
    assert db_session.scalar(select(func.count()).select_from(Application)) == 2


def test_an_empty_or_missing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["take-in", str(tmp_path / "none.jsonl")]) == 2
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    capsys.readouterr()
    assert cli.main(["take-in", str(empty), RECEIVED.isoformat()]) == 0
    assert "0 taken in as applications" in capsys.readouterr().out


def test_a_lead_taken_in_at_the_same_moment_by_another_run(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = take(db_session, lead())
    service = LisLeadService(db_session)
    found = service.msp._by_key
    calls: list[uuid.UUID] = []

    def not_yet(key: uuid.UUID) -> Application | None:
        # The other run's application isn't seen until recording this one runs into it.
        calls.append(key)
        return None if len(calls) == 1 else found(key)

    monkeypatch.setattr(service.msp, "_by_key", not_yet)
    again = service.take_in(LisLead.model_validate(lead()), RECEIVED)
    assert (again.already, again.application_id) == (True, first.application_id)
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(Application)) == 1


def test_the_command_names_a_lead_refused_for_its_dates(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "leads.jsonl"
    file.write_text(json.dumps(lead()))
    capsys.readouterr()
    assert cli.main(["take-in", str(file), "2026-09-01"]) == 1
    assert "line 1: received_before_filed" in capsys.readouterr().out
    assert db_session.scalar(select(func.count()).select_from(Application)) == 0
