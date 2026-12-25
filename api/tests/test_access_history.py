"""Who touched a person's record: GET /v1/audit/people/{id}/access-history (#19, #48).
Synthetic people only."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditAction, AuditContext, Purpose, acting_as
from app.models.staff import StaffMember
from app.services import access_history
from app.services.audit import default_audit_log
from app.services.person import PersonService
from tests.test_audit import _person

pytestmark = pytest.mark.db

Mint = Callable[..., str]
WORKER = AuditContext("worker-0001", ActorType.USER, Purpose.ELIGIBILITY_DETERMINATION)


@pytest.fixture
def auditor(mint: Mint) -> dict[str, str]:
    return {"Authorization": f"Bearer {mint(sub='auditor-0001', roles=('auditor',))}"}


def _read(api: TestClient, person: uuid.UUID, headers: dict[str, str], **params: int) -> Any:
    response = api.get(f"/v1/audit/people/{person}/access-history", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _touch(person: uuid.UUID, context: AuditContext, *others: uuid.UUID) -> int:
    with acting_as(context):
        return default_audit_log().record(
            AuditAction.READ, "person_name", [], subject_person_ids=[person, *others]
        )


def test_staff_are_shown_by_username_and_nobody_else_is(
    api: TestClient, db_session: Session, auditor: dict[str, str]
) -> None:
    """A batch job that happens to have a worker's id is not that worker."""
    person = _person(db_session)
    with acting_as(WORKER):
        db_session.add(
            StaffMember(actor_id="worker-0001", username="worker1", roles=["eligibility_worker"])
        )
        db_session.commit()
    emergency = AuditContext(
        "worker-0001", ActorType.USER, Purpose.BREAK_THE_GLASS, reason="Hearing tomorrow"
    )
    _touch(person, emergency)
    _touch(person, AuditContext("applicant-0001", ActorType.USER, Purpose.CLIENT_REQUEST))
    _touch(person, AuditContext("worker-0001", ActorType.SYSTEM, Purpose.SYSTEM_MAINTENANCE))

    batch, applicant, worker, *_ = _read(api, person, auditor)["events"]
    assert (worker["username"], worker["purpose"], worker["reason"]) == (
        "worker1",
        "break_the_glass",
        "Hearing tomorrow",
    )
    assert (applicant["actor_id"], applicant["username"]) == ("applicant-0001", None)
    assert (batch["actor_type"], batch["username"]) == ("system", None)


def test_every_record_of_the_person_is_included_whichever_is_asked_for(
    api: TestClient, db_session: Session, auditor: dict[str, str]
) -> None:
    kept, copy, stranger = (_person(db_session) for _ in range(3))
    before_merge = _touch(copy, WORKER)
    about_both = _touch(kept, WORKER, copy)
    elsewhere = _touch(stranger, WORKER)
    PersonService(db_session).merge(copy, kept, "the same person twice")
    db_session.commit()

    for asked, other in ((kept, copy), (copy, kept)):
        found = _read(api, asked, auditor)
        assert found["merged_person_ids"] == [str(other)]
        seqs = [e["seq"] for e in found["events"]]
        assert seqs == sorted(set(seqs), reverse=True)  # once each, newest first
        assert {before_merge, about_both} <= set(seqs) and elsewhere not in seqs


def test_a_page_at_a_time_and_each_page_is_recorded(
    api: TestClient,
    db_session: Session,
    auditor: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(access_history, "PAGE", 2)
    person = uuid.uuid4()
    seqs = [_touch(person, WORKER) for _ in range(4)][::-1]

    first = _read(api, person, auditor)
    assert [e["seq"] for e in first["events"]] == seqs[:2] and first["next_before"] == seqs[1]
    second = _read(api, person, auditor, before=first["next_before"])
    assert [e["seq"] for e in second["events"]] == seqs[2:] and second["next_before"] is None

    newest = default_audit_log().access_history(person, limit=2)
    assert [(e.actor_id, e.resource_type) for e in newest] == [("auditor-0001", "audit_event")] * 2
    shown = [{e["event_id"] for e in page["events"]} for page in (second, first)]
    assert [{str(i) for i in e.resource_ids} for e in newest] == shown


def test_someone_not_on_record_has_no_history(
    api: TestClient, db_session: Session, auditor: dict[str, str]
) -> None:
    found = _read(api, uuid.uuid4(), auditor)
    assert (found["events"], found["merged_person_ids"], found["next_before"]) == ([], [], None)
