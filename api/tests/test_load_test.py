"""The load test's own tool (docs/architecture/load-test.md): what it refuses, and that a copy is
another household and still one the database accepts."""

import json
import re
import uuid
from datetime import date
from pathlib import Path

import pytest
from pydantic import PostgresDsn

from app.core.config import Settings, get_settings
from app.core.crypto import FieldCipher
from app.models.person import IdentifierType
from app.services.identifiers import is_synthetic_ssn
from app.services.person import identifier_context
from loadtest import copies, office
from loadtest.examples import columns, tables

LOW, HIGH = "10000000-0000-4000-a000-000000000000", "20000000-0000-4000-a000-000000000000"
TODAY = date(2026, 12, 28)


def settings(database: str) -> Settings:
    url = f"postgresql://rie:x@localhost:5432/{database}"
    return get_settings().model_copy(update={"migration_database_url": PostgresDsn(url)})


def test_it_runs_on_its_own_database_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("rie", "rie_test", "rie_load_2"):
        monkeypatch.setattr(office, "get_settings", lambda name=name: settings(name))
        with pytest.raises(office.NotTheLoadTestError):
            office.owner_dsn()
    monkeypatch.setattr(office, "get_settings", lambda: settings("rie_load"))
    assert office.owner_dsn().endswith("/rie_load")


def test_the_social_security_numbers_are_synthetic_and_never_the_same() -> None:
    numbers = [*range(30_000), 3_000_000, 9_999 * 49 * 100 - 1]
    made = [copies.ssn(n) for n in numbers]
    assert len(set(made)) == len(made)
    assert all(is_synthetic_ssn(m) and m[5:] != "0000" for m in made)
    with pytest.raises(ValueError, match="no more synthetic"):
        copies.ssn(9_999 * 49 * 100)


def test_months_back_keeps_to_the_end_of_a_shorter_month() -> None:
    assert copies.months_back(date(2026, 12, 31), 1) == date(2026, 11, 30)
    assert copies.months_back(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert copies.months_back(date(2026, 1, 5), 1) == date(2025, 12, 5)


def _row(table: str, **values: str) -> str:
    names = {t.name: columns(t) for t in tables()}[table]
    return "\t".join(values.get(n, "\\N") for n in names) + "\n"


@pytest.fixture
def cast(tmp_path: Path) -> copies.Cast:
    """A couple, the lower id first as the database wants, at one address."""
    rows = {
        "person": _row("person", id=LOW) + _row("person", id=HIGH),
        "address": _row("address", id=LOW, line1="12 Demo Ct", normalized_key="12 DEMO CT|X"),
        "person_name": _row("person_name", person_id=LOW, given_name="Q", family_name="Q"),
        "person_identifier": "".join(
            _row("person_identifier", person_id=i, id_type="ssn") for i in (LOW, HIGH)
        ),
        "relationship": _row("relationship", from_person_id=LOW, to_person_id=HIGH),
        "application": _row("application", applicant_person_id=LOW, application_date="2026-12-03"),
    }
    said = {"name": "couple", "weight": 1, "open": False, "renewal_due": None, "applications": 1}
    (tmp_path / "examples.json").write_text(json.dumps([said | {"rows": rows}]))
    [found] = copies.casts(tmp_path, TODAY)
    return found


def test_a_copy_is_another_household_with_everything_still_joined(cast: copies.Cast) -> None:
    cipher = FieldCipher()
    people: set[str] = set()
    for number in range(40):
        made = copies.copy_of(cast, number, cipher)
        first, second = [r.split("\t") for r in made["person"].splitlines()]
        low = next(v for v in first if re.fullmatch(r"[0-9a-f-]{36}", v))
        high = next(v for v in second if re.fullmatch(r"[0-9a-f-]{36}", v))
        assert uuid.UUID(low) < uuid.UUID(high)
        assert {low, high}.isdisjoint(people)
        people |= {low, high}
        assert low in made["relationship"] and high in made["relationship"]
        assert low in made["application"] and "Q" not in made["person_name"].split("\t")
        assert f"\t{number + 1} Demo Ct\t" in f"\t{made['address']}\t"
        assert f"{number + 1} DEMO CT|X" in made["address"]
        table = next(t for t in tables() if t.name == "person_identifier")
        one = dict(
            zip(columns(table), made["person_identifier"].splitlines()[0].split("\t"), strict=True)
        )
        context = identifier_context(uuid.UUID(low), IdentifierType.SSN)
        value = cipher.decrypt(one["value_ciphertext"], context)
        assert value == copies.ssn(number * copies.MOST_PEOPLE)
        assert one["last4"] == value[-4:]


def test_the_same_number_is_always_the_same_household(cast: copies.Cast) -> None:
    def person(number: int) -> str:
        return copies.copy_of(cast, number, FieldCipher())["person"]

    assert person(5) == person(5) != person(6)
    assert copies.chosen([cast], 5) is cast
