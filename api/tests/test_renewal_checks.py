"""Recording that an electronic check was made to renew someone's Medicaid (#365):
docs/architecture/renewal.md#when-a-renewal-is-initiated. How the report counts it is tested in
test_compliance_reports.py."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.temporal import EvidenceSource
from app.models.determinations import EligibilitySegment
from app.models.facts import PersonFact
from app.notices.snap import RHODE_ISLAND
from app.services.asset_data import get_asset_data_client
from app.services.benefit_data import get_benefit_data_client
from app.services.facts import current_attributes
from app.services.income_data import get_income_data_client
from app.services.medicaid_renewals import RenewalReader
from app.services.status_data import get_status_data_client
from tests.db_helpers import verify_all
from tests.test_magi_applications import URL as MAGI
from tests.test_magi_applications import alone
from tests.test_msp_applications import (
    FILED,
    URL,
    _person,
    couple,
    decide,
    file,
    registered,
    reviewed,
    worker,
)
from tests.test_reports import Office
from tests.test_ssi_assets import ANN

pytestmark = pytest.mark.db
__all__ = ["registered", "reviewed", "worker"]  # fixtures, used by name

APPLIED = date(2026, 11, 1)


@pytest.fixture(autouse=True)
def sources() -> Iterator[None]:
    """The synthetic sources, emptied after each test."""
    yield
    for client in (
        get_asset_data_client(),
        get_benefit_data_client(),
        get_income_data_client(),
        get_status_data_client(),
    ):
        client.records.clear()  # type: ignore[attr-defined]
        client.asked = 0  # type: ignore[attr-defined]


def checks(session: Session) -> list[PersonFact]:
    return list(
        session.scalars(select(PersonFact).where(PersonFact.fact_type_code == "renewal_check"))
    )


def ask(
    api: TestClient, worker: dict[str, str], url: str, month: date | None, status: int = 200
) -> Any:
    said = None if month is None else {"month": month.isoformat()}
    response = api.post(url, json=said, headers=worker)
    assert response.status_code == status, response.text
    return response.json()


def granted(session: Session) -> dict[str, date]:
    """The month that renews each person's period."""
    rows = session.scalars(select(EligibilitySegment)).all()
    return {str(s.person_id): s.period.upper for s in rows if s.period.upper is not None}


@pytest.fixture
def covered(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> dict[str, Any]:
    """Ann, with a Social Security number, and Bo, without one, both in an MSP group."""
    said = couple()
    said["people"] = [_person("ann", 0) | {"ssn": ANN}, _person("bo", 1)]
    created = file(api, worker, said)
    verify_all(db_session)
    assert {d["outcome"] for d in decide(api, worker, created["application_id"])} == {"pass"}
    return created


@pytest.mark.parametrize(("what", "data"), [("income-check", "income"), ("asset-check", "assets")])
def test_a_check_for_the_renewal_month_is_recorded_for_each_person_renewed(
    api: TestClient,
    worker: dict[str, str],
    covered: dict[str, Any],
    db_session: Session,
    what: str,
    data: str,
) -> None:
    """Bo couldn't be asked about, but Ann's figures decide his renewal too."""
    application = covered["application_id"]
    [month] = set(granted(db_session).values())
    asked = ask(api, worker, f"{URL}/{application}/{what}", month)
    assert asked == {"asked": 1, "without_ssn": 1}
    found = checks(db_session)
    assert {str(f.person_id) for f in found} == {p["person_id"] for p in covered["people"]}
    today = datetime.now(RHODE_ISLAND).date()
    for fact in found:
        assert fact.source is EvidenceSource.CASEWORKER
        assert current_attributes(fact) == {
            "application_id": application,
            "month": month.isoformat(),
            "data": data,
            "asked_on": today.isoformat(),
        }


def test_a_check_for_any_other_month_begins_no_renewal(
    api: TestClient, worker: dict[str, str], covered: dict[str, Any], db_session: Session
) -> None:
    url = f"{URL}/{covered['application_id']}/income-check"
    ask(api, worker, url, None)  # for the month of application, as when deciding
    ask(api, worker, url, APPLIED)
    ask(api, worker, url, date(2027, 3, 1))  # in the middle of the period
    assert checks(db_session) == []
    refused = ask(api, worker, url, date(2027, 3, 2), status=422)
    assert refused["detail"][0]["type"] == "first_day"


def test_nothing_begins_when_nobody_could_be_asked_about(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    created = file(api, worker, couple())  # neither gave a number
    verify_all(db_session)
    decide(api, worker, created["application_id"])
    [month] = set(granted(db_session).values())
    for what in ("income-check", "asset-check"):
        asked = ask(api, worker, f"{URL}/{created['application_id']}/{what}", month)
        assert asked == {"asked": 0, "without_ssn": 2}
    assert checks(db_session) == []


def test_magi_income_and_status_checks_begin_a_renewal(
    api: TestClient, worker: dict[str, str], reviewed: None, db_session: Session
) -> None:
    filed = api.post(MAGI, json=alone(ssn=ANN), headers=worker)
    assert filed.status_code == 201, filed.text
    url = f"{MAGI}/{filed.json()['application_id']}"
    person = filed.json()["people"][0]["person_id"]
    api.post(f"{url}/income-proof", json={"person_id": person}, headers=worker)
    decided = api.post(f"{url}/determine", headers=worker).json()
    assert decided["determinations"][0]["outcome"] == "pass"
    ask(api, worker, f"{url}/income-check", None)
    ask(api, worker, f"{url}/status-check", None)
    assert checks(db_session) == []
    month = granted(db_session)[person]
    # Income first: the status is asked about while it isn't verified.
    ask(api, worker, f"{url}/income-check", month)
    assert ask(api, worker, f"{url}/status-check", month)["asked"] == 1
    assert [current_attributes(f)["data"] for f in checks(db_session)] == ["income", "status"]


def test_that_the_agency_asked_is_not_something_the_person_sent(
    db_session: Session, registered: None
) -> None:
    """Within the 90 days after a renewal that was not answered (42 CFR 435.916(a)(3)(iii))."""
    office = Office(db_session)
    application = office.file("msp", FILED)
    who, day = application.applicant_person_id, date(2027, 12, 6)
    reader = RenewalReader(db_session)
    office.check(application, day, date(2027, 11, 1))
    assert not reader.recorded_between([who], day, day)
    office.found(who, day)
    assert reader.recorded_between([who], day, day)
