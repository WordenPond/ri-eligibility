"""Who signed what a worker took in (#42): docs/architecture/signed-forms.md.

An application and a renewal form are signed under penalty of perjury, in writing, by telephone or
electronically (42 CFR 435.907(f), 435.916(a)(3)(i)(B); 7 CFR 273.2(c)(7))."""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.facts.types import SIGNED_FORM, SignedFormV1
from app.models.audit import AuditEvent
from app.models.facts import PersonFact
from app.notices.snap import RHODE_ISLAND
from app.schemas.msp_application import MspApplicationIn
from app.services.medicaid_renewals import RenewalReader
from app.services.ssi_applications import content_hash
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_apply_online import by_rep, designation, on_their_own
from tests.test_msp_applications import (
    FILED,
    Mint,
    body,
    decide,
    file,
    registered,
    reviewed,
    worker,
)
from tests.test_representatives import medicaid

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("registered")]
__all__ = ["registered", "reviewed", "worker"]  # fixtures, used by name
Body = dict[str, Any]
Headers = dict[str, str]
RENEWAL = "2027-11-01"  # the period granted from November 2026 ends then


def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def signed(**changes: Any) -> Body:
    said = {"signed_as": "applicant", "name": "Ann Example", "method": "handwritten"}
    return said | {"signed_on": FILED.isoformat()} | changes


def renewal(**changes: Any) -> Body:
    came = today().isoformat()
    return signed(form="renewal", month=RENEWAL, signed_on=came, received_on=came) | changes


def forms(api: TestClient, who: Headers, application: str) -> Body:
    found = api.get(f"/v1/signed-forms/{application}", headers=who)
    assert found.status_code == 200, found.text
    return found.json()  # type: ignore[no-any-return]


def record(api: TestClient, who: Headers, application: str, said: Body, status: int = 201) -> Body:
    response = api.post(f"/v1/signed-forms/{application}", json=said, headers=who)
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def refused(api: TestClient, who: Headers, application: str, said: Body, status: int = 422) -> str:
    [problem] = record(api, who, application, said, status)["detail"]
    return f"{problem['type']} {problem['loc'][-1]}"


def approved(api: TestClient, who: Headers, session: Session) -> str:
    """Ann's coverage, from the month of application until the renewal."""
    application: str = file(api, who, body())["application_id"]
    verify_all(session)
    [decided] = decide(api, who, application)
    assert decided["outcome"] == "pass"
    return application


# -- with the application -----------------------------------------------------------


def test_a_worker_says_who_signed_as_they_enter_it(
    api: TestClient,
    worker: Headers,
    db_session: Session,
) -> None:
    said = body(signed=signed(name="  Ann Example "), submission_key=str(uuid.uuid4()))
    filed = file(api, worker, said)
    retried = api.post("/v1/msp/applications", json=said, headers=worker)
    assert (retried.status_code, retried.json()) == (200, filed)
    shown = forms(api, worker, filed["application_id"])
    [form] = shown["forms"]
    assert shown["online"] is None
    assert form == {
        "id": form["id"],
        "person_id": filed["people"][0]["person_id"],
        "form": "application",
        "month": None,
        "received_on": None,
        "named": None,
        **signed(),
    }
    row = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == SIGNED_FORM)
    ).one()
    assert (row.source.value, row.reported_on) == ("caseworker", today())
    read = db_session.scalars(
        select(AuditEvent).where(AuditEvent.resource_ids.contains([row.id]))
    ).all()
    assert {e.action.value for e in read} >= {"create", "read"}
    assert "Ann Example" not in str([e.fields for e in read])


def test_one_never_said_holds_up_nothing(
    api: TestClient,
    worker: Headers,
    reviewed: None,
    db_session: Session,
) -> None:
    application = approved(api, worker, db_session)
    assert forms(api, worker, application) == {"online": None, "forms": [], "representatives": []}


def test_it_is_filed_the_same_as_before_when_left_out() -> None:
    """A retry sent before the question existed still matches what was filed."""
    said = MspApplicationIn.model_validate(body())
    before = said.model_dump_json(exclude={"submission_key", "signed"})
    assert '"signed"' not in before
    assert content_hash(said) == content_hash(MspApplicationIn.model_validate(body(signed=None)))
    assert content_hash(said) != content_hash(
        MspApplicationIn.model_validate(body(signed=signed()))
    )


