"""The SNAP interview (#45): needed before a household is certified, at application and when it
applies again (7 CFR 273.2(e)(1), 273.14(b)(3); 218-RICR-20-00-1 sections 1.3.4(A), 1.7(D)(1)),
recorded by the worker as held or missed. docs/architecture/snap-determination.md#the-interview
"""

from datetime import date
from typing import Any

import pytest
from httpx import Response
from sqlalchemy import select

from app.models.facts import PersonFact
from app.services import snap_determinations
from tests.test_snap_determinations import (
    URL,
    Body,
    Family,
    _again,
    _prove_income,
    _urgent,
    family,
    registered,
    reviewed,
)

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db

HELD = {"outcome": "held", "on": "2026-11-20", "method": "telephone"}


def _record(family: Family, answers: Body, **more: Any) -> Response:
    body = {"answers": answers, "reported_on": "2026-11-20"} | more
    return family.api.post(
        f"{URL}/{family.application}/interview", json=body, headers=family.worker
    )


def _interviews(family: Family) -> list[Body]:
    response = family.api.get(f"{URL}/{family.application}/records", headers=family.worker)
    assert response.status_code == 200, response.text
    return [r for r in response.json()["records"] if r["kind"] == "interview"]


def _problem(response: Response) -> tuple[int, str, list[Any]]:
    (problem,) = response.json()["detail"]
    return response.status_code, problem["type"], problem["loc"]


def test_an_approval_waits_for_the_interview_and_says_where_to_record_it(family: Family) -> None:
    family.file().complete(interviewed=False)
    shown = family.determine()
    assert (shown["outcome"], family.needed(shown)) == ("unknown", {("interview", "ana")})
    (fact,) = shown["facts_needed"]
    assert [(a["request"], a["person_id"]) for a in fact["answer_with"]] == [("interview", None)]
    assert family.eligible() == {}

    response = _record(family, HELD)
    assert response.status_code == 200, response.text
    (record,) = _interviews(family)
    assert (record["person_id"], record["answers"]) == (None, HELD)
    assert (record["source"], record["verification"]) == ("caseworker", "verified")
    assert family.determine()["outcome"] == "pass"


def test_a_missed_interview_is_no_interview_until_one_is_held(family: Family) -> None:
    """273.2(e)(3): the household reschedules it. Each interview is a record of its own."""
    family.file().complete(interviewed=False)
    assert _record(family, HELD | {"outcome": "missed", "on": "2026-11-10"}).status_code == 200
    assert family.read().interview is not None
    assert family.read().interview.missed_on == date(2026, 11, 10)  # type: ignore[union-attr]
    assert family.needed(family.determine()) == {("interview", "ana")}
    assert _record(family, HELD).status_code == 200
    assert len(_interviews(family)) == 2
    interview = family.read().interview
    assert interview is not None
    assert (interview.held_on, interview.missed_on) == (date(2026, 11, 20), None)
    assert family.determine()["outcome"] == "pass"


def test_a_wrong_record_is_corrected_by_its_version(family: Family) -> None:
    family.file().complete(interviewed=False)
    _record(family, HELD)
    (record,) = _interviews(family)
    assert (
        _record(family, HELD | {"method": "in_person"}, version=record["version"]).status_code
        == 200
    )
    (corrected,) = _interviews(family)
    assert (corrected["record_id"], corrected["answers"]["method"]) == (
        record["record_id"],
        "in_person",
    )
    stale = _record(family, HELD, version=record["version"])
    assert _problem(stale) == (409, "record_changed", ["body", "version"])


@pytest.mark.parametrize(
    ("answers", "more", "expected"),
    [
        (HELD | {"on": "2026-11-03"}, {}, (422, "invalid_date", ["body", "answers", "on"])),
        (
            HELD,
            {"source": "document", "verified": True},
            (422, "answers_conflict", ["body", "source"]),
        ),
    ],
    ids=["before filing", "with proof"],
)
def test_what_is_refused(
    family: Family, answers: Body, more: Body, expected: tuple[int, str, list[Any]]
) -> None:
    """Held on or after the day it was filed (November 4); the worker's own record, without
    proof."""
    family.file().complete(interviewed=False)
    assert _problem(_record(family, answers, **more)) == expected
    assert _interviews(family) == []


def test_another_application_s_interview_does_not_count(family: Family) -> None:
    """Applying again, the household is interviewed again (273.14(b)(3); RICR 1.7(D)(1))."""
    family.file().complete().determine()
    before = family.application
    _again(family, date(2026, 12, 2))
    assert family.read().interview is not None
    assert family.application != before


def test_expedited_service_does_not_wait_for_the_interview(family: Family) -> None:
    """273.2(i)(3)(iii); RICR 1.3.9(C): not when the household cannot be reached."""
    _urgent(family)
    for row in _interview_rows(family):
        family.facts.facts.retract(row.fact_id)
    family.session.commit()
    shown = family.determine()
    assert (shown["outcome"], shown["values"]["expedited"]) == ("pass", True)
    assert ("interview", "ana") in family.needed(shown)  # still owed, for the full period
    _prove_income(family)
    assert family.needed(family.determine()) == {("interview", "ana")}


def test_an_esap_household_applying_again_is_told_no_interview_is_needed(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RICR 1.24.4(A): when its last period was ESAP's."""
    family.file().complete().determine()
    _again(family, date(2026, 12, 2))
    interview = family.read().interview
    assert interview is not None and interview.esap_renewed is False  # a simplified period
    esap = {"certification_type": "esap"}
    monkeypatch.setattr(snap_determinations, "conclusions", lambda row: esap)
    interview = family.read().interview
    assert interview is not None and interview.esap_renewed is True


def _interview_rows(family: Family) -> list[PersonFact]:
    return list(
        family.session.scalars(
            select(PersonFact).where(
                PersonFact.fact_type_code == "snap_interview",
                PersonFact.attributes["application_id"].astext == family.application,
            )
        )
    )
