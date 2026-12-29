"""Queries of the National Accuracy Clearinghouse about a SNAP application, against a synthetic
NAC (#37): docs/architecture/nac.md."""

import uuid
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.audit import Outcome
from app.core.config import Environment, get_settings
from app.models.audit import AuditEvent
from app.models.person import IdentifierType
from app.services.audit import default_audit_log
from app.services.nac import NacParticipant, OtherStateRecord, SyntheticNac, get_nac_client
from app.services.nac_queries import QUERY, SENT
from app.services.number_limit import answered
from tests.auth_helpers import bearer
from tests.test_snap_changes import today
from tests.test_snap_determinations import (
    FILED,
    PROVED,
    SAID,
    URL,
    Body,
    Family,
    _again,
    _prove_income,
    _urgent,
    family,
    registered,
)
from tests.test_snap_determinations import reviewed as reviewed
from tests.test_snap_joined import _born

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

ELSEWHERE = "ZZ"  # not a real State: the code is only ever for the record
MONTHS = (date(2026, 10, 1), date(2026, 11, 1))


@pytest.fixture
def nac(family: Family) -> Iterator[SyntheticNac]:
    """A synthetic NAC that knows Ben from another State's upload."""
    ben = family.home["people"][1]
    other = NacParticipant(
        "other-state-0001",
        ben["given_name"],
        ben["family_name"].upper(),  # the case of a name doesn't matter
        ben["ssn"].replace("-", ""),
        date.fromisoformat(ben["date_of_birth"]),
        vulnerable=True,
    )
    synthetic = SyntheticNac(others=[OtherStateRecord(ELSEWHERE, other, MONTHS)])
    app = family.api.app
    app.dependency_overrides[get_nac_client] = lambda: synthetic  # type: ignore[attr-defined]
    yield synthetic
    app.dependency_overrides.clear()  # type: ignore[attr-defined]


def _url(family: Family, end: str = "") -> str:
    return f"{URL}/{family.application}/nac{end}"


def _query(family: Family, status: int = 200) -> Body:
    response = family.api.post(_url(family, "/query"), headers=family.worker)
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def _verified(family: Family) -> None:
    family.answer("identity", {"confirmed": True}, "ana")
    family.at_home()
    family.numbers()


def _by_person(shown: Body) -> dict[uuid.UUID, Body]:
    return {uuid.UUID(p["person_id"]): p for p in shown["people"]}


def test_nobody_is_queried_before_their_number_residency_and_identity_are_verified(
    family: Family, nac: SyntheticNac
) -> None:
    """7 CFR 272.18(c)(2)."""
    family.file()
    shown = _query(family)
    assert [(p["queried_on"], p["waiting_for"]) for p in shown["people"]] == [
        (None, ["identity", "residency", "ssn"])
    ] * 4
    family.answer("identity", {"confirmed": True}, "ana")
    family.at_home()
    family.numbers("ana")
    ben = family.home["people"][1]  # the number is on record, but only as reported
    family.people.add_identifier(family.ids["ben"], IdentifierType.SSN, ben["ssn"], SAID, FILED)
    family.session.commit()
    by_person = _by_person(_query(family))
    assert by_person[family.ids["ben"]]["waiting_for"] == ["ssn"]
    assert by_person[family.ids["ana"]]["queried_on"] == today().isoformat()
    assert nac.asked == [str(family.ids["ana"])]


def test_a_match_is_recorded_without_where_it_is_and_resolving_starts_at_once(
    family: Family, nac: SyntheticNac
) -> None:
    family.file()
    _verified(family)
    shown = _by_person(_query(family))
    assert {p["queried_on"] for p in shown.values()} == {today().isoformat()}
    assert all(shown[family.ids[r]]["matches"] == [] for r in ("ana", "kim", "leo"))
    (match,) = shown[family.ids["ben"]]["matches"]
    assert match == {
        "match_id": match["match_id"],
        "months": [m.isoformat() for m in MONTHS],
        "vulnerable": True,
        "initiated_on": today().isoformat(),
        "resolution": None,
        "resolved_on": None,
        "shared_on": None,
        "notice_given_on": None,
    }
    assert nac.told == [(match["match_id"], "initiated", today())]  # (c)(3)(i)
    read = family.api.get(_url(family), headers=family.worker)
    assert read.status_code == 200 and ELSEWHERE not in read.text
    # Asked once: a second query asks about nobody again.
    _query(family)
    assert len(nac.asked) == 4


def test_what_was_sent_to_the_nac_is_recorded_as_disclosed(
    family: Family, nac: SyntheticNac
) -> None:
    family.file()
    _verified(family)
    _query(family)
    sent = [
        e
        for e in default_audit_log().access_history(family.ids["kim"])
        if e.actor_id == "worker-0001" and list(e.fields) == list(SENT)
    ]
    assert {e.resource_type for e in sent} == {
        "person_name",
        "person_demographic",
        "person_identifier",
    }


