"""Listing SNAP applications, and the decisions on one (#129):
docs/architecture/snap-application.md."""

import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from tests.auth_helpers import bearer
from tests.test_snap_determinations import FILED, URL, Family, registered, reviewed

__all__ = ["registered", "reviewed"]  # re-exported as fixtures for this module

pytestmark = pytest.mark.db

Mint = Callable[..., str]
Body = dict[str, Any]


@pytest.fixture
def family(api: TestClient, db_session: Session, mint: Mint, reviewed: None) -> Family:
    return Family(api, db_session, mint)


def _submit_on(family: Family, on: date) -> str:
    family.file(application_date=on.isoformat())
    return family.application


# -- listing applications -----------------------------------------------------------------


def test_lists_applications_newest_first(family: Family) -> None:
    first = _submit_on(family, date(2026, 11, 1))
    second = _submit_on(family, date(2026, 11, 4))
    third = _submit_on(family, date(2026, 11, 2))

    shown = family.api.get(URL, headers=family.worker)
    assert shown.status_code == 200
    body = shown.json()
    assert [a["application_id"] for a in body["applications"]] == [second, third, first]
    # Or the oldest first: the nearest day 30 first, for those not decided (#159).
    params = {"oldest_first": "true"}
    oldest = family.api.get(URL, params=params, headers=family.worker).json()["applications"]
    assert [a["application_id"] for a in oldest] == [first, third, second]
    assert body["page"] == 1
    assert body["total"] == 3
    row = body["applications"][0]
    assert set(row) == {
        "application_id",
        "application_date",
        "submitted_at",
        "status",
        "applicant_given_name",
        "applicant_family_name",
        "decided",
        "decide_by",  # day 30 and day 60 (#159)
        "deny_after",
    }
    assert row["application_date"] == "2026-11-04"
    assert row["status"] == "submitted"
    assert row["decided"] is False
    assert (row["applicant_given_name"], row["applicant_family_name"]) == (
        family.body()["people"][0]["given_name"],
        family.body()["people"][0]["family_name"],
    )


def test_pages(family: Family) -> None:
    ids = [_submit_on(family, date(2026, 11, n)) for n in range(1, 6)]
    first = family.api.get(URL, params={"page": 1, "page_size": 2}, headers=family.worker).json()
    second = family.api.get(URL, params={"page": 2, "page_size": 2}, headers=family.worker).json()
    third = family.api.get(URL, params={"page": 3, "page_size": 2}, headers=family.worker).json()
    assert [a["application_id"] for a in first["applications"]] == [ids[4], ids[3]]
    assert [a["application_id"] for a in second["applications"]] == [ids[2], ids[1]]
    assert [a["application_id"] for a in third["applications"]] == [ids[0]]
    assert (first["total"], second["total"], third["total"]) == (5, 5, 5)


def test_filters_by_date_filed(family: Family) -> None:
    early = _submit_on(family, date(2026, 11, 1))
    middle = _submit_on(family, date(2026, 11, 4))
    _submit_on(family, date(2026, 11, 8))

    shown = family.api.get(
        URL, params={"filed_from": "2026-11-02", "filed_to": "2026-11-06"}, headers=family.worker
    ).json()
    assert [a["application_id"] for a in shown["applications"]] == [middle]

    shown = family.api.get(URL, params={"filed_to": "2026-11-01"}, headers=family.worker).json()
    assert [a["application_id"] for a in shown["applications"]] == [early]


def test_a_start_date_after_the_end_date_is_refused(family: Family) -> None:
    response = family.api.get(
        URL, params={"filed_from": "2026-11-06", "filed_to": "2026-11-02"}, headers=family.worker
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "filed_to"]


def test_filters_by_whether_it_is_decided(
    api: TestClient, db_session: Session, mint: Mint, reviewed: None
) -> None:
    decided = Family(api, db_session, mint)
    decided.file().complete().determine()
    not_decided = Family(api, db_session, mint).file()

    shown = api.get(URL, params={"decided": "true"}, headers=decided.worker).json()
    assert [a["application_id"] for a in shown["applications"]] == [decided.application]
    assert shown["applications"][0]["decided"] is True

    shown = api.get(URL, params={"decided": "false"}, headers=decided.worker).json()
    assert [a["application_id"] for a in shown["applications"]] == [not_decided.application]
    assert shown["applications"][0]["decided"] is False


_BIG_INCOME = {"person": "ana", "type": "wages", "amount": "9000.00", "frequency": "monthly"}


@pytest.mark.parametrize(
    ("prepare", "outcome", "decided"),
    [
        (lambda f: f.file().complete(), "pass", True),
        (lambda f: f.file(income=[_BIG_INCOME]).complete(), "fail", True),
        (lambda f: f.file(), "unknown", False),
        (lambda f: f.file().complete("wages", "savings"), "pending_verification", False),
    ],
)
def test_decided_reflects_the_latest_determination_outcome(
    api: TestClient,
    db_session: Session,
    mint: Mint,
    reviewed: None,
    prepare: Callable[[Family], Any],
    outcome: str,
    decided: bool,
) -> None:
    """Decided means the latest determination is pass or fail. unknown and pending_verification
    mean something is still missing, and the household is still waiting (#172). Each case runs on
    a clean database, so one synthetic household does not reuse another's identifiers."""
    family = Family(api, db_session, mint)
    prepare(family)
    assert family.determine()["outcome"] == outcome

    (row,) = api.get(URL, headers=family.worker).json()["applications"]
    assert row["decided"] is decided

    here = "true" if decided else "false"
    kept = api.get(URL, params={"decided": here}, headers=family.worker).json()["applications"]
    assert [a["application_id"] for a in kept] == [family.application]
    gone = "false" if decided else "true"
    dropped = api.get(URL, params={"decided": gone}, headers=family.worker).json()
    assert dropped["applications"] == []