def test_one_signature_covers_every_application_of_a_filing(
    api: TestClient,
    worker: Headers,
    db_session: Session,
) -> None:
    said = on_their_own(applying_for=["magi", "msp"]) | {
        "snap": {"purchase_and_prepare_together": [], "expenses": []},
        "signed": signed(signed_as="representative", name="Rowan Example"),
        "representatives": [designation(sign_application=True)],
    }
    filed = api.post("/v1/applications", json=said, headers=worker)
    assert filed.status_code == 201, filed.text
    opened = {a["kind"]: a["application_id"] for a in filed.json()["applications"]}
    shown = {kind: forms(api, worker, a) for kind, a in opened.items()}
    assert len({s["forms"][0]["id"] for s in shown.values()}) == 1
    # Named to sign for Medicaid, and not for SNAP.
    assert {k: s["forms"][0]["named"] for k, s in shown.items()} == {
        "snap": False,
        "magi": True,
        "msp": True,
    }
    assert shown["snap"]["representatives"] == []
    assert shown["magi"]["representatives"] == [{"name": "Rowan Example", "forms": ["application"]}]
    [row] = db_session.scalars(
        select(PersonFact).where(PersonFact.fact_type_code == SIGNED_FORM)
    ).all()
    # Withdrawn once, it is withdrawn for all of them.
    url = f"/v1/signed-forms/{opened['magi']}/{row.fact_id}/retraction"
    assert api.post(url, headers=worker).json()["forms"] == []
    assert forms(api, worker, opened["snap"])["forms"] == []


def test_only_who_the_law_lets_may_sign_for_snap(
    api: TestClient,
    worker: Headers,
) -> None:
    """7 CFR 273.2(c)(7)(iv): an adult member of the household, or its representative."""
    snap = {"snap": {"purchase_and_prepare_together": [], "expenses": []}}
    said = on_their_own(applying_for=["magi"]) | {"signed": signed(signed_as="responsible")}
    response = api.post("/v1/applications", json=said | snap, headers=worker)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "signed", "signed_as"]
    assert api.post("/v1/applications", json=said, headers=worker).status_code == 201
    unsigned = on_their_own(applying_for=["magi"]) | snap
    filed = api.post("/v1/applications", json=unsigned, headers=worker).json()
    [application] = [a["application_id"] for a in filed["applications"] if a["kind"] == "snap"]
    as_said = signed(form="application", signed_as="responsible")
    assert refused(api, worker, application, as_said) == "signer_not_for_snap signed_as"
    assert refused(api, worker, application, renewal()) == "not_a_renewal month"


def test_a_signature_is_not_from_the_future(api: TestClient, worker: Headers) -> None:
    ahead = (today() + timedelta(days=2)).isoformat()
    response = api.post(
        "/v1/msp/applications", json=body(signed=signed(signed_on=ahead)), headers=worker
    )
    [problem] = response.json()["detail"]
    assert (response.status_code, problem["loc"]) == (422, ["body", "signed", "signed_on"])
    assert "Ann Example" not in response.text


def test_what_is_filed_online_has_its_own_signature(
    api: TestClient,
    worker: Headers,
    mint: Mint,
) -> None:
    rep = bearer(mint(sub="rep-0001", roles=["authorized_representative"]))
    said = by_rep(on_their_own(applying_for=["magi"]), designation())
    also = api.post("/v1/me/applications", json=said | {"signed": signed()}, headers=rep)
    assert also.status_code == 422
    filed = api.post("/v1/me/applications", json=said, headers=rep)
    assert filed.status_code == 201, filed.text
    application = filed.json()["applications"][0]["application_id"]
    shown = forms(api, worker, application)
    assert (shown["online"]["signed_as"], shown["online"]["name"]) == (
        "representative",
        "Rowan Example",
    )
    assert shown["forms"] == []
    said = signed(form="application")
    assert refused(api, worker, application, said, 409) == "already_signed form"


# -- afterwards ---------------------------------------------------------------------


def test_an_application_signed_later_is_recorded_once_and_can_be_withdrawn(
    api: TestClient,
    worker: Headers,
) -> None:
    application = file(api, worker, body())["application_id"]
    said = signed(form="application", method="telephone")
    [form] = record(api, worker, application, said)["forms"]
    assert (form["method"], form["signed_as"]) == ("telephone", "applicant")
    assert refused(api, worker, application, said, 409) == "already_signed form"
    url = f"/v1/signed-forms/{application}/{form['id']}/retraction"
    assert api.post(url, headers=worker).json()["forms"] == []
    assert api.post(url, headers=worker).status_code == 404
    assert len(record(api, worker, application, said)["forms"]) == 1
    ahead = (today() + timedelta(days=1)).isoformat()
    assert refused(api, worker, application, said | {"signed_on": ahead}) == "future_date signed_on"
    assert refused(api, worker, application, said | {"month": RENEWAL}) == "only_renewal form"


