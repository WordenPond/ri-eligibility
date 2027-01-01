"""An income, a bill or a resource that begins or ends after the application (#182):
docs/architecture/snap-answers.md."""

import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from tests.clock import next_month, today
from tests.test_snap_determinations import FILED, URL, Body, Family, family, registered
from tests.test_snap_determinations import reviewed as reviewed

__all__ = ["family", "registered", "reviewed"]  # the fixtures

pytestmark = pytest.mark.db


def proved_today() -> dict[str, Any]:
    return {"source": "document", "verified": True, "reported_on": today().isoformat()}


def _post(family: Family, path: str, body: Body, status: int = 200) -> Any:
    response = family.api.post(
        f"{URL}/{family.application}/{path}", json=body, headers=family.worker
    )
    assert response.status_code == status, response.text
    return response.json()


def _records(family: Family, on: str | None = None) -> list[Body]:
    url = f"{URL}/{family.application}/records" + (f"?on={on}" if on else "")
    response = family.api.get(url, headers=family.worker)
    assert response.status_code == 200, response.text
    return response.json()["records"]  # type: ignore[no-any-return]


def _of(family: Family, kind: str, on: str | None = None) -> list[Body]:
    return [r for r in _records(family, on) if r["kind"] == kind]


def _new_job(family: Family, **changes: Any) -> Body:
    """Ben starts a job today, paying 100 a month, as his pay stub shows."""
    answers = {
        "person_id": str(family.ids["ben"]),
        "type": "wages",
        "amount": "100",
        "frequency": "monthly",
    }
    body = {"answers": answers, "changed_on": today().isoformat(), **proved_today()} | changes
    (record,) = _post(family, "income", body)["records"]
    return record  # type: ignore[no-any-return]


def _gross(shown: Body) -> Decimal:
    return Decimal(shown["values"]["gross_income"])


# -- added ----------------------------------------------------------------------------------------


def test_a_new_job_counts_from_the_month_after_it_began(family: Family) -> None:
    first = family.file().complete().determine()
    record = _new_job(family)
    assert (record["valid_from"], record["counts"]) == (today().isoformat(), False)
    assert record["verification"] == "verified"
    assert record["answers"]["amount"] == "100.00"

    later = family.determine(month=next_month().isoformat())
    assert later["outcome"] == "pass", later["facts_needed"]
    assert _gross(later) == _gross(first) + 100
    assert record["record_id"] not in str(first["trace"])


def test_an_income_left_off_the_application_counts_from_the_start(family: Family) -> None:
    family.file().complete()
    record = _new_job(family, changed_on=None)
    assert (record["valid_from"], record["counts"]) == (FILED.isoformat(), True)
    shown = family.determine()
    assert shown["outcome"] == "pass", shown["facts_needed"]
    assert _gross(shown) == 3200


def test_an_added_income_is_corrected_on_its_own_first_day(family: Family) -> None:
    family.file().complete()
    record = _new_job(family)
    url = f"income/{record['record_id']}"
    body = {"answers": {"amount": "550"}, "version": record["version"], **proved_today()}
    (fixed,) = _post(family, url, body)["records"]
    assert (fixed["record_id"], fixed["valid_from"]) == (record["record_id"], today().isoformat())
    assert fixed["answers"]["amount"] == "550.00"
    assert len(_of(family, "income", today().isoformat())) == 2  # Ana's wages, and this


def test_a_new_bill_and_a_new_resource(family: Family) -> None:
    family.file().complete()
    ben = str(family.ids["ben"])
    bill = {"paid_by": ben, "type": "medical", "amount": "80", "frequency": "monthly"}
    body = {"answers": bill, "changed_on": today().isoformat(), **proved_today()}
    (added,) = _post(family, "expenses", body)["records"]
    assert (added["person_id"], added["answers"]["type"]) == (ben, "medical")

    owners = [{"person_id": ben, "share": "1", "can_access": False}]
    thing = {"type": "savings", "value": "900", "owed": "0", "owners": owners}
    body = {"answers": thing, "changed_on": today().isoformat(), **proved_today()}
    records = _post(family, "resources", body)["records"]
    (resource,) = [r for r in records if r["kind"] == "resources"]
    assert resource["answers"]["owners"] == [{"person_id": ben, "share": "1", "can_access": False}]
    assert resource["valid_from"] == today().isoformat()
    assert len(_of(family, "resources")) == 1  # on the application date only Ana's savings


