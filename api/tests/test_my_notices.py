"""The notices someone signed in was given (#42): docs/architecture/account-links.md#notices.

Through the API as its own role: a worker decides a Medicaid application and gives its notice,
and the person, once linked, reads it in the words and language they were given it in. Nothing
before it is given, and nobody else's.
"""

import base64
import json
import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.models.audit import AuditEvent
from app.models.determinations import Determination
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.schemas.notice import NOT_A_DECISIONS
from app.services import my_notices
from tests.auth_helpers import bearer
from tests.db_helpers import verify_all
from tests.test_account_links import _claim, _issue
from tests.test_msp_applications import (  # noqa: F401 (fixtures)
    Mint,
    body,
    decide,
    file,
    registered,
    reviewed,
    worker,
)
from tests.test_representatives import medicaid

pytestmark = pytest.mark.db

Headers = dict[str, str]


def _mine(person: uuid.UUID | str, notice: uuid.UUID | str | None = None) -> str:
    url = f"/v1/me/people/{person}/notices"
    return f"{url}/{notice}" if notice else url


@pytest.fixture
def decided(
    api: TestClient,
    worker: Headers,  # noqa: F811
    reviewed: None,  # noqa: F811
    db_session: Session,
) -> dict[str, Any]:
    """An MSP application approved for someone with a representative who gets notices; nothing
    given yet."""
    application = file(api, worker, body())["application_id"]
    [pending] = decide(api, worker, application)
    row = db_session.get(Determination, uuid.UUID(pending["determination_id"]))
    assert row is not None
    verify_all(db_session)
    rep = api.post(f"/v1/people/{row.person_id}/representatives", json=medicaid(), headers=worker)
    assert rep.status_code == 201, rep.text
    [approved] = decide(api, worker, application)
    return {
        "person": str(row.person_id),
        "decision": approved["determination_id"],
        "representative": rep.json()["lineage_id"],
    }


def _linked(api: TestClient, mint: Mint, worker: Headers, person: str, **how: Any) -> Headers:  # noqa: F811
    sub = f"signed-in-{uuid.uuid4().hex[:8]}"
    role = "authorized_representative" if how else "applicant"
    who = bearer(mint(sub=sub, roles=[role]))
    assert _claim(api, who, _issue(api, worker, person, **how)["code"]).status_code == 201
    return who


def me_sub(headers: Headers) -> str:
    payload = headers["Authorization"].split()[1].split(".")[1]
    return str(json.loads(base64.urlsafe_b64decode(payload + "==="))["sub"])


def _give(api: TestClient, worker: Headers, decision: str, **how: Any) -> dict[str, Any]:  # noqa: F811
    given = api.post(
        f"/v1/determinations/{decision}/notice/given",
        json={"method": "by_mail", "language": "en"} | how,
        headers=worker,
    )
    assert given.status_code == 201, given.text
    return given.json()  # type: ignore[no-any-return]


