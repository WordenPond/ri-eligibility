"""Authorized representatives (#42): recorded, listed and ended through the API as its own
role, with what the law doesn't allow refused, and copies of a person's Medicaid notices.

42 CFR 435.923; 7 CFR 273.2(n); 218-RICR-20-00-1 section 1.2.11.
"""

import logging
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.facts.types import AuthorizedRepresentativeV1
from app.models.determinations import Determination, EligibilitySegment
from app.notices.snap import RHODE_ISLAND
from app.services import medicaid_changes
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_msp_applications import (  # noqa: F401 (fixtures)
    Mint,
    _raise_income,
    body,
    decide,
    file,
    registered,
    reviewed,
    worker,
)

pytestmark = pytest.mark.db

SIGNED = date(2026, 11, 2)
Body = dict[str, Any]


def medicaid(**changes: Any) -> Body:
    """A legal aid paralegal (made up) who gets copies of notices."""
    return {
        "program": "medicaid",
        "name": "Rowan Example",
        "organization": "Synthetic Legal Aid",
        "address": {"line1": "1 Example Way", "city": "Providence", "state": "RI", "zip5": "02903"},
        "basis": "designation",
        "signed_on": SIGNED.isoformat(),
        "notices": True,
        "source": "document",
    } | changes


def snap(**changes: Any) -> Body:
    return {
        "program": "snap",
        "name": "Sky Example",
        "basis": "designation",
        "signed_on": SIGNED.isoformat(),
        "for_application": True,
        "source": "document",
    } | changes


def _applicant(api: TestClient, worker: dict[str, str], db_session: Session) -> uuid.UUID:  # noqa: F811
    application = file(api, worker, body())["application_id"]
    [decided] = decide(api, worker, application)
    row = db_session.get(Determination, uuid.UUID(decided["determination_id"]))
    assert row is not None
    return row.person_id


def _url(person_id: uuid.UUID) -> str:
    return f"/v1/people/{person_id}/representatives"


def test_recorded_listed_and_ended(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    person = _applicant(api, worker, db_session)
    recorded = api.post(_url(person), json=medicaid(), headers=worker)
    assert recorded.status_code == 201, recorded.text
    out = recorded.json()
    assert (out["name"], out["valid_from"], out["valid_to"]) == (
        "Rowan Example",
        "2026-11-02",
        None,
    )
    assert "source" not in out and "disqualified_for_fraud" not in out
    also = api.post(_url(person), json=snap(signed_on="2026-11-03"), headers=worker)
    assert also.status_code == 201, also.text
    listed = api.get(_url(person), headers=worker).json()["representatives"]
    assert [r["program"] for r in listed] == ["medicaid", "snap"]
    ended = api.post(
        f"{_url(person)}/{out['lineage_id']}/end", json={"ended_on": "2026-12-01"}, headers=worker
    )
    assert ended.status_code == 204, ended.text
    listed = api.get(_url(person), headers=worker).json()["representatives"]
    assert listed[0]["valid_to"] == "2026-12-01"
    # Ended on its first day, it was never in force, and isn't listed.
    first_day = api.post(
        f"{_url(person)}/{also.json()['lineage_id']}/end",
        json={"ended_on": "2026-11-03"},
        headers=worker,
    )
    assert first_day.status_code == 204, first_day.text
    assert len(api.get(_url(person), headers=worker).json()["representatives"]) == 1
    # A day it no longer holds, or a designation that isn't this person's, is not found.
    again = api.post(
        f"{_url(person)}/{out['lineage_id']}/end", json={"ended_on": "2026-12-05"}, headers=worker
    )
    assert again.status_code == 404
    other = api.post(
        f"{_url(person)}/{uuid.uuid4()}/end", json={"ended_on": "2026-12-05"}, headers=worker
    )
    assert other.status_code == 404


def test_an_unknown_person(api: TestClient, worker: dict[str, str], registered: None) -> None:  # noqa: F811
    nobody = uuid.uuid4()
    assert api.get(_url(nobody), headers=worker).status_code == 404
    assert api.post(_url(nobody), json=medicaid(), headers=worker).status_code == 404
    end = api.post(
        f"{_url(nobody)}/{uuid.uuid4()}/end", json={"ended_on": "2026-12-01"}, headers=worker
    )
    assert end.status_code == 404


@pytest.mark.parametrize(
    ("said", "code", "field"),
    [
        (
            medicaid(provider_or_staff=True),
            "confidentiality_not_affirmed",
            "confidentiality_affirmed",
        ),
        (snap(agency_employee_or_retailer=True), "written_approval_needed", "written_approval"),
        (
            snap(disqualified_for_fraud=True),
            "representative_disqualified",
            "disqualified_for_fraud",
        ),
        (medicaid(signed_on="2099-01-01"), "future_date", "signed_on"),
    ],
)
def test_what_the_law_does_not_allow_is_refused(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
    said: Body,
    code: str,
    field: str,
) -> None:
    person = _applicant(api, worker, db_session)
    refused = api.post(_url(person), json=said, headers=worker)
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"] == [
        {"type": code, "loc": ["body", field], "msg": refused.json()["detail"][0]["msg"]}
    ]
    assert api.get(_url(person), headers=worker).json()["representatives"] == []


