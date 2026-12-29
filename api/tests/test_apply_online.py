"""Applying online (#20, #42): docs/architecture/apply-online.md.

Through the API as its own roles: an applicant files the one application themself, signed; their
sign-in is linked only to someone new; what they save to finish later nobody else sees.
"""

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, RecordScope, acting_as
from app.core.config import get_settings
from app.models.account_link import AccountLink, LinkKind
from app.models.application import ApplicationFiling
from app.models.audit import AuditEvent
from app.models.online_application import ApplicationSignature, OwnApplicationDraft
from app.notices.snap import RHODE_ISLAND
from app.routes import online_applications
from app.routes.online_applications import received_on as really_received_on
from app.schemas.application_drafts import MAX_CONTENT_CHARS
from app.services import online_applications as service
from tests.auth_helpers import bearer
from tests.test_one_application import (  # noqa: F401 (fixtures)
    FILED,
    Body,
    Mint,
    household,
    reviewed,
)
from tests.test_one_application import alone as on_their_own

pytestmark = pytest.mark.db

URL = "/v1/me/applications"
DRAFT = "/v1/me/application-draft"
Headers = dict[str, str]
SIGNED = {
    "name": "Synthetic Parent",
    "attested": True,
    "attestation": "2026-12-22",
    "language": "en",
}
# Synthetic numbers only (area 9xx, group 01-49).
NUMBER = "900-12-3456"
OTHER_NUMBER = "900-13-4567"


@pytest.fixture(autouse=True)
def received(monkeypatch: pytest.MonkeyPatch) -> None:
    """Received on the day the test households are written for."""
    monkeypatch.setattr(online_applications, "received_on", lambda: date.fromisoformat(FILED))


@pytest.fixture
def worker(mint: Mint) -> Headers:
    return bearer(mint(sub="worker-0042"))


@pytest.fixture
def applicant(mint: Mint) -> Headers:
    return bearer(mint(sub="applicant-0001", roles=["applicant"]))


@pytest.fixture
def someone_else(mint: Mint) -> Headers:
    return bearer(mint(sub="applicant-0002", roles=["applicant"]))


def alone() -> Body:
    """Someone on their own, asking for Medicaid by the MAGI method."""
    return on_their_own(applying_for=["magi"])


def online(body: Body, **signature: Any) -> Body:
    """Signed, with a key of its own."""
    return body | {"submission_key": str(uuid.uuid4()), "signature": SIGNED | signature}


def with_number(body: Body, number: str = NUMBER) -> Body:
    """The applicant gave their Social Security number."""
    people = [p | {"ssn": number} if p["ref"] == body["applicant"] else p for p in body["people"]]
    return body | {"people": people}


def apply(api: TestClient, who: Headers, body: Body, status: int = 201) -> Body:
    response = api.post(URL, json=body, headers=who)
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def my_people(api: TestClient, who: Headers) -> set[str]:
    found = api.get("/v1/me/people", headers=who)
    assert found.status_code == 200, found.text
    return {p["person_id"] for p in found.json()["people"]}


def ids(filed: Body) -> dict[str, str]:
    return {p["ref"]: p["person_id"] for p in filed["people"]}


# -- filing -------------------------------------------------------------------------


def test_an_applicant_files_signed_and_follows_it(
    api: TestClient,
    applicant: Headers,
    worker: Headers,
    db_session: Session,
) -> None:
    body = online(with_number(household()), name="  Synthetic Parent ", language="es")
    filed = apply(api, applicant, body | {"application_date": "2026-10-01"})
    assert filed["linked"] is True
    assert {a["kind"] for a in filed["applications"]} == {"snap", "magi", "ead", "msp"}
    people = ids(filed)

    # Filed on the day received, whatever the form said.
    filing = db_session.get_one(ApplicationFiling, uuid.UUID(filed["filing_id"]))
    assert filing.application_date.isoformat() == FILED
    assert filing.created_by == "applicant-0001"
    signed = db_session.get_one(ApplicationSignature, filing.id)
    assert (signed.signed_name, signed.attestation, signed.language) == (
        "Synthetic Parent",
        "2026-12-22",
        "es",
    )
    assert (str(signed.person_id), signed.signed_by) == (people["parent"], "applicant-0001")

    # A worker sees how it was signed.
    read = api.get(f"/v1/applications/{filed['filing_id']}", headers=worker).json()
    assert read["application_date"] == FILED
    assert read["signature"] | {"signed_at": None} == {
        "signed_as": "applicant",
        "name": "Synthetic Parent",
        "attestation": "2026-12-22",
        "language": "es",
        "signed_at": None,
    }
    # The applicant is linked as themself, and sees everyone on what they filed.
    assert my_people(api, applicant) == {people["parent"]}
    for person in people.values():
        assert api.get(f"/v1/me/people/{person}", headers=applicant).status_code == 200
    # A filing by a worker has no signature.
    by_worker = api.post("/v1/applications", json=alone(), headers=worker).json()
    assert (
        api.get(f"/v1/applications/{by_worker['filing_id']}", headers=worker).json()["signature"]
        is None
    )