def test_a_notice_is_read_as_it_was_given_once_given(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    decided: dict[str, Any],
    db_session: Session,
) -> None:
    person, decision, lineage = decided["person"], decided["decision"], decided["representative"]
    me = _linked(api, mint, worker, person)
    # Not given yet: nothing to read, though the decision is on their record.
    assert api.get(_mine(person), headers=me).json() == {"notices": []}
    assert api.get(_mine(person, decision), headers=me).status_code == 404

    household = _give(api, worker, decision, language="es")
    copy = _give(api, worker, decision, representative=lineage)
    listed = api.get(_mine(person), headers=me)
    assert listed.status_code == 200, listed.text
    assert [(n["notice_id"], n["copy_for_representative"]) for n in listed.json()["notices"]] == [
        (copy["id"], True),
        (household["id"], False),
    ]
    first = listed.json()["notices"][1]

    # A notice that can't be written again as given (a SNAP period's end, a missed interview)
    # is never listed, even when one about them is on record.
    for kind in NOT_A_DECISIONS:
        db_session.add(
            NoticeDelivery(
                determination_id=uuid.UUID(decision),
                person_id=uuid.UUID(person),
                language="en",
                wording_version=1,
                kind=kind,
                method=DeliveryMethod.BY_MAIL,
                given_on=date.fromisoformat(household["given_on"]),
                created_by="worker-0001",
            )
        )
    db_session.commit()
    assert api.get(_mine(person), headers=me).json() == listed.json()
    assert first == {
        "notice_id": household["id"],
        "determination_id": decision,
        "program": "msp",
        "kind": "approval",
        "language": "es",
        "method": "by_mail",
        "given_on": household["given_on"],
        "effective_on": None,
        "copy_for_representative": False,
        "demo": False,
    }

    # In the words and language given: what the worker's page shows for it.
    read = api.get(_mine(person, household["id"]), headers=me)
    assert read.status_code == 200, read.text
    worker_view = f"/v1/determinations/{decision}/notice?language=es"
    assert read.json() == {"given": first, "notice": api.get(worker_view, headers=worker).json()}
    their_copy = api.get(_mine(person, copy["id"]), headers=me).json()["notice"]
    assert their_copy["addressee"] == "Rowan Example, Synthetic Legal Aid"
    assert their_copy["language"] == "en"

    # Reading it is a disclosure to them, of the notice, the decision and the names in it.
    shown = db_session.scalars(
        select(AuditEvent.resource_type).where(
            AuditEvent.actor_id == me_sub(me), AuditEvent.action == AuditAction.READ
        )
    ).all()
    assert {"notice_delivery", "determination", "person_name"} <= set(shown)


def test_a_representative_reads_the_notices_of_the_person_they_act_for(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    decided: dict[str, Any],
) -> None:
    person, decision, lineage = decided["person"], decided["decision"], decided["representative"]
    copy = _give(api, worker, decision, representative=lineage)
    rep = _linked(api, mint, worker, person, kind="representative", representative=lineage)
    assert [n["notice_id"] for n in api.get(_mine(person), headers=rep).json()["notices"]] == [
        copy["id"]
    ]
    assert api.get(_mine(person, copy["id"]), headers=rep).status_code == 200


def test_nobody_else_reads_them(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    decided: dict[str, Any],
) -> None:
    person, decision = decided["person"], decided["decision"]
    given = _give(api, worker, decision)
    other = file(api, worker, body())["people"][0]["person_id"]
    stranger = _linked(api, mint, worker, other)
    nobody = bearer(mint(sub="applicant-unlinked", roles=["applicant"]))
    for who in (stranger, nobody):
        assert api.get(_mine(person), headers=who).status_code == 404
        assert api.get(_mine(person, given["id"]), headers=who).status_code == 404
    # Someone's own sign-in can't reach another's notice through their own record.
    assert api.get(_mine(other, given["id"]), headers=stranger).status_code == 404
    assert api.get(_mine(other), headers=stranger).json() == {"notices": []}
    # Staff read notices on the worker's pages, not here; applicants read nothing there.
    assert api.get(_mine(person), headers=worker).status_code == 403
    me = _linked(api, mint, worker, person)
    assert (
        api.get(f"/v1/determinations/{decision}/notice?language=en", headers=me).status_code == 403
    )


def test_a_notice_whose_words_changed_is_refused_not_shown_otherwise(
    api: TestClient,
    mint: Mint,
    worker: Headers,  # noqa: F811
    decided: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = decided["person"]
    given = _give(api, worker, decided["decision"])
    me = _linked(api, mint, worker, person)
    notice = my_notices.NoticeService.notice

    def reworded(self: Any, *args: Any, **kwargs: Any) -> Any:
        written = notice(self, *args, **kwargs)
        out = written.out.model_copy(update={"wording_version": written.out.wording_version + 1})
        return type(written)(out, written.names, written.change, written.designations)

    monkeypatch.setattr(my_notices.NoticeService, "notice", reworded)
    refused = api.get(_mine(person, given["id"]), headers=me)
    assert refused.status_code == 409
    assert refused.json()["detail"][0]["type"] == "wording_changed"