def test_a_later_undecided_determination_makes_it_not_decided_again(
    api: TestClient, db_session: Session, mint: Mint, reviewed: None
) -> None:
    family = Family(api, db_session, mint)
    assert family.file().complete().determine()["outcome"] == "pass"
    # An answer the decision relied on is retracted, so the next decision is undecided again.
    (answer,) = family.facts.facts.as_of(
        FILED, person_id=family.ids["ana"], fact_type_code="snap_household"
    )
    family.facts.facts.retract(answer.fact_id)
    family.session.commit()
    assert family.determine()["outcome"] == "unknown"

    row = next(
        a
        for a in api.get(URL, headers=family.worker).json()["applications"]
        if a["application_id"] == family.application
    )
    assert row["decided"] is False


@pytest.mark.parametrize("page_size", [0, 101])
def test_page_size_is_bounded(family: Family, page_size: int) -> None:
    _submit_on(family, FILED)
    response = family.api.get(URL, params={"page_size": page_size}, headers=family.worker)
    assert response.status_code == 422


def test_only_staff_who_read_applications_may_list_them(
    api: TestClient, db_session: Session, mint: Mint
) -> None:
    headers = bearer(mint(sub="applicant-0001", roles=("applicant",)))
    response = api.get(URL, headers=headers)
    assert response.status_code == 403


def test_signing_in_comes_before_validation(api: TestClient) -> None:
    assert api.get(URL).status_code == 401


def test_listing_is_audited(family: Family) -> None:
    _submit_on(family, FILED)
    response = family.api.get(URL, headers=family.worker)
    assert response.status_code == 200
    events = family.session.scalars(
        select(AuditEvent).where(AuditEvent.actor_id == "worker-0001", AuditEvent.action == "read")
    ).all()
    by_table = {e.resource_type: e for e in events}
    assert "application" in by_table
    assert by_table["application"].fields == [
        "application_date",
        "applicant_person_id",
        "status",
        "created_at",
    ]
    assert "person_name" in by_table
    assert by_table["person_name"].fields == ["given_name", "family_name"]


# -- listing the decisions on an application -----------------------------------------------


def test_lists_decisions_newest_first(family: Family) -> None:
    family.file().complete()
    first = family.determine()
    second = family.determine()

    shown = family.api.get(f"{URL}/{family.application}/determinations", headers=family.worker)
    assert shown.status_code == 200
    body = shown.json()
    assert [d["determination_id"] for d in body] == [
        second["determination_id"],
        first["determination_id"],
    ]
    assert set(body[0]) == {"determination_id", "created_at", "outcome", "demo"}
    assert body[0]["outcome"] == second["outcome"]
    assert body[0]["demo"] == second["demo"]


def test_an_application_with_no_decision_lists_none(family: Family) -> None:
    family.file()
    shown = family.api.get(f"{URL}/{family.application}/determinations", headers=family.worker)
    assert (shown.status_code, shown.json()) == (200, [])


def test_an_unknown_application_is_not_found(family: Family) -> None:
    missing = family.api.get(f"{URL}/{uuid.uuid4()}/determinations", headers=family.worker)
    assert (missing.status_code, missing.json()) == (404, {"detail": "application not found"})


def test_only_staff_who_decide_may_list_decisions(family: Family, mint: Mint) -> None:
    family.file().complete()
    family.determine()
    assister = bearer(mint(sub="assister-0001", roles=("assister",)))
    response = family.api.get(f"{URL}/{family.application}/determinations", headers=assister)
    assert response.status_code == 403


def test_listing_decisions_is_audited(family: Family) -> None:
    """Deciding already discloses the determination it returns; listing discloses it again."""
    family.file().complete()
    family.determine()
    before = family.session.scalar(select(func.count()).select_from(AuditEvent))
    response = family.api.get(f"{URL}/{family.application}/determinations", headers=family.worker)
    assert response.status_code == 200
    after = family.session.scalars(
        select(AuditEvent)
        .where(AuditEvent.actor_id == "worker-0001", AuditEvent.action == "read")
        .order_by(AuditEvent.seq)
    ).all()
    assert family.session.scalar(select(func.count()).select_from(AuditEvent)) == before + 1
    event = after[-1]
    assert event.resource_type == "determination"
    assert event.fields == ["outcome", "created_at"]


def test_a_longer_page_reads_nothing_more_often(family: Family) -> None:
    """The policy figures were read again for each row, which made this the slowest everyday page
    (docs/architecture/load-test.md)."""

    def statements() -> int:
        sent: list[str] = []

        def count(*args: Any) -> None:
            sent.append(args[2])

        event.listen(Engine, "before_cursor_execute", count)
        try:
            assert family.api.get(URL, headers=family.worker).status_code == 200
        finally:
            event.remove(Engine, "before_cursor_execute", count)
        return sum("parameter_value" in s for s in sent)

    _submit_on(family, date(2026, 11, 1))
    assert statements() == 1
    for day in (2, 3, 4):
        _submit_on(family, date(2026, 11, day))
    assert statements() == 1
