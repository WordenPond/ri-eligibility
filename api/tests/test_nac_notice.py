"""The notice of match results, and when a match counts in a decision (#37):
docs/architecture/nac.md."""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest

from app.services.facts import PersonFactService, current_attributes
from app.services.nac import SyntheticNac
from app.services.nac_queries import QUERY, WORKER, left_out_by_matches
from tests.clock import today
from tests.test_nac_queries import ELSEWHERE, _by_person, _query, _url, _verified
from tests.test_nac_queries import nac as nac
from tests.test_snap_determinations import (
    FILED,
    NOT_ENROLLED,
    Body,
    Family,
    family,
    registered,
)
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "nac", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

ELSEWHERE_REASON = "SNAP-IN-ANOTHER-HOUSEHOLD"


@pytest.fixture
def matched(family: Family, nac: SyntheticNac) -> Iterator[tuple[Family, str]]:
    """Ben, matched in another State for October and November 2026."""
    family.file()
    _verified(family)
    (match,) = _by_person(_query(family))[family.ids["ben"]]["matches"]
    yield family, match["match_id"]


def _match_url(family: Family, match_id: str, end: str) -> str:
    return _url(family, f"/people/{family.ids['ben']}/matches/{match_id}{end}")


def _notice(family: Family, match_id: str, language: str = "en", status: int = 200) -> Body:
    url = _match_url(family, match_id, f"/notice?language={language}")
    response = family.api.get(url, headers=family.worker)
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def _resolve(family: Family, match_id: str, resolution: str) -> None:
    url = _match_url(family, match_id, "/resolution")
    body = {"resolution": resolution, "resolved_on": today().isoformat()}
    assert family.api.post(url, json=body, headers=family.worker).status_code == 200


def _text(notice: Body) -> str:
    return " ".join(p["text"] for s in notice["sections"] for p in s["passages"])


def test_the_notice_says_what_was_found_and_by_when_to_answer_and_never_where(
    matched: tuple[Family, str],
) -> None:
    """7 CFR 272.18(c)(3)(iii)(A): what is needed, what happens without it, and the day."""
    family, match_id = matched
    ben = family.home["people"][1]
    due = today() + timedelta(days=10)
    english, spanish = _notice(family, match_id), _notice(family, match_id, "es")
    assert (english["dated"], english["respond_by"], english["given"]) == (
        today().isoformat(),
        due.isoformat(),
        False,
    )
    assert english["title"] == "We need to check something about your SNAP"
    said = _text(english)
    assert f"{ben['given_name']} {ben['family_name']}" in said
    assert "October 2026 and November 2026" in said
    assert f"{due:%B} {due.day}, {due.year}" in said
    assert "octubre de 2026 y noviembre de 2026" in _text(spanish)
    for written in (english, spanish):
        assert ELSEWHERE not in str(written)  # never where (c)(3)(iii)
        assert [s["id"] for s in written["sections"]] == ["nac_match", "nac_respond", "help"]
        assert all(p["sources"] for s in written["sections"] for p in s["passages"])


def test_giving_the_notice_starts_the_days_to_answer_once(matched: tuple[Family, str]) -> None:
    family, match_id = matched
    given = _match_url(family, match_id, "/notice/given")
    done = family.api.post(given, headers=family.worker)
    assert done.status_code == 200, done.text
    (match,) = _by_person(done.json())[family.ids["ben"]]["matches"]
    assert match["notice_given_on"] == today().isoformat()
    assert _notice(family, match_id)["given"] is True
    again = family.api.post(given, headers=family.worker)
    assert (again.status_code, again.json()["detail"][0]["type"]) == (409, "already_given")


def test_a_match_that_is_not_a_duplicate_needs_no_written_notice(
    matched: tuple[Family, str],
) -> None:
    """272.18(c)(3)(iii)(B): a word to the household, noted in the case, is enough."""
    family, match_id = matched
    _resolve(family, match_id, "not_duplicate")
    refused = _notice(family, match_id, status=409)
    assert refused["detail"][0]["type"] == "no_notice_needed"
    given = family.api.post(_match_url(family, match_id, "/notice/given"), headers=family.worker)
    assert given.status_code == 409


def test_a_match_that_is_not_there_has_no_notice(matched: tuple[Family, str]) -> None:
    family, _ = matched
    assert _notice(family, "no-such-match", status=404)["detail"] == "not found"


def _set(family: Family, **match: object) -> None:
    """What is on record about Ben's match, as if it had happened on earlier days."""
    facts = PersonFactService(family.session)
    (row,) = facts.facts.as_of(today(), person_id=family.ids["ben"], fact_type_code=QUERY)
    attributes = current_attributes(row)
    attributes["matches"][0] |= {
        k: v.isoformat() if isinstance(v, date) else v for k, v in match.items()
    }
    facts.correct(row.fact_id, attributes, WORKER)
    family.session.commit()


NOVEMBER = date(2026, 11, 1)


def long_ago() -> date:
    return today() - timedelta(days=30)


@pytest.mark.parametrize(
    ("match", "notice_days_ago", "month", "left_out"),
    [
        ({"resolution": "duplicate"}, 30, NOVEMBER, True),
        ({"resolution": "duplicate"}, 30, date(2026, 12, 1), False),
        ({"resolution": "duplicate"}, 10, NOVEMBER, False),
        ({"resolution": "duplicate"}, 11, NOVEMBER, True),
        ({"resolution": "duplicate"}, None, NOVEMBER, False),  # no notice given
        ({}, 30, NOVEMBER, False),  # not resolved
        ({"resolution": "not_duplicate"}, 30, NOVEMBER, False),
    ],
)
def test_a_match_counts_only_once_it_is_a_duplicate_and_the_days_to_answer_are_over(
    matched: tuple[Family, str],
    match: dict[str, object],
    notice_days_ago: int | None,
    month: date,
    left_out: bool,
) -> None:
    """272.18(c)(3)(ii), (c)(3)(iii)(A); 273.3(a). Only for a month the match is about. The day
    the notice was given is counted back from today when the test runs."""
    family, _ = matched
    if notice_days_ago is not None:
        match = match | {"notice_given_on": today() - timedelta(days=notice_days_ago)}
    _set(family, **match)
    ben = family.ids["ben"]
    found = left_out_by_matches(
        family.session, uuid.UUID(family.application), [ben], month, datetime.now(UTC)
    )
    assert found == ({ben} if left_out else set())


def test_a_decision_leaves_out_someone_a_settled_match_shows_gets_snap_elsewhere(
    matched: tuple[Family, str],
) -> None:
    family, _ = matched
    family.answer("snap_disqualification", {"disqualifications": []})  # the rest of complete()
    family.answer("student_status", NOT_ENROLLED, "ana", "ben")
    # Without Ben the household is small enough for this to matter (BBCE).
    family.answer("snap_household", {"farmworker": False, "tanf_funded_service": False}, "ana")
    family.verify()
    before = family.determine()
    assert str(family.ids["ben"]) not in before["values"].get("ineligible_members", {})
    _set(family, resolution="duplicate", notice_given_on=long_ago())
    after = family.determine()
    assert ELSEWHERE_REASON in after["values"]["ineligible_members"][str(family.ids["ben"])]
    assert FILED.replace(day=1) == NOVEMBER  # the month decided is one the match is about
