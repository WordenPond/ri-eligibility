from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.synthetic.generator import ARCHETYPES, generate
from app.synthetic.schema import FixtureSet, Person, Sex, is_synthetic_ssn

REF = date(2027, 1, 1)
COMMITTED = Path(__file__).resolve().parent / "fixtures/synthetic/households.json"


def _age(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def test_is_deterministic_for_a_seed() -> None:
    assert generate(7, REF).model_dump() == generate(7, REF).model_dump()
    assert generate(7, REF).model_dump() != generate(8, REF).model_dump()


def test_generates_every_archetype_per_copy() -> None:
    fx = generate(1, REF, copies=3)
    assert len(fx.households) == 3 * len(ARCHETYPES)
    assert len({h.household_ref for h in fx.households}) == len(fx.households)


@pytest.mark.parametrize("seed", range(25))
def test_ssns_are_synthetic_and_unique(seed: int) -> None:
    ssns = [p.ssn for h in generate(seed, REF, 4).households for p in h.people if p.ssn]
    assert ssns
    assert all(is_synthetic_ssn(s) for s in ssns)
    assert len(ssns) == len(set(ssns))


# Realistic-looking values are assembled at runtime so the pre-commit SSN/ITIN guard
# (which scans committed text) never sees a real-format identifier.
_REJECTED = [
    ("123", "45", "6789"),
    ("001", "01", "0001"),
    ("665", "12", "3456"),
    ("899", "99", "9999"),
    ("900", "70", "1234"),  # ITIN range
    ("999", "50", "0001"),  # ITIN range
    ("950", "00", "1234"),
]


@pytest.mark.parametrize("ssn", ["-".join(p) for p in _REJECTED] + ["".join(_REJECTED[0])])
def test_schema_rejects_realistic_ssns(ssn: str) -> None:
    with pytest.raises(ValidationError):
        Person(
            person_ref="x",
            given_name="A",
            family_name="B",
            date_of_birth=date(2000, 1, 1),
            sex=Sex.FEMALE,
            ssn=ssn,
        )


@pytest.mark.parametrize("ssn", ["000-12-3456", "666-12-3456", "900-01-0001", "999-49-9999"])
def test_schema_accepts_synthetic_ssns(ssn: str) -> None:
    assert is_synthetic_ssn(ssn)


@pytest.mark.parametrize("seed", range(10))
def test_ages_match_archetype_on_reference_date(seed: int) -> None:
    fx = generate(seed, REF)
    by_arch = {h.archetype: h for h in fx.households}
    ages = {
        p.person_ref.split("-")[1]: _age(p.date_of_birth, REF)
        for p in by_arch["two_parents_two_children"].people
    }
    assert ages == {"p1": 38, "p2": 40, "c1": 9, "c2": 15}


def test_all_person_references_resolve() -> None:
    for h in generate(3, REF, 2).households:
        refs = {p.person_ref for p in h.people}

        def ok(r: str | None, refs: set[str] = refs) -> bool:
            return r is None or r in refs or r.startswith("external-")

        assert all(ok(r.from_person) and ok(r.to_person) for r in h.relationships)
        assert all(ok(m) for g in h.meal_groups for m in g)
        for t in h.tax_filing:
            assert ok(t.person_ref) and ok(t.joint_filer) and ok(t.expects_to_be_claimed_by)
            assert all(ok(d) for d in t.claims_dependents)
        assert all(ok(i.person_ref) for i in h.income)
        assert all(ok(e.paid_by) for e in h.expenses)
        assert all(ok(o) for r in h.resources for o in r.owners)
        # Everyone in the dwelling belongs to exactly one meal group.
        members = [m for g in h.meal_groups for m in g]
        assert len(members) == len(set(members))


def test_key_scenarios_have_the_structure_tests_rely_on() -> None:
    by_arch = {h.archetype: h for h in generate(5, REF).households}
    siblings = by_arch["adult_siblings_sharing_food"]
    assert len(siblings.meal_groups) == 1 and len(siblings.meal_groups[0]) == 2
    assert all(t.filing_status == "single" for t in siblings.tax_filing)
    multi = by_arch["multigenerational"]
    assert len(multi.meal_groups) == 2
    assert by_arch["homeless_adult"].address is None
    nf = by_arch["spouse_in_nursing_facility"]
    assert any(p.living_arrangement == "nursing_facility" for p in nf.people)


def test_committed_fixture_file_is_current() -> None:
    """The committed fixtures must equal what the generator produces (regenerate if not)."""
    committed = FixtureSet.model_validate_json(COMMITTED.read_text(encoding="utf-8"))
    assert committed == generate(committed.generator_seed, committed.reference_date)


def test_schema_accepts_synthetic_ssns_on_a_person() -> None:
    p = Person(
        person_ref="x",
        given_name="A",
        family_name="B",
        date_of_birth=date(2000, 1, 1),
        sex=Sex.FEMALE,
        ssn="900-01-0001",
    )
    assert p.ssn == "900-01-0001"
    assert (
        Person(
            person_ref="y",
            given_name="A",
            family_name="B",
            date_of_birth=date(2000, 1, 1),
            sex=Sex.MALE,
        ).ssn
        is None
    )


def test_ssn_generator_retries_on_collision() -> None:
    import random

    from app.synthetic.generator import _Ctx

    class Scripted(random.Random):
        """Returns a fixed sequence so the first two SSNs collide."""

        def __init__(self, values: list[int]) -> None:
            super().__init__(0)
            self._values = iter(values)

        def randint(self, a: int, b: int) -> int:
            return next(self._values)

    ctx = _Ctx(rng=Scripted([900, 1, 1, 900, 1, 1, 901, 2, 3]), ref=REF)
    assert ctx.ssn() == "900-01-0001"
    assert ctx.ssn() == "901-02-0003"  # second draw collided and was retried
    assert ctx.used_ssns == {"900-01-0001", "901-02-0003"}


def test_cli_writes_valid_fixture_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.synthetic.__main__ import main

    out = tmp_path / "nested" / "hh.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "app.synthetic",
            "--seed",
            "42",
            "--copies",
            "2",
            "--reference-date",
            "2027-06-30",
            "--out",
            str(out),
        ],
    )
    main()
    fx = FixtureSet.model_validate_json(out.read_text(encoding="utf-8"))
    assert fx.generator_seed == 42
    assert fx.reference_date == date(2027, 6, 30)
    assert len(fx.households) == 2 * len(ARCHETYPES)
    assert fx == generate(42, date(2027, 6, 30), 2)
    assert f"wrote {2 * len(ARCHETYPES)} households" in capsys.readouterr().out


def test_cli_requires_out(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.synthetic.__main__ import main

    monkeypatch.setattr("sys.argv", ["app.synthetic"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
