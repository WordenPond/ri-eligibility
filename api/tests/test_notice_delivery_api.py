"""Recording when and how a household was given a notice (#130): that a record is only added to
and reproducible, who may make one, that it is audited by whom and whose, and that there is nothing
to record until there is a notice to give. What a notice says is tested in test_notices.py.
"""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import Response
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction
from app.core.audit import Outcome as AuditOutcome
from app.models.audit import AuditEvent
from app.models.notices import DeliveryMethod, NoticeDelivery
from app.services import notices
from tests.auth_helpers import bearer
from tests.test_snap_determinations import (
    DOUBTED,
    FILED,
    Body,
    Family,
    Mint,
    family,
    registered,
    reviewed,
)
from tests.test_snap_notice_api import _earns

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

RHODE_ISLAND = ZoneInfo("America/New_York")


def _url(shown: Body) -> str:
    return f"/v1/determinations/{shown['determination_id']}/notice/given"


def _record(
    family: Family,
    shown: Body,
    method: str = "in_person",
    language: str = "en",
    *,
    headers: dict[str, str] | None = None,
    **extra: Any,
) -> Response:
    body = {"language": language, "method": method, **extra}
    worker = family.worker if headers is None else headers
    return family.api.post(_url(shown), json=body, headers=worker)


def _given(family: Family, shown: Body) -> list[Body]:
    response = family.api.get(_url(shown), headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _decided_on(shown: Body) -> date:
    return datetime.fromisoformat(shown["created_at"]).astimezone(RHODE_ISLAND).date()


# -- a record that is only added to --------------------------------------------------------------


def test_record_a_notice_as_given_and_read_it_back(family: Family) -> None:
    shown = family.file().complete().determine()
    today = datetime.now(RHODE_ISLAND).date()

    created = _record(family, shown, "in_person", "en")
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["determination_id"] == shown["determination_id"]
    assert (first["language"], first["kind"], first["method"]) == ("en", "approval", "in_person")
    assert first["wording_version"] == 1  # the words that went out, kept for reproducibility
    assert first["given_on"] == today.isoformat()
    assert first["recorded_by"] == "worker-0001"  # the actor, never a name

    # A second giving of the same notice, by mail and in Spanish, is added beside the first.
    second = _record(family, shown, "by_mail", "es")
    assert second.status_code == 201, second.text
    listed = _given(family, shown)
    assert [d["id"] for d in listed] == [first["id"], second.json()["id"]]
    assert [(d["language"], d["method"]) for d in listed] == [
        ("en", "in_person"),
        ("es", "by_mail"),
    ]


def test_a_giving_is_never_changed_or_undone(family: Family, owner_session: Session) -> None:
    shown = family.file().complete().determine()
    made = _record(family, shown).json()
    for statement in (
        "UPDATE notice_delivery SET method = 'by_mail'",
        "DELETE FROM notice_delivery",
    ):
        with pytest.raises(DBAPIError, match="rows are immutable"):
            owner_session.execute(text(statement))
        owner_session.rollback()
    # The API role has no UPDATE or DELETE right at all.
    with pytest.raises(DBAPIError, match="permission denied"):
        family.session.execute(text("UPDATE notice_delivery SET method = 'by_mail'"))
    family.session.rollback()
    assert _given(family, shown) == [made]


def test_the_wording_version_that_went_out_is_kept(family: Family) -> None:
    """A later correction changes the next notice, never the record of what was already given."""
    shown = family.file().complete().determine()
    made = _record(family, shown).json()
    _earns(family, "2600.00")
    family.determine()  # a new, different decision on the same application
    assert _given(family, shown) == [made]
    assert made["wording_version"] == 1 and made["kind"] == "approval"


# -- nothing to record until there is a notice to give -------------------------------------------


def test_a_notice_that_cannot_be_given_cannot_be_recorded(family: Family) -> None:
    """A later decision that waits, after the application was approved."""
    family.file().complete().determine()
    (wages,) = family.money.income.as_of(FILED)
    family.money.income.correct(wages.fact_id, DOUBTED, amount=Decimal("2600.00"))
    family.session.commit()
    undecided = family.determine()
    assert undecided["outcome"] in ("unknown", "pending_verification")
    refused = _record(family, undecided)
    assert refused.status_code == 409, refused.text
    (problem,) = refused.json()["detail"]
    assert problem["type"] == "not_decided"
    assert problem["loc"] == ["path", "determination_id"]
    assert _given(family, undecided) == []  # nothing was recorded


def test_the_date_must_be_on_or_after_the_decision_and_not_in_the_future(family: Family) -> None:
    shown = family.file().complete().determine()
    decided = _decided_on(shown)
    for given_on in ((date.today() + timedelta(days=5)), (decided - timedelta(days=1))):
        refused = _record(family, shown, given_on=given_on.isoformat())
        assert refused.status_code == 422, refused.text
        assert refused.json()["detail"][0]["loc"] == ["body", "given_on"]
    # The day of the decision itself is allowed.
    ok = _record(family, shown, given_on=decided.isoformat())
    assert ok.status_code == 201, ok.text
    assert ok.json()["given_on"] == decided.isoformat()
    assert [d["id"] for d in _given(family, shown)] == [ok.json()["id"]]


# -- who may record one, and the audit trail -----------------------------------------------------


@pytest.mark.parametrize(
    "role", ["applicant", "authorized_representative", "assister", "auditor", "policy_admin"]
)
def test_only_staff_who_decide_cases_may_record_one(family: Family, mint: Mint, role: str) -> None:
    shown = family.file().complete().determine()
    other = bearer(mint(sub="other-0001", roles=(role,)))
    assert _record(family, shown, headers=other).status_code == 403
    assert _record(family, shown, headers={}).status_code == 401
    assert _given(family, shown) == []  # neither attempt recorded anything
    (refused,) = family.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "other-0001")
    ).all()
    assert (refused.outcome, refused.fields) == (
        AuditOutcome.DENIED,
        ["POST /v1/determinations/{determination_id}/notice/given", "notice:record"],
    )