def test_allowed_once_affirmed_or_approved(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    person = _applicant(api, worker, db_session)
    provider = medicaid(provider_or_staff=True, confidentiality_affirmed=True)
    assert api.post(_url(person), json=provider, headers=worker).status_code == 201
    retailer = snap(agency_employee_or_retailer=True, written_approval=True)
    assert api.post(_url(person), json=retailer, headers=worker).status_code == 201


def test_every_reason_at_once() -> None:
    value = AuthorizedRepresentativeV1.model_validate(
        {k: v for k, v in medicaid(provider_or_staff=True).items() if k != "source"}
    )
    found = value.refusals(disqualified=True, today=SIGNED - timedelta(days=1))
    # Disqualification for fraud is a SNAP rule (218-RICR-20-00-1 section 1.2.11(D)(2)).
    assert [code for code, _, _ in found] == ["future_date", "confidentiality_not_affirmed"]
    retailer = AuthorizedRepresentativeV1.model_validate(
        {k: v for k, v in snap(agency_employee_or_retailer=True).items() if k != "source"}
    )
    assert [code for code, _, _ in retailer.refusals(disqualified=True, today=SIGNED)] == [
        "written_approval_needed",
        "representative_disqualified",
    ]


@pytest.mark.parametrize(
    "said",
    [
        {"program": "medicaid"},  # may do nothing
        {"program": "snap", "for_application": False},  # for no purpose
        {"for_benefits": True},  # a SNAP purpose on a Medicaid designation
        {"program": "snap", "renewals": True},  # a Medicaid power on a SNAP one
    ],
)
def test_one_program_and_something_to_do(said: Body) -> None:
    base = medicaid(notices=False) if said.get("program") == "medicaid" else medicaid()
    if said.get("program") == "snap":
        base = snap()
    with pytest.raises(ValidationError):
        AuthorizedRepresentativeV1.model_validate(
            {k: v for k, v in (base | said).items() if k != "source"}
        )


def test_who_gets_notices() -> None:
    def of(said: Body) -> AuthorizedRepresentativeV1:
        return AuthorizedRepresentativeV1.model_validate(
            {k: v for k, v in said.items() if k != "source"}
        )

    assert of(medicaid()).gets_notices
    assert of(medicaid(notices=False, all_matters=True)).gets_notices
    assert not of(medicaid(notices=False, renewals=True)).gets_notices
    assert not of(snap(for_benefits=True)).gets_notices


def test_who_may_record_and_read(
    api: TestClient,
    mint: Mint,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> None:
    person = _applicant(api, worker, db_session)
    auditor = bearer(mint(sub="auditor-0001", roles=["auditor"]))
    assister = bearer(mint(sub="assister-0001", roles=["assister"]))
    assert api.post(_url(person), json=medicaid(), headers=auditor).status_code == 403
    assert api.post(_url(person), json=medicaid(), headers=assister).status_code == 403
    assert api.get(_url(person)).status_code == 401


# -- copies of notices -----------------------------------------------------------------------


def test_a_copy_of_the_notice_and_a_termination_waits_for_it(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """42 CFR 435.923(b)(3): a representative allowed to receive notices gets a copy. A change
    takes effect once the household and every such representative were given it in time."""
    application = file(api, worker, body())["application_id"]
    [pending] = decide(api, worker, application)
    person = db_session.get(Determination, uuid.UUID(pending["determination_id"]))
    assert person is not None
    verify_all(db_session)
    copies = api.post(_url(person.person_id), json=medicaid(), headers=worker).json()
    renewals_only = medicaid(name="Quinn Example", notices=False, renewals=True)
    assert api.post(_url(person.person_id), json=renewals_only, headers=worker).status_code == 201
    [approved] = decide(api, worker, application)
    url = f"/v1/determinations/{approved['determination_id']}/notice"
    notice = api.get(f"{url}?language=en", headers=worker).json()
    assert notice["copies"] == [
        {
            "representative": copies["lineage_id"],
            "name": "Rowan Example",
            "organization": "Synthetic Legal Aid",
        }
    ]
    assert notice["sections"][0]["id"] != "copy"
    copy = api.get(f"{url}?language=es&representative={copies['lineage_id']}", headers=worker)
    assert copy.status_code == 200, copy.text
    shown = copy.json()
    assert shown["addressee"] == "Rowan Example, Synthetic Legal Aid"
    assert shown["sections"][0]["id"] == "copy"
    assert shown["sections"][0]["heading"] == "Una copia para un representante autorizado"
    assert "Rowan Example, Synthetic Legal Aid" in shown["sections"][0]["passages"][0]["text"]
    assert shown["sections"][0]["passages"][0]["sources"][0]["source"] == "42 CFR 435.923(b)(3)"
    nobody = api.get(f"{url}?language=en&representative={uuid.uuid4()}", headers=worker)
    assert nobody.status_code == 409
    assert nobody.json()["detail"][0]["type"] == "not_a_representative"

    _raise_income(db_session, "5000.00")
    [denied] = decide(api, worker, application)
    url = f"/v1/determinations/{denied['determination_id']}/notice"
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)
    mailed = {"language": "en", "method": "by_mail"}

    def slmb_ends() -> date | None:
        [segment] = db_session.scalars(
            select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
        ).all()
        db_session.expire_all()
        return segment.period.upper  # type: ignore[no-any-return]

    household = api.post(f"{url}/given", json=mailed, headers=worker)
    assert household.status_code == 201, household.text
    assert household.json()["representative"] is None
    assert slmb_ends() != far  # the representative's copy is still owed
    # Someone designated after the household's notice was given doesn't hold it up.
    later = medicaid(name="Avery Example", organization=None)
    late = api.post(_url(person.person_id), json=later, headers=worker).json()
    assert [c["name"] for c in api.get(f"{url}?language=en", headers=worker).json()["copies"]] == [
        "Rowan Example"
    ]
    refused = api.post(
        f"{url}/given", json=mailed | {"representative": late["lineage_id"]}, headers=worker
    )
    assert refused.status_code == 409
    given = api.post(
        f"{url}/given", json=mailed | {"representative": copies["lineage_id"]}, headers=worker
    )
    assert given.status_code == 201, given.text
    assert given.json()["representative"] == copies["lineage_id"]
    assert slmb_ends() == far
    # Giving either again changes nothing more.
    assert api.post(f"{url}/given", json=mailed, headers=worker).status_code == 201
    assert slmb_ends() == far
    listed = api.get(f"{url}/given", headers=worker).json()
    assert [d["representative"] for d in listed] == [None, copies["lineage_id"], None]


def test_a_copy_given_first_waits_for_the_household(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = file(api, worker, body())["application_id"]
    [pending] = decide(api, worker, application)
    row = db_session.get(Determination, uuid.UUID(pending["determination_id"]))
    assert row is not None
    verify_all(db_session)
    copies = api.post(_url(row.person_id), json=medicaid(), headers=worker).json()
    decide(api, worker, application)
    _raise_income(db_session, "5000.00")
    [denied] = decide(api, worker, application)
    url = f"/v1/determinations/{denied['determination_id']}/notice"
    today = db_session.scalar(select(func.now())).astimezone(RHODE_ISLAND).date()
    far = today + timedelta(days=30)
    monkeypatch.setattr(medicaid_changes, "month_after", lambda _, far=far: far)
    mailed = {"language": "en", "method": "by_mail"}
    first = api.post(
        f"{url}/given", json=mailed | {"representative": copies["lineage_id"]}, headers=worker
    )
    assert first.status_code == 201, first.text
    segments = lambda: db_session.scalars(  # noqa: E731
        select(EligibilitySegment).where(func.upper_inf(EligibilitySegment.recorded_period))
    ).all()
    assert segments()[0].period.upper != far
    assert api.post(f"{url}/given", json=mailed, headers=worker).status_code == 201
    db_session.expire_all()
    assert segments()[0].period.upper == far


def test_logs_name_no_representative(
    api: TestClient,
    worker: dict[str, str],  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    person = _applicant(api, worker, db_session)
    api.post(_url(person), json=medicaid(), headers=worker)
    api.post(_url(person), json=medicaid(provider_or_staff=True), headers=worker)
    api.get(_url(person), headers=worker)
    for said in ("Rowan", "Synthetic Legal Aid", "Example Way", "02903"):
        assert said not in caplog.text