def test_what_was_filed_and_signed_is_audited(
    api: TestClient, applicant: Headers, db_session: Session
) -> None:
    apply(api, applicant, online(with_number(alone())))
    events = {
        (e.action.value, e.resource_type)
        for e in db_session.scalars(
            select(AuditEvent).where(AuditEvent.actor_id == "applicant-0001")
        )
    }
    assert {
        ("create", "application_signature"),
        ("create", "account_link"),
        ("read", "application_signature"),
        ("create", "application_filing"),
    } <= events


def test_someone_already_on_record_is_not_linked(
    api: TestClient,
    applicant: Headers,
    worker: Headers,
    db_session: Session,
) -> None:
    on_record = api.post("/v1/applications", json=with_number(alone()), headers=worker).json()
    filed = apply(api, applicant, online(with_number(alone())))
    assert filed["linked"] is False
    assert my_people(api, applicant) == set()
    assert db_session.scalars(select(AccountLink)).all() == []
    # They see what they filed, never whom the number belongs to.
    assert api.get(f"/v1/me/people/{ids(filed)['parent']}", headers=applicant).status_code == 200
    theirs = ids(on_record)["parent"]
    assert api.get(f"/v1/me/people/{theirs}", headers=applicant).status_code == 404


def test_without_a_number_nobody_is_linked(api: TestClient, applicant: Headers) -> None:
    assert apply(api, applicant, online(alone()))["linked"] is False
    assert my_people(api, applicant) == set()


def test_a_sign_in_is_linked_to_one_person_only(
    api: TestClient, applicant: Headers, db_session: Session
) -> None:
    first = apply(api, applicant, online(with_number(alone())))
    second = apply(api, applicant, online(with_number(alone(), OTHER_NUMBER)))
    assert (first["linked"], second["linked"]) == (True, False)
    assert my_people(api, applicant) == {ids(first)["parent"]}
    links = db_session.scalars(select(AccountLink)).all()
    assert [(link.kind, link.subject) for link in links] == [(LinkKind.SELF, "applicant-0001")]


def test_a_retry_returns_the_same_filing(
    api: TestClient, applicant: Headers, db_session: Session
) -> None:
    body = online(with_number(alone()))
    first = apply(api, applicant, body)
    again = apply(api, applicant, body, status=200)
    assert again == first
    assert len(db_session.scalars(select(ApplicationSignature)).all()) == 1
    changed = body | {"people": [body["people"][0] | {"given_name": "Other"}]}
    assert api.post(URL, json=changed, headers=applicant).status_code == 409


@pytest.mark.parametrize(
    ("signature", "error"),
    [
        ({"name": "   "}, "signature_needed"),
        ({"name": ""}, "string_too_short"),
        ({"attested": False}, "literal_error"),
        ({"attestation": "2020-01-01"}, "literal_error"),
        ({"language": "fr"}, "enum"),
    ],
)
def test_it_has_to_be_signed(
    api: TestClient, applicant: Headers, signature: Body, error: str
) -> None:
    refused = api.post(URL, json=online(alone(), **signature), headers=applicant)
    assert refused.status_code == 422, refused.text
    assert error in {e["type"] for e in refused.json()["detail"]}
    unsigned = online(alone())
    del unsigned["signature"]
    assert api.post(URL, json=unsigned, headers=applicant).status_code == 422
    keyless = online(alone())
    del keyless["submission_key"]
    assert api.post(URL, json=keyless, headers=applicant).status_code == 422


