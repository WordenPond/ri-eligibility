"""The mid-certification reminder letter of a household certified as migrant or seasonal
farmworkers (218-RICR-20-00-1 sections 1.7(C)(3), 1.13.1(A)(1)(e); #45): written on request,
given only in the 12th month of the period, listed on the task list until it is.
docs/architecture/snap-recertification.md#the-migrant-reminder-letter"""

import uuid
from datetime import date
from typing import Any

import pytest
from httpx import Response

from app.models.determinations import Determination
from app.models.notices import NoticeDelivery
from app.services.snap_clock import SnapClock
from tests.test_snap_determinations import (
    NOT_ENROLLED,
    URL,
    Body,
    Family,
    family,
    registered,
    reviewed,
)

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


def _farmworkers(family: Family) -> Body:
    """Ana's household, approved from November 2026 as migrant or seasonal farmworkers: certified
    for 24 months, through October 2028, so its letter is sent in October 2027."""
    family.file()
    family.at_home()
    family.numbers()
    family.answer("snap_disqualification", {"disqualifications": []})
    family.answer("student_status", NOT_ENROLLED, "ana", "ben")
    family.answer("snap_household", {"farmworker": True}, "ana")
    family.interviewed()
    family.verify()
    shown = family.determine()
    assert shown["outcome"] == "pass", shown
    assert shown["values"]["certification_type"] == "migrant"
    return shown


def _letter(family: Family, language: str = "en") -> Response:
    url = f"{URL}/{family.application}/migrant-reminder"
    return family.api.get(url, params={"language": language}, headers=family.worker)


def _give(family: Family, **extra: Any) -> Response:
    url = f"{URL}/{family.application}/migrant-reminder/given"
    body = {"language": "en", "method": "by_mail", **extra}
    return family.api.post(url, json=body, headers=family.worker)


def _reminders(family: Family) -> list[Body]:
    response = family.api.get("/v1/tasks", headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()["reminders"]  # type: ignore[no-any-return]


def test_the_letter_reminds_the_household_to_report_changes(family: Family) -> None:
    _farmworkers(family)
    response = _letter(family)
    assert response.status_code == 200, response.text
    out = response.json()
    assert (out["kind"], out["effective_on"]) == ("migrant_reminder", None)
    assert out["title"] == "A reminder from SNAP to tell us about changes"
    assert [s["id"] for s in out["sections"]] == ["migrant_reminder", "reporting", "help"]
    said = " ".join(p["text"] for s in out["sections"] for p in s["passages"])
    assert "halfway through its certification period" in said
    assert "which ends on October 31, 2028" in said
    assert "within 10 days of learning of it" in said
    spanish = _letter(family, "es").json()
    assert "31 de octubre de 2028" in spanish["sections"][0]["passages"][0]["text"]


def test_it_is_given_only_in_the_twelfth_month(family: Family) -> None:
    """RICR 1.13.1(A)(1)(e): on or about the 15th day of the 12th month of the certification."""
    _farmworkers(family)
    response = _give(family)
    assert response.status_code == 422, response.text
    assert "from October 1, 2027 through October 31, 2027" in response.json()["detail"][0]["msg"]
    listed = family.api.get(
        f"{URL}/{family.application}/migrant-reminder/given", headers=family.worker
    )
    assert listed.status_code == 200 and listed.json() == []


def test_only_farmworkers_get_it(family: Family) -> None:
    family.file().complete().determine()
    response = _letter(family)
    assert response.status_code == 409, response.text
    assert response.json()["detail"][0]["type"] == "not_migrant"


def test_it_waits_on_the_task_list_in_its_month(
    family: Family, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listed in October 2027, until a letter is recorded as given in that month."""
    shown = _farmworkers(family)
    assert _reminders(family) == []  # December 2026: not its month
    monkeypatch.setattr(SnapClock, "today", lambda self: date(2027, 10, 10))
    [row] = _reminders(family)
    assert (row["application_id"], row["kind"], row["due"]) == (
        family.application,
        "snap",
        "2027-10-15",
    )
    assert row["person_id"] == str(family.ids["ana"]) and row["given_name"]

    decision = family.session.get(Determination, uuid.UUID(shown["determination_id"]))
    assert decision is not None
    family.session.add(
        NoticeDelivery(
            determination_id=decision.id,
            person_id=decision.person_id,
            other_person_ids=list(decision.other_person_ids),
            language="en",
            wording_version=1,
            kind="migrant_reminder",
            method="by_mail",
            given_on=date(2027, 10, 12),
            effective_on=None,
            created_by="test",
        )
    )
    family.session.commit()
    assert _reminders(family) == []