# -- ended ----------------------------------------------------------------------------------------


def test_an_income_that_ends_stops_counting_the_month_after(family: Family) -> None:
    first = family.file().complete().determine()
    (wages,) = _of(family, "income")
    end = {
        "version": wages["version"],
        "ended_on": today().isoformat(),
        "reported_on": today().isoformat(),
    }
    (ended,) = _post(family, f"income/{wages['record_id']}/end", end)["records"]
    assert ended["valid_to"] == today().isoformat()
    assert ended["verification"] == wages["verification"]  # what was so stays proved
    assert _of(family, "income", today().isoformat()) == []

    later = family.determine(month=next_month().isoformat())
    assert _gross(later) == 0 < _gross(first)


def test_a_resource_ends_with_all_its_owners(family: Family) -> None:
    family.file().complete()
    (savings,) = _of(family, "resources")
    end = {
        "version": savings["version"],
        "ended_on": today().isoformat(),
        "reported_on": today().isoformat(),
    }
    records = _post(family, f"resources/{savings['record_id']}/end", end)["records"]
    assert {r["valid_to"] for r in records} == {today().isoformat()}
    assert {r["kind"] for r in records} == {"resources", "resource-ownership"}
    assert _of(family, "resources", today().isoformat()) == []


@pytest.mark.parametrize(
    ("ended_on", "version", "problem", "status"),
    [
        (lambda: FILED, True, "ended_before_it_began", 422),
        (today, False, "record_changed", 409),
    ],
)
def test_an_end_that_can_not_be_so_is_refused(
    family: Family, ended_on: Callable[[], date], version: bool, problem: str, status: int
) -> None:
    family.file()
    (bill,) = [r for r in _of(family, "expenses") if r["answers"]["type"] == "rent"]
    end = {
        "version": bill["version"] if version else str(uuid.uuid4()),
        "ended_on": ended_on().isoformat(),
        "reported_on": today().isoformat(),
    }
    found = _post(family, f"expenses/{bill['record_id']}/end", end, status)
    assert found["detail"][0]["type"] == problem


def test_something_ended_can_not_end_again(family: Family) -> None:
    family.file()
    (bill,) = [r for r in _of(family, "expenses") if r["answers"]["type"] == "rent"]
    end = {
        "version": bill["version"],
        "ended_on": today().isoformat(),
        "reported_on": today().isoformat(),
    }
    (ended,) = _post(family, f"expenses/{bill['record_id']}/end", end)["records"]
    again = {**end, "version": ended["version"]}
    found = _post(family, f"expenses/{bill['record_id']}/end", again, 422)
    assert found["detail"][0]["type"] == "answers_conflict"


@pytest.mark.parametrize(
    ("changes", "problem", "status"),
    [
        ({"type": "foster_care"}, "answer_needed", 422),
        ({"frequency": "hourly"}, "answer_needed", 422),
        ({"business_expenses": "10"}, "answers_conflict", 422),
        ({"person_id": str(uuid.uuid4())}, None, 404),
    ],
)
def test_an_income_that_can_not_be_so_is_refused(
    family: Family, changes: Body, problem: str | None, status: int
) -> None:
    family.file()
    answers = {"person_id": str(family.ids["ben"]), "type": "wages", "amount": "5"}
    body = {"answers": answers | {"frequency": "monthly"} | changes, **proved_today()}
    found = _post(family, "income", body, status)
    if problem:
        assert found["detail"][0]["type"] == problem
    assert len(_of(family, "income")) == 1