def test_a_match_is_resolved_and_shared_with_the_other_state(
    family: Family, nac: SyntheticNac
) -> None:
    """7 CFR 272.18(c)(3)(iv). It can be corrected, and is shared again."""
    family.file()
    _verified(family)
    ben = family.ids["ben"]
    (match,) = _by_person(_query(family))[ben]["matches"]
    url = _url(family, f"/people/{ben}/matches/{match['match_id']}/resolution")

    def resolve(body: Body, status: int = 200) -> Body:
        response = family.api.post(url, json=body, headers=family.worker)
        assert response.status_code == status, response.text
        return response.json()  # type: ignore[no-any-return]

    done = resolve({"resolution": "not_duplicate", "resolved_on": today().isoformat()})
    (resolved,) = _by_person(done)[ben]["matches"]
    assert (resolved["resolution"], resolved["shared_on"]) == ("not_duplicate", today().isoformat())
    resolve({"resolution": "duplicate", "resolved_on": today().isoformat()})
    assert [what for _, what, _ in nac.told] == ["initiated", "not_duplicate", "duplicate"]
    early = resolve(
        {"resolution": "duplicate", "resolved_on": (today() - timedelta(days=1)).isoformat()}, 422
    )
    assert early["detail"][0]["type"] == "before_query"
    later = resolve(
        {"resolution": "duplicate", "resolved_on": (today() + timedelta(days=1)).isoformat()}, 422
    )
    assert later["detail"][0]["type"] == "in_future"
    wrong = url.replace(match["match_id"], "no-such-match")
    assert (
        family.api.post(
            wrong,
            json={"resolution": "duplicate", "resolved_on": today().isoformat()},
            headers=family.worker,
        ).status_code
        == 404
    )
    assert len(nac.told) == 3


def test_someone_who_joined_is_queried_when_they_join(family: Family, nac: SyntheticNac) -> None:
    family.file()
    _verified(family)
    _query(family)
    baby = _born(family)
    family.people.identifiers.correct(
        family.people.identifiers.as_of(today(), person_id=baby)[0].fact_id, PROVED
    )
    family.session.commit()
    shown = _by_person(_query(family))
    assert (shown[baby]["event"], shown[baby]["queried_on"]) == ("member_add", today().isoformat())
    assert nac.asked[-1] == str(baby)


def test_a_user_has_the_nac_asked_about_only_so_many_people(
    family: Family, nac: SyntheticNac, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each query sends someone's number to the NAC and asks every other State's records: so a
    user may have it asked about only so many people in a window, counted before anything is
    sent, all of a query's or none."""
    family.file()
    _verified(family)
    monkeypatch.setattr(get_settings(), "nac_query_limit", 3)
    # Four to ask about, more than ever may be at once: nothing is sent, and no time to wait.
    refused = family.api.post(_url(family, "/query"), headers=family.worker)
    assert refused.status_code == 429
    assert refused.json()["detail"][0]["type"] == "too_many_queries"
    assert "Retry-After" not in refused.headers
    assert nac.asked == []

    monkeypatch.setattr(get_settings(), "nac_query_limit", 4)
    _query(family)
    assert len(nac.asked) == 4
    # Someone joins: one more is past the limit until the four leave the window.
    baby = _born(family)
    family.people.identifiers.correct(
        family.people.identifiers.as_of(today(), person_id=baby)[0].fact_id, PROVED
    )
    family.session.commit()
    later = family.api.post(_url(family, "/query"), headers=family.worker)
    assert later.status_code == 429
    assert 1 <= int(later.headers["Retry-After"]) <= 3601
    assert len(nac.asked) == 4
    counted = family.session.scalars(
        select(AuditEvent.outcome)
        .where(AuditEvent.fields.contains(answered(IdentifierType.SSN, QUERY)))
        .order_by(AuditEvent.seq)
    ).all()
    assert counted == [Outcome.DENIED] + [Outcome.SUCCESS] * 4 + [Outcome.DENIED]
    family.session.commit()


def test_an_assister_may_not_query_and_production_has_no_nac(
    family: Family, nac: SyntheticNac, mint: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    family.file()
    assister = bearer(mint(sub="assister-0001", roles=("assister",)))  # type: ignore[operator]
    assert family.api.get(_url(family), headers=assister).status_code == 403
    assert family.api.post(_url(family, "/query"), headers=assister).status_code == 403
    _verified(family)
    monkeypatch.setattr(get_settings(), "environment", Environment.PRODUCTION)
    assert _query(family, 503)["detail"] == "nac_unavailable"
    assert nac.asked == []


def test_an_application_that_is_not_there_is_not_found(family: Family, nac: SyntheticNac) -> None:
    family.application = str(uuid.uuid4())
    assert family.api.get(_url(family), headers=family.worker).status_code == 404
    assert family.api.post(_url(family, "/query"), headers=family.worker).status_code == 404


def test_an_application_while_still_certified_is_queried_as_a_recertification(
    family: Family, nac: SyntheticNac
) -> None:
    """7 CFR 272.18(c)(2): the query at recertification. Here a recertification is an
    application from a household still in its certification period (273.14)."""
    _urgent(family)
    _prove_income(family)
    family.determine()
    first = _query(family)["people"]
    assert {p["event"] for p in first} == {"application"}
    _again(family, date(2026, 12, 2))
    again = family.api.get(_url(family), headers=family.worker)
    assert again.status_code == 200, again.text
    assert {p["event"] for p in again.json()["people"]} == {"recertification"}