def test_a_sign_in_files_only_so_many_a_day(
    api: TestClient, applicant: Headers, someone_else: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    limited = get_settings().model_copy(update={"online_filings_per_day": 1})
    monkeypatch.setattr(service, "get_settings", lambda: limited)
    body = online(alone())
    apply(api, applicant, body)
    refused = api.post(URL, json=online(alone()), headers=applicant)
    assert refused.status_code == 429
    assert refused.json()["detail"][0]["type"] == "too_many_filings"
    apply(api, applicant, body, status=200)  # a retry is no new filing
    apply(api, someone_else, online(alone()))  # each sign-in its own


def test_only_applicants_and_representatives_file_online(
    api: TestClient, mint: Mint, worker: Headers
) -> None:
    for who in (worker, bearer(mint(sub="assister-0001", roles=["assister"]))):
        assert api.post(URL, json=online(alone()), headers=who).status_code == 403
        assert api.get(DRAFT, headers=who).status_code == 403
        assert api.get("/v1/me/intake-ages", params={"on": FILED}, headers=who).status_code == 403
    assert api.post(URL, json=online(alone())).status_code == 401


def test_the_form_asks_by_the_same_ages(
    api: TestClient,
    applicant: Headers,
    worker: Headers,
) -> None:
    mine = api.get("/v1/me/intake-ages", params={"on": FILED}, headers=applicant)
    theirs = api.get("/v2/snap/intake-ages", params={"on": FILED}, headers=worker)
    assert mine.status_code == 200
    assert mine.json() == theirs.json()


def test_a_link_can_be_added_only_to_someone_one_recorded(
    api: TestClient,
    worker: Headers,
    db_session: Session,
) -> None:
    """Row-level security, beneath the API: a sign-in that isn't staff can't link itself to
    someone else on record."""
    on_record = api.post("/v1/applications", json=alone(), headers=worker).json()
    me = AuditContext(
        "applicant-0009",
        ActorType.USER,
        Purpose.CLIENT_REQUEST,
        scope=frozenset({RecordScope.OWN, RecordScope.FILED}),
    )
    row = {
        "id": uuid.uuid4(),
        "person": uuid.UUID(ids(on_record)["parent"]),
        "digest": uuid.uuid4().hex,
    }
    insert = text(
        "INSERT INTO account_link (id, person_id, kind, code_digest, expires_at, issued_by,"
        " subject, linked_at) VALUES (:id, :person, 'self', :digest, now(), 'applicant-0009',"
        " 'applicant-0009', now())"
    )
    with acting_as(me), pytest.raises(DBAPIError, match="row-level security"):
        db_session.execute(insert, row)
    db_session.rollback()


# -- signed by a representative -----------------------------------------------------


@pytest.fixture
def rep(mint: Mint) -> Headers:
    return bearer(mint(sub="rep-0001", roles=["authorized_representative"]))


def designation(program: str = "medicaid", **changes: Any) -> Body:
    power = "sign_application" if program == "medicaid" else "for_application"
    return {
        "program": program,
        "person": "parent",
        "name": "Rowan Example",
        "basis": "designation",
        "signed_on": FILED,
        power: True,
    } | changes


def by_rep(body: Body, *named: Body, name: str = "Rowan Example") -> Body:
    signed = online(body, name=name, attestation="2026-12-29-rep")
    return signed | {"representatives": list(named)}


def test_a_representative_files_for_whoever_named_them(
    api: TestClient, rep: Headers, worker: Headers, db_session: Session
) -> None:
    """42 CFR 435.907(a), 435.923(b)(1); 7 CFR 273.2(n)(1)."""
    body = with_number(on_their_own(applying_for=["magi"])) | {
        "snap": {"purchase_and_prepare_together": [], "expenses": []}
    }
    # However they typed their name, it is the one on the form.
    said = by_rep(body, designation(), designation("snap"), name=" rowan  EXAMPLE")
    filed = apply(api, rep, said)
    assert {a["kind"] for a in filed["applications"]} == {"snap", "magi"}
    assert apply(api, rep, said, status=200) == filed  # a retry
    parent = ids(filed)["parent"]

    signed = api.get(f"/v1/applications/{filed['filing_id']}", headers=worker).json()["signature"]
    assert (signed["signed_as"], signed["name"]) == ("representative", "rowan  EXAMPLE")
    row = db_session.scalars(select(ApplicationSignature)).one()
    assert (str(row.person_id), row.signed_by) == (parent, "rep-0001")
    named = api.get(f"/v1/people/{parent}/representatives", headers=worker).json()
    assert {r["name"] for r in named["representatives"]} == {"Rowan Example"}


@pytest.mark.parametrize("by_someone", [False, True])
def test_long_term_care_is_asked_for_online(
    api: TestClient,
    applicant: Headers,
    rep: Headers,
    worker: Headers,
    db_session: Session,
    by_someone: bool,
) -> None:
    """Decision of 2026-12-29. The answers are as the form sends them
    (``ApplyOnlinePage.test.tsx``): what nobody knows is open, and never an answer."""
    body = on_their_own(applying_for=["ltss"], birth_date="1941-01-02")
    body["people"][0]["ltss"] = {
        "setting": "nursing_facility",
        "transfers": [
            {
                "by": "parent",
                "transferred_on": "2025-03-10",
                "equity_value": "30000",
                "exemption": "home_to_child_under_21",
            }
        ],
        "share": {
            "ssi_1619b": None,
            "dependent_family": None,
            "facility": {"name": "Synthetic Manor", "admitted_on": "2026-10-05"},
            "expenses": [],
            "special": {"guardianship": "75.50"},
            "home": {"return_certified": None, "someone_at_home": False},
        },
    }
    if by_someone:
        filed = apply(api, rep, by_rep(body, designation()))
    else:
        filed = apply(api, applicant, online(with_number(body)))
    [application] = filed["applications"]
    assert (application["kind"], application["waiting"]) == ("ltss", [])
    path = f"/v1/ltss/applications/{application['application_id']}"
    answers = api.get(f"{path}/answers", headers=worker).json()
    assert (answers["level_of_care"], answers["medical_expenses"]) == (None, None)
    assert answers["share_answered"] is False
    [gift] = answers["transfers"]
    assert (gift["equity_value"], gift["exemption"]) == ("30000", "home_to_child_under_21")
    if not by_someone:
        parent = ids(filed)["parent"]
        shown = api.get(f"/v1/me/people/{parent}", headers=applicant).json()
        assert [a["kind"] for a in shown["applications"]] == ["ltss"]


def test_filing_never_lets_a_representative_see_the_person_afterwards(
    api: TestClient, rep: Headers, db_session: Session
) -> None:
    """What they may see ends with the designation (435.923(c)), so it takes a worker's code."""
    filed = apply(api, rep, by_rep(with_number(alone()), designation()))
    assert filed["linked"] is False
    assert db_session.scalars(select(AccountLink)).all() == []
    assert my_people(api, rep) == set()
    assert api.get(f"/v1/me/people/{ids(filed)['parent']}", headers=rep).status_code == 404


@pytest.mark.parametrize(
    ("named", "problems"),
    [
        ([], {"not_designated_medicaid"}),
        ([designation(name="Sky Example")], {"not_designated_medicaid"}),
        ([designation(sign_application=False, notices=True)], {"not_designated_medicaid"}),
        ([designation(sign_application=False, all_matters=True)], set()),
        ([designation()], set()),
    ],
)
def test_a_representative_has_to_be_named_to_sign(
    api: TestClient, rep: Headers, db_session: Session, named: list[Body], problems: set[str]
) -> None:
    response = api.post(URL, json=by_rep(alone(), *named), headers=rep)
    assert response.status_code == (422 if problems else 201), response.text
    if problems:
        assert {e["type"] for e in response.json()["detail"]} == problems
        assert db_session.scalars(select(ApplicationFiling)).all() == []


def test_named_for_one_program_is_not_named_for_the_other(api: TestClient, rep: Headers) -> None:
    body = alone() | {"snap": {"purchase_and_prepare_together": [], "expenses": []}}
    for named, missing in (
        (designation(), "not_designated_snap"),
        (designation("snap"), "not_designated_medicaid"),
        (designation("snap", for_application=False, for_benefits=True), None),
    ):
        response = api.post(URL, json=by_rep(body, named), headers=rep)
        assert response.status_code == 422
        found = {e["type"] for e in response.json()["detail"]}
        both = {"not_designated_medicaid", "not_designated_snap"}
        assert found == ({missing} if missing else both)


def test_nobody_signs_as_what_they_are_not(
    api: TestClient, applicant: Headers, rep: Headers
) -> None:
    for who, body in ((applicant, by_rep(alone(), designation())), (rep, online(alone()))):
        response = api.post(URL, json=body, headers=who)
        assert response.status_code == 422
        assert response.json()["detail"][0]["type"] == "wrong_signer"


def test_a_representative_saves_their_own_to_finish_later(
    api: TestClient, rep: Headers, applicant: Headers
) -> None:
    body = by_rep(alone(), designation())
    key = body["submission_key"]
    assert _save(api, rep, key, 0, {"step": "people"}).status_code == 201
    assert api.get(DRAFT, headers=applicant).status_code == 404
    apply(api, rep, body)
    assert api.get(DRAFT, headers=rep).status_code == 404


# -- saved to finish later ----------------------------------------------------------


def _save(api: TestClient, who: Headers, key: str, version: int, content: Body) -> Any:
    return api.put(f"{DRAFT}/{key}", json={"version": version, "content": content}, headers=who)


def test_an_applicant_saves_and_finishes_their_own(
    api: TestClient, applicant: Headers, db_session: Session, owner_session: Session
) -> None:
    assert api.get(DRAFT, headers=applicant).status_code == 404
    body = online(with_number(alone()))
    key = body["submission_key"]
    assert _save(api, applicant, key, 0, {"step": "people"}).status_code == 201
    saved = _save(api, applicant, key, 1, {"step": "income"})
    assert saved.status_code == 200 and saved.json()["version"] == 2
    opened = api.get(DRAFT, headers=applicant).json()
    assert (opened["submission_key"], opened["version"], opened["content"]) == (
        key,
        2,
        {"step": "income"},
    )
    # Not even this system's own jobs see it; the owner does, encrypted.
    assert db_session.get(OwnApplicationDraft, uuid.UUID(key)) is None
    row = owner_session.get_one(OwnApplicationDraft, uuid.UUID(key))
    assert row.content_ciphertext and "income" not in row.content_ciphertext

    apply(api, applicant, body)
    assert api.get(DRAFT, headers=applicant).status_code == 404
    owner_session.expire_all()
    row = owner_session.get_one(OwnApplicationDraft, uuid.UUID(key))
    assert (row.content_ciphertext, row.content_digest, row.closed_as) == (None, None, "filed")
    assert _save(api, applicant, key, 2, {"step": "people"}).status_code == 410


def test_one_at_a_time_and_never_over_a_newer_save(api: TestClient, applicant: Headers) -> None:
    key, other = str(uuid.uuid4()), str(uuid.uuid4())
    assert _save(api, applicant, key, 0, {"n": 1}).status_code == 201
    assert _save(api, applicant, key, 0, {"n": 1}).status_code == 200  # resent
    stale = _save(api, applicant, key, 0, {"n": 2})
    assert (stale.status_code, stale.json()["detail"][0]["type"]) == (409, "stale")
    another = _save(api, applicant, other, 0, {"n": 1})
    assert (another.status_code, another.json()["detail"][0]["type"]) == (409, "another_draft")
    assert _save(api, applicant, other, 3, {"n": 1}).status_code == 404

    assert api.post(f"{DRAFT}/{key}/discard", headers=applicant).status_code == 204
    assert api.post(f"{DRAFT}/{key}/discard", headers=applicant).status_code == 410
    assert api.post(f"{DRAFT}/{other}/discard", headers=applicant).status_code == 404
    assert _save(api, applicant, other, 0, {"n": 1}).status_code == 201  # free again


def test_nobody_else_sees_an_applicants_draft(
    api: TestClient,
    applicant: Headers,
    someone_else: Headers,
    worker: Headers,
    mint: Mint,
) -> None:
    key = str(uuid.uuid4())
    assert _save(api, applicant, key, 0, {"secret": "synthetic"}).status_code == 201
    assert api.get(DRAFT, headers=someone_else).status_code == 404
    assert api.post(f"{DRAFT}/{key}/discard", headers=someone_else).status_code == 404
    taken = _save(api, someone_else, key, 0, {"n": 1})
    assert taken.status_code == 409
    # Staff don't see it either: not listed, not opened, not on the task queues.
    supervisor = bearer(mint(sub="supervisor-0001", roles=["supervisor"]))
    for who in (worker, supervisor):
        assert api.get("/v1/application-drafts", headers=who).json()["drafts"] == []
        assert api.get(f"/v1/application-drafts/{key}", headers=who).status_code == 404
    # And what the applicant saved is still theirs.
    assert api.get(DRAFT, headers=applicant).json()["content"] == {"secret": "synthetic"}


def test_reading_a_draft_is_audited(
    api: TestClient, applicant: Headers, db_session: Session
) -> None:
    key = str(uuid.uuid4())
    _save(api, applicant, key, 0, {"n": 1})
    api.get(DRAFT, headers=applicant)
    found = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.resource_type == "own_application_draft")
        .order_by(AuditEvent.occurred_at)
    ).all()
    assert [(e.action.value, e.actor_id) for e in found] == [
        ("create", "applicant-0001"),
        ("read", "applicant-0001"),
    ]


def test_it_is_received_on_the_day_in_rhode_island() -> None:
    from datetime import datetime

    assert really_received_on() in {
        datetime.now(RHODE_ISLAND).date(),  # unless midnight passed in between
        date.fromordinal(datetime.now(RHODE_ISLAND).date().toordinal() - 1),
    }


def test_a_draft_too_large_is_refused(api: TestClient, applicant: Headers) -> None:
    refused = _save(api, applicant, str(uuid.uuid4()), 0, {"x": "y" * MAX_CONTENT_CHARS})
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["type"] == "too_large"


def test_a_filing_without_a_key_closes_no_draft(db_session: Session) -> None:
    service.close_own(db_session, None)  # nothing to look for, and nothing asked