def test_a_representative_counts_as_named_once_the_designation_is_on_record(
    api: TestClient,
    worker: Headers,
) -> None:
    filed = file(api, worker, body())
    application, ann = filed["application_id"], filed["people"][0]["person_id"]
    by = {"signed_as": "representative", "name": "rowan  EXAMPLE", "signed_on": "2026-11-20"}
    [form] = record(api, worker, application, signed(form="application", **by))["forms"]
    assert form["named"] is False
    named = medicaid(sign_application=True, renewals=True)
    response = api.post(f"/v1/people/{ann}/representatives", json=named, headers=worker)
    assert response.status_code == 201, response.text
    shown = forms(api, worker, application)
    assert shown["forms"][0]["named"] is True
    assert shown["representatives"] == [
        {"name": "Rowan Example", "forms": ["application", "renewal"]}
    ]


# -- renewals -----------------------------------------------------------------------


def test_a_renewal_form_that_came_back_says_who_signed_it(
    api: TestClient,
    worker: Headers,
    reviewed: None,
    db_session: Session,
) -> None:
    application = approved(api, worker, db_session)
    [form] = record(api, worker, application, renewal(method="telephone"))["forms"]
    came = today().isoformat()
    assert (form["form"], form["month"], form["received_on"]) == ("renewal", RENEWAL, came)
    # A form can come again, or in parts.
    assert len(record(api, worker, application, renewal())["forms"]) == 2


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"month": None}, "month_needed month"),
        ({"month": "2027-11-02"}, "month_needed month"),
        ({"month": "2027-10-01"}, "not_a_renewal month"),
        ({"person_id": str(uuid.UUID(int=7))}, "not_a_renewal month"),
        ({"received_on": None}, "received_needed received_on"),
        ({"received_on": "2100-01-01"}, "future_date received_on"),
        ({"received_on": "2026-11-01"}, "received_before_signed received_on"),
    ],
)
def test_a_renewal_form_is_for_a_month_that_renews_and_a_day_it_came(
    api: TestClient,
    worker: Headers,
    reviewed: None,
    db_session: Session,
    changes: Body,
    problem: str,
) -> None:
    application = approved(api, worker, db_session)
    assert refused(api, worker, application, renewal(**changes)) == problem


def test_a_form_that_came_within_the_90_days_can_still_be_decided(
    api: TestClient,
    worker: Headers,
    reviewed: None,
    db_session: Session,
) -> None:
    """42 CFR 435.916(a)(3)(iii). It counts on the day it came, whenever it is entered."""
    application = approved(api, worker, db_session)
    ann = db_session.scalars(select(PersonFact.person_id)).first()
    assert ann is not None
    came = today() - timedelta(days=3)
    reader = RenewalReader(db_session)
    before = reader.recorded_between([ann], came, came)
    said = renewal(signed_on=came.isoformat(), received_on=came.isoformat())
    record(api, worker, application, said)
    db_session.expire_all()
    assert (before, reader.recorded_between([ann], came, came)) == (False, True)


# -- who may ------------------------------------------------------------------------


def test_who_may_read_and_record(api: TestClient, worker: Headers, mint: Mint) -> None:
    application = file(api, worker, body())["application_id"]
    url = f"/v1/signed-forms/{application}"
    for role in ("applicant", "assister", "authorized_representative"):
        who = bearer(mint(sub=f"{role}-0009", roles=[role]))
        assert api.get(url, headers=who).status_code == 403
        assert api.post(url, json=signed(form="application"), headers=who).status_code == 403
    auditor = bearer(mint(sub="auditor-0009", roles=["auditor"]))
    assert api.post(url, json=signed(form="application"), headers=auditor).status_code == 403
    assert api.get(f"/v1/signed-forms/{uuid.uuid4()}", headers=worker).status_code == 404


def test_only_a_renewal_has_a_month_and_a_day_it_came() -> None:
    said = signed(applications=[str(uuid.uuid4())], form="application")
    assert SignedFormV1.model_validate(said).month is None
    for wrong in ({"month": RENEWAL}, {"received_on": "2026-11-20"}, {"form": "renewal"}):
        with pytest.raises(ValidationError):
            SignedFormV1.model_validate(said | wrong)
