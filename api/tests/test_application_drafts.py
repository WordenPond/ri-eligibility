"""Applications saved to finish later (#42), through the API as its own role: any worker may finish
anyone's, what was typed is encrypted, and filing or discarding erases it."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.facts import REGISTRY as FACT_TYPES
from app.models.application_draft import ApplicationDraft, DraftClosed
from app.models.audit import AuditEvent
from app.schemas.application_drafts import MAX_CONTENT_CHARS
from app.services.facts import sync_registry
from app.services.parameters import load_parameters
from tests import test_one_application
from tests.auth_helpers import bearer
from tests.figures import reviewed_figures
from tests.test_snap_applications_v2 import V2
from tests.test_snap_applications_v2 import body as snap_body  # noqa: F401 (a fixture)

pytestmark = pytest.mark.db

URL = "/v1/application-drafts"
Mint = Callable[..., str]
Body = dict[str, Any]
# Made-up names, as the form would hold them; never a real person.
NAMES = [{"given_name": "Ana", "family_name": "Prueba"}, {"given_name": "", "family_name": ""}]
TYPED = {"form": "one", "people": [{"id": "p1", "given_name": "Ana"}], "step": "income"}


@pytest.fixture(autouse=True)
def reviewed(owner_session: Session) -> None:
    sync_registry(owner_session, FACT_TYPES)
    load_parameters(owner_session, reviewed_figures())
    owner_session.commit()


@pytest.fixture
def worker(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="worker-0042"))


@pytest.fixture
def colleague(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="assister-0007", roles=("assister",)))


@pytest.fixture
def finisher(mint: Mint) -> dict[str, str]:
    return bearer(mint(sub="supervisor-0003", roles=("supervisor",)))


def closing_event(db_session: Session, key: uuid.UUID) -> AuditEvent:
    """The audit event that filed or discarded the draft: the update that wrote ``closed_at``."""
    return db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.resource_type == "application_draft")
        .where(AuditEvent.resource_ids.any(key))
        .where(AuditEvent.fields.any("closed_at"))
    ).one()


def save(
    api: TestClient, who: dict[str, str], key: uuid.UUID, version: int = 0, **changes: Any
) -> Any:
    body: Body = {
        "form": "one",
        "version": version,
        "application_date": "2026-12-01",
        "names": NAMES,
        "content": TYPED,
    } | changes
    return api.put(f"{URL}/{key}", json=body, headers=who)


def test_saved_then_finished_by_someone_else(
    api: TestClient, worker: dict[str, str], colleague: dict[str, str], db_session: Session
) -> None:
    key = uuid.uuid4()
    saved = save(api, worker, key)
    assert saved.status_code == 201, saved.text
    assert saved.json()["version"] == 1

    # Undated drafts come after dated ones; the oldest application date first.
    later, undated = uuid.uuid4(), uuid.uuid4()
    assert save(api, colleague, later, application_date="2026-12-15").status_code == 201
    assert save(api, colleague, undated, application_date=None).status_code == 201
    listed = api.get(URL, headers=worker).json()["drafts"]
    assert [d["submission_key"] for d in listed] == [str(key), str(later), str(undated)]
    mine = listed[1]
    assert mine["names"] == NAMES
    assert (mine["form"], mine["version"], mine["application_date"]) == ("one", 1, "2026-12-15")
    assert mine["saved_by_you"] is False
    assert "content" not in mine
    assert listed[0]["saved_by_you"] is True
    # Staff see everyone's; an assister, only those they saved (#20)...
    theirs = api.get(URL, headers=colleague).json()["drafts"]
    assert [d["submission_key"] for d in theirs] == [str(later), str(undated)]

    # ...and the one a colleague handed them, by its key.
    opened = api.get(f"{URL}/{key}", headers=colleague).json()
    assert opened["content"] == TYPED
    again = save(api, colleague, key, version=1, content=TYPED | {"step": "review"})
    assert again.status_code == 200, again.text
    assert again.json()["version"] == 2
    theirs = api.get(URL, headers=colleague).json()["drafts"]
    assert [d["submission_key"] for d in theirs] == [str(key), str(later), str(undated)]
    assert api.get(f"{URL}/{key}", headers=worker).json()["content"]["step"] == "review"
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=worker).status_code == 404

    # Encrypted at rest: nothing typed is in the row as written.
    row = db_session.get_one(ApplicationDraft, key)
    stored = " ".join(str(v) for v in (row.content_ciphertext, row.names_ciphertext))
    assert "Ana" not in stored and "Prueba" not in stored and "income" not in stored
    assert (row.created_by, row.saved_by) == ("worker-0042", "assister-0007")


def test_an_assister_lists_only_their_own_but_opens_one_by_its_key(
    api: TestClient, mint: Mint, worker: dict[str, str], colleague: dict[str, str]
) -> None:
    other = bearer(mint(sub="assister-0008", roles=("assister",)))
    handed, kept = uuid.uuid4(), uuid.uuid4()
    assert save(api, worker, handed).status_code == 201
    assert save(api, colleague, kept).status_code == 201
    assert api.get(URL, headers=other).json() == {"drafts": []}
    # Nothing to open without the key; a key is random, so having it is being handed the draft.
    assert api.get(f"{URL}/{uuid.uuid4()}", headers=other).status_code == 404
    assert api.get(f"{URL}/{handed}", headers=other).json()["content"] == TYPED
    assert api.get(URL, headers=other).json() == {"drafts": []}
    assert api.post(f"{URL}/{kept}/discard", headers=other).status_code == 204
    assert api.get(f"{URL}/{kept}", headers=colleague).status_code == 410


def test_a_save_over_someone_elses_is_refused(
    api: TestClient, worker: dict[str, str], colleague: dict[str, str]
) -> None:
    key = uuid.uuid4()
    assert save(api, worker, key).status_code == 201
    theirs = save(api, colleague, key, version=1, content=TYPED | {"step": "about"}).json()
    assert (theirs["submission_key"], theirs["version"]) == (str(key), 2)
    assert theirs["saved_at"] == api.get(f"{URL}/{key}", headers=worker).json()["saved_at"]
    stale = save(api, worker, key, version=1, content=TYPED | {"step": "resources"})
    assert stale.status_code == 409
    assert [e["type"] for e in stale.json()["detail"]] == ["stale"]
    assert api.get(f"{URL}/{key}", headers=worker).json()["content"]["step"] == "about"

    # The same save resent, its answer lost, is no conflict and changes nothing.
    resent = save(api, colleague, key, version=1, content=TYPED | {"step": "about"})
    assert (resent.status_code, resent.json()["version"]) == (200, 2)
    first = uuid.uuid4()
    assert save(api, worker, first).status_code == 201
    assert (save(api, worker, first).status_code, save(api, worker, first).json()["version"]) == (
        200,
        1,
    )


def test_what_cannot_be_saved(api: TestClient, worker: dict[str, str]) -> None:
    key = uuid.uuid4()
    assert save(api, worker, key, version=3).status_code == 404  # never saved
    assert save(api, worker, key, form="snap").status_code == 201
    assert save(api, worker, key, version=1).status_code == 404  # typed into the other form
    huge = {"notes": "x" * MAX_CONTENT_CHARS}
    too_large = save(api, worker, uuid.uuid4(), content=huge)
    assert too_large.status_code == 422
    assert [e["type"] for e in too_large.json()["detail"]] == ["too_large"]
    many = save(api, worker, uuid.uuid4(), names=NAMES * 11)
    assert many.status_code == 422


def test_discarded_is_erased(
    api: TestClient, worker: dict[str, str], colleague: dict[str, str], db_session: Session
) -> None:
    key = uuid.uuid4()
    assert save(api, worker, key).status_code == 201
    assert api.post(f"{URL}/{key}/discard", headers=colleague).status_code == 204
    assert api.get(f"{URL}/{key}", headers=worker).status_code == 410
    assert save(api, worker, key, version=1).status_code == 410
    assert api.post(f"{URL}/{key}/discard", headers=worker).status_code == 410
    assert api.post(f"{URL}/{uuid.uuid4()}/discard", headers=worker).status_code == 404
    assert api.get(URL, headers=worker).json() == {"drafts": []}
    row = db_session.get_one(ApplicationDraft, key)
    assert row.closed_as is DraftClosed.DISCARDED and row.closed_at is not None
    assert (row.content_ciphertext, row.names_ciphertext, row.content_digest) == (None,) * 3
    # Who threw it away is recorded, on the row and on its audit event, not only who saved it.
    assert (row.saved_by, row.closed_by) == ("worker-0042", "assister-0007")
    closed = closing_event(db_session, key)
    assert (closed.actor_id, closed.action) == ("assister-0007", AuditAction.UPDATE)
    assert "closed_by" in closed.fields


def test_filing_finishes_the_draft(
    api: TestClient,
    worker: dict[str, str],
    finisher: dict[str, str],
    db_session: Session,
    snap_body: Body,  # noqa: F811 (the fixture imported above)
) -> None:
    key = uuid.uuid4()
    assert save(api, worker, key).status_code == 201
    body = test_one_application.household(submission_key=str(key))
    # Saved by one person, completed by another: the one who files it is who completed it.
    filed = api.post(test_one_application.URL, json=body, headers=finisher)
    assert filed.status_code == 201, filed.text
    assert api.get(f"{URL}/{key}", headers=worker).status_code == 410
    row = db_session.get_one(ApplicationDraft, key)
    assert row.closed_as is DraftClosed.FILED and row.content_ciphertext is None
    assert (row.created_by, row.saved_by, row.closed_by) == (
        "worker-0042",
        "worker-0042",
        "supervisor-0003",
    )
    closed = closing_event(db_session, key)
    assert closed.actor_id == "supervisor-0003" and "closed_by" in closed.fields
    # Filed again from a copy still open somewhere: the same application, recorded once, and the
    # draft still names the first to file it.
    again = api.post(test_one_application.URL, json=body, headers=worker)
    assert again.status_code == 200
    assert again.json()["filing_id"] == filed.json()["filing_id"]
    db_session.refresh(row)
    assert row.closed_by == "supervisor-0003"
    assert closing_event(db_session, key).actor_id == "supervisor-0003"

    snap = uuid.uuid4()
    assert save(api, worker, snap, form="snap").status_code == 201
    one = snap_body | {"submission_key": str(snap)}
    assert api.post(V2, json=one, headers=finisher).status_code == 201
    assert api.get(f"{URL}/{snap}", headers=worker).status_code == 410
    assert db_session.get_one(ApplicationDraft, snap).closed_by == "supervisor-0003"
    # A filing with no key, or one never saved as a draft, has no draft to finish.
    assert api.get(URL, headers=worker).json() == {"drafts": []}


def test_work_waiting_shows_it_without_names(api: TestClient, worker: dict[str, str]) -> None:
    key = uuid.uuid4()
    assert save(api, worker, key).status_code == 201
    tasks = api.get("/v1/tasks", headers=worker).json()
    [shown] = tasks["unfinished"]
    assert shown.pop("saved_at")
    assert shown == {"submission_key": str(key), "form": "one", "application_date": "2026-12-01"}
    assert api.post(f"{URL}/{key}/discard", headers=worker).status_code == 204
    assert api.get("/v1/tasks", headers=worker).json()["unfinished"] == []


def test_each_save_and_read_is_audited(
    api: TestClient, worker: dict[str, str], db_session: Session
) -> None:
    key = uuid.uuid4()
    save(api, worker, key)
    save(api, worker, key, version=1, content=TYPED | {"step": "about"})
    api.get(URL, headers=worker)
    api.get(f"{URL}/{key}", headers=worker)
    api.post(f"{URL}/{key}/discard", headers=worker)
    events = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.actor_id == "worker-0042")
        .where(AuditEvent.resource_type == "application_draft")
        .order_by(AuditEvent.seq)
    ).all()
    assert [e.action for e in events] == [
        AuditAction.CREATE,
        AuditAction.UPDATE,
        AuditAction.READ,
        AuditAction.READ,
        AuditAction.UPDATE,
    ]
    assert all(e.resource_ids == [key] for e in events)
    assert "content" in events[3].fields and "content" not in events[2].fields
    assert {"pii", "phi"} <= set(events[0].data_classes)


def test_only_those_who_enter_applications(api: TestClient, mint: Mint) -> None:
    key = uuid.uuid4()
    for roles in (("auditor",), ("supervisor",), ("applicant",)):
        who = bearer(mint(sub="someone-0001", roles=roles))
        allowed = "supervisor" in roles
        expect = (201, 200) if allowed else (403, 403)
        made = save(api, who, uuid.uuid4() if allowed else key)
        assert (made.status_code, api.get(URL, headers=who).status_code) == expect
    assert api.get(URL).status_code == 401


@pytest.mark.parametrize(
    ("closed_by", "close"),
    [(None, True), ("worker-0042", False)],
    ids=["closed-without-who", "open-with-who"],
)
def test_the_database_requires_who_completed_it(
    api: TestClient,
    worker: dict[str, str],
    owner_session: Session,
    closed_by: str | None,
    close: bool,
) -> None:
    """Even the owner can't leave a completed draft without who completed it, or name someone on
    one still open."""
    key = uuid.uuid4()
    assert save(api, worker, key).status_code == 201
    erase = (
        ", content_ciphertext = NULL, names_ciphertext = NULL, content_digest = NULL,"
        " closed_at = now(), closed_as = 'discarded'"
        if close
        else ""
    )
    with pytest.raises(IntegrityError, match="open_or_erased"):
        owner_session.execute(
            text(f"UPDATE application_draft SET closed_by = :by{erase} WHERE submission_key = :k"),
            {"by": closed_by, "k": key},
        )
    owner_session.rollback()