def test_a_supervisor_may_record_one(family: Family, mint: Mint) -> None:
    shown = family.file().complete().determine()
    supervisor = bearer(mint(sub="supervisor-0001", roles=("supervisor",)))
    created = _record(family, shown, headers=supervisor)
    assert created.status_code == 201, created.text
    assert created.json()["recorded_by"] == "supervisor-0001"


def test_recording_is_audited_naming_the_household_without_what_it_says(family: Family) -> None:
    shown = family.file().complete().determine()
    made = _record(family, shown).json()
    events = family.session.scalars(
        select(AuditEvent)
        .where(AuditEvent.resource_type == "notice_delivery")
        .order_by(AuditEvent.seq)
    ).all()
    everyone = set(family.ids.values())
    assert {e.action for e in events} == {AuditAction.CREATE, AuditAction.READ}
    for event in events:
        assert event.resource_ids == [uuid.UUID(made["id"])]
        assert set(event.subject_person_ids) == everyone
        assert event.data_classes == ["pii", "phi"]
    disclosure = next(e for e in events if e.action == AuditAction.READ)
    assert set(disclosure.fields) == {
        "representative_lineage_id",
        "language",
        "wording_version",
        "kind",
        "method",
        "given_on",
        "effective_on",
    }


def test_listing_the_givings_of_a_missing_determination_is_a_404(family: Family) -> None:
    missing = {"determination_id": str(uuid.uuid4())}
    response = family.api.get(_url(missing), headers=family.worker)
    assert (response.status_code, response.json()) == (404, {"detail": "determination not found"})


def test_the_method_must_be_one_we_know(family: Family) -> None:
    shown = family.file().complete().determine()
    refused = _record(family, shown, "carrier_pigeon")
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["loc"] == ["body", "method"]
    assert {m.value for m in DeliveryMethod} == {"in_person", "by_mail"}
    assert family.session.scalars(select(NoticeDelivery)).all() == []


# -- the notice of an application that is not decided yet (#159) ---------------------------------


def test_what_is_missing_is_recorded_as_asked_for_on_the_day_of_the_notice(family: Family) -> None:
    undecided = family.file().determine()
    made = _record(family, undecided)
    assert made.status_code == 201, made.text
    assert made.json()["kind"] == "pending"


def test_it_is_given_on_the_day_it_is_dated_or_decided_again(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its days to answer count from that day, so a later day would give the household fewer."""
    undecided = family.file().determine()
    yesterday = _decided_on(undecided) - timedelta(days=1)
    monkeypatch.setattr(notices, "decided_on", lambda row: yesterday)
    refused = _record(family, undecided)
    assert refused.status_code == 422, refused.text
    assert "dated today" in refused.json()["detail"][0]["msg"]


def test_only_the_latest_one_is_given(family: Family) -> None:
    first = family.file().determine()
    family.determine()
    refused = _record(family, first)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"][0]["type"] == "decided_again"
