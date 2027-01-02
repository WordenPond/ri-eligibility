"""The PolicyEngine-US oracle (#26): translation, comparison, report and the AGPL boundary.

No test here starts PolicyEngine. ``policyengine_response.json`` is one answer its container
(us-2.239.23) gave for a golden case, recorded so the shape we read is the shape it sends.
"""

import ast
import copy
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.golden import GoldenCase, load_cases
from app.oracle import __main__ as command
from app.oracle import policyengine as oracle
from app.oracle.policyengine import (
    Answer,
    HttpCalculator,
    OracleError,
    UntranslatableError,
    answer,
    compare,
    household,
    known_divergences,
    ours,
    theirs,
)

RECORDED = json.loads((Path(__file__).parent / "policyengine_response.json").read_text())
APP = Path(oracle.__file__).resolve().parents[1]
COVERAGE = [c for c in load_cases() if c.rule == oracle.RULE]


def case(name: str) -> GoldenCase:
    return next(c for c in COVERAGE if c.name.startswith(name))


def changed(base: GoldenCase, **facts: Any) -> GoldenCase:
    """The case with its input changed: ``facts`` are merged into ``input``."""
    data = copy.deepcopy(base.model_dump())
    data["input"] |= facts
    return GoldenCase.model_validate(data)


class Fake:
    """A calculator that answers every applicant with ``reply(body)``."""

    def __init__(self, reply: Callable[[dict[str, Any]], tuple[Any, ...]]) -> None:
        self.reply = reply
        self.bodies: list[dict[str, Any]] = []

    def calculate(self, body: dict[str, Any]) -> dict[str, Any]:
        self.bodies.append(body)
        eligible, category, level, *chip = self.reply(body)
        people = {
            name: {
                "is_medicaid_eligible": {year: eligible},
                "medicaid_category": {year: category},
                "medicaid_income_level": {year: level},
                "chip_category": {year: chip[0] if chip else "NONE"},
            }
            for name, person in body["household"]["people"].items()
            for year in person["age"]
        }
        return {
            "status": "ok",
            "result": {"people": people},
            "policyengine_bundle": {"model_version": "9.9.9"},
        }


def test_nothing_imports_policyengine() -> None:
    """The AGPL boundary (ADR 0006, docs/licensing.md): PolicyEngine is reached over HTTP only."""
    found = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            found += [f"{path}: {n}" for n in names if n.split(".")[0].startswith("policyengine")]
    assert found == []
    for lock in ("requirements.lock", "requirements-dev.lock", "pyproject.toml"):
        assert "policyengine" not in (APP.parent / lock).read_text().lower()


def test_a_golden_case_becomes_the_household_policyengine_was_sent() -> None:
    sent = household(case("A child at 145% FPL"))
    assert sent == RECORDED["request"]
    people = sent["household"]["people"]
    assert people["dad"] == {"age": {"2026": 41}, "employment_income": {"2026": 48000.0}}
    assert people["kid2"]["is_medicaid_eligible"] == {"2026": None}
    assert sent["household"]["tax_units"] == {
        "tax_unit_dad": {
            "members": ["dad", "mom", "kid1", "kid2"],
            "cohabitating_spouses": {"2026": True},
        }
    }
    assert people["kid2"]["chip_category"] == {"2026": None}
    assert sent["household"]["marital_units"]["marital_unit_dad"] == {"members": ["dad", "mom"]}
    assert sent["household"]["households"]["household"]["state_name"] == {"2026": "RI"}


def test_the_recorded_answer_is_read_for_the_applicant() -> None:
    found = answer(RECORDED["response"]["result"], case("A child at 145% FPL"))
    assert found == Answer(
        eligible=True,
        category="OLDER_CHILD",
        income_level=pytest.approx(1.45, abs=0.01),
        chip="NONE",
    )
    assert theirs(found) == "child" == ours(case("A child at 145% FPL"))


def test_income_pregnancy_and_medicare_are_sent_as_their_inputs() -> None:
    base = case("A child at 145% FPL")
    income = copy.deepcopy(base.input["income"])
    income["household"]["people"][1]["expected_children"] = 2
    income["income"] = [
        {"person": "dad", "kind": "wages", "monthly_amount": 100},
        {"person": "dad", "kind": "wages", "monthly_amount": 50},
        {"person": "mom", "kind": "social_security", "monthly_amount": 10},
        {"person": "mom", "kind": "pension_taxable", "monthly_amount": 1},
    ]
    sent = household(changed(base, income=income, medicare=True))["household"]["people"]
    assert sent["dad"]["employment_income"] == {"2026": 1800.0}
    assert sent["mom"]["social_security"] == {"2026": 120.0}
    assert sent["mom"]["taxable_pension_income"] == {"2026": 12.0}
    assert sent["mom"]["is_pregnant"] == {"2026": True}
    assert sent["mom"]["current_pregnancies"] == {"2026": 2}
    assert sent["kid2"]["medicare_enrolled"] == {"2026": True}
    assert "medicare_enrolled" not in sent["dad"]


def test_people_filing_alone_are_their_own_tax_units() -> None:
    base = case("A child at 145% FPL")
    income = copy.deepcopy(base.input["income"])
    income["household"]["people"][0].pop("files_jointly_with")
    income["household"]["people"][1].pop("files_jointly_with")
    income["household"]["people"][3]["expects_to_be_claimed_by"] = "mom"
    units = household(changed(base, income=income))["household"]["tax_units"]
    assert units == {
        "tax_unit_dad": {"members": ["dad", "kid1"], "cohabitating_spouses": {"2026": True}},
        "tax_unit_mom": {"members": ["mom", "kid2"], "cohabitating_spouses": {"2026": True}},
    }
    income["household"]["relationships"] = []
    units = household(changed(base, income=income))["household"]["tax_units"]
    assert all("cohabitating_spouses" not in unit for unit in units.values())


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda i: i["household"]["people"][0].update(full_time_student=True), "full_time_student"),
        (lambda i: i["household"]["people"][0].update(age=None), "age unknown"),
        (
            lambda i: i.update(income=[{"person": "dad", "kind": "alimony", "monthly_amount": 1}]),
            "income alimony",
        ),
        (
            lambda i: i.update(
                income=[{"person": "dad", "kind": "wages", "amount": 1, "frequency": "weekly"}]
            ),
            "income frequency",
        ),
        (lambda i: i.update(tax_year=[{"person": "dad"}]), "tax_year"),
        (
            lambda i: i["household"].update(living_together=[["dad", "mom"]]),
            "not everyone in one home",
        ),
    ],
)
def test_a_fact_policyengine_has_no_place_for_is_never_guessed(
    change: Callable[[dict[str, Any]], None], why: str
) -> None:
    base = case("A child at 145% FPL")
    data = copy.deepcopy(base.model_dump())
    change(data["input"]["income"])
    with pytest.raises(UntranslatableError, match=why):
        household(GoldenCase.model_validate(data))


def test_other_rules_facts_and_months_are_not_translated() -> None:
    base = case("A child at 145% FPL")
    with pytest.raises(UntranslatableError, match="caretaker_relative"):
        household(changed(base, caretaker_relative=True))
    other = GoldenCase.model_validate(base.model_dump() | {"rule": "snap.eligibility"})
    with pytest.raises(UntranslatableError, match=r"rule snap\.eligibility"):
        household(other)
    dates = base.model_dump()["dates"] | {
        "benefit_month": None,
        "application_date": date(2026, 2, 1),
    }
    with pytest.raises(UntranslatableError, match="no benefit month"):
        household(GoldenCase.model_validate(base.model_dump() | {"dates": dates}))


def test_groups_are_compared_by_kind_and_non_magi_groups_are_no_magi_group() -> None:
    assert theirs(Answer(True, "YOUNG_CHILD", 1.0)) == "child"
    assert theirs(Answer(True, "PARENT", 1.0)) == "parent"
    assert theirs(Answer(True, "SSI_RECIPIENT", 0.5)) == "fail"
    assert theirs(Answer(False, "NONE", 3.0)) == "fail"
    assert theirs(Answer(True, "YOUNG_ADULT", 1.0)) == "young_adult"
    assert theirs(Answer(False, "NONE", 2.55, "PREGNANT_STANDARD")) == "pregnant"
    assert theirs(Answer(False, "NONE", 2.0, "CHILD")) == "child"
    assert theirs(Answer(True, "SSI_RECIPIENT", 0.5, "CHILD")) == "child"
    assert ours(case("A child at 145% FPL")) == "child"
    assert ours(case("An adult a cent over 138% FPL")) == "fail"
    assert ours(case("Whether an adult has Medicare must be known")) is None


def test_the_report_tells_agreement_known_and_unexplained_differences_and_skips() -> None:
    child = case("A child at 145% FPL")
    adult = case("An adult a cent over 138% FPL")
    pregnant = case("A pregnant woman at 255% FPL")
    fake = Fake(
        lambda body: (
            True,
            "OLDER_CHILD" if "kid2" in body["household"]["people"] else "ADULT",
            1.38,
        )
    )
    cases = [child, adult, pregnant, case("Whether an adult has Medicare"), case("A grandmother")]
    report = compare([*cases, _other_rule()], fake, {adult.id: "PolicyEngine rounds"})

    assert report.model_version == "9.9.9"
    assert [(c.ours, c.theirs, c.known) for c in report.compared] == [
        ("child", "child", None),
        ("fail", "adult", "PolicyEngine rounds"),
        ("pregnant", "adult", None),
    ]
    assert [c.case for c in report.unexplained()] == [pregnant.id]
    assert [why for _, why in report.skipped] == ["expects unknown", "caretaker_relative"]
    assert len(fake.bodies) == 3

    text = report.markdown()
    assert "PolicyEngine-US 9.9.9" in text
    assert "3 cases compared: 1 agree, 1 differ as expected, 1 differ unexplained" in text
    assert f"| {adult.id} | fail | adult | ADULT | 1.38 | PolicyEngine rounds |" in text
    assert f"- {case('A grandmother').id}: caretaker_relative" in text


def test_a_report_with_nothing_to_show_says_so() -> None:
    report = compare([case("A child at 145% FPL")], Fake(lambda _: (True, "OLDER_CHILD", None)), {})  # type: ignore[arg-type,return-value]
    text = report.markdown()
    assert "1 cases compared: 1 agree, 0 differ as expected, 0 differ unexplained" in text
    assert "| Case |" not in text and "Skipped:" not in text


def test_a_chip_answer_is_the_same_group_and_the_report_shows_it() -> None:
    pregnant, adult = case("A pregnant woman at 255% FPL"), case("An adult a cent over 138% FPL")
    chip = compare([pregnant], Fake(lambda _: (False, "NONE", 2.55, "PREGNANT_STANDARD")), {})
    assert [(c.ours, c.theirs, c.category) for c in chip.compared] == [
        ("pregnant", "pregnant", "NONE, CHIP PREGNANT_STANDARD")
    ]
    child = compare([adult], Fake(lambda _: (False, "NONE", 1.4, "CHILD")), {})
    assert f"| {adult.id} | fail | child | NONE, CHIP CHILD | 1.40 |  |" in child.markdown()


def _other_rule() -> GoldenCase:
    return next(c for c in load_cases() if c.rule != oracle.RULE)


def test_every_known_divergence_names_a_case_and_why(tmp_path: Path) -> None:
    listed = known_divergences()
    ids = {c.id for c in COVERAGE}
    assert all(name in ids and why.strip() for name, why in listed.items())
    path = tmp_path / "known.yaml"
    path.write_text("- {case: 'a::b', why: 'a reason'}\n")
    assert known_divergences(path) == {"a::b": "a reason"}


def test_the_container_is_asked_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[str, Any]] = []

    def post(url: str, json: Any, timeout: float) -> httpx.Response:
        asked.append((url, json))
        return httpx.Response(200, json={"status": "ok", "result": {}})

    monkeypatch.setattr(oracle.httpx, "post", post)
    assert HttpCalculator("http://pe:8080/").calculate({"household": {}}) == {
        "status": "ok",
        "result": {},
    }
    assert asked == [("http://pe:8080/us/calculate", {"household": {}})]


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (
            httpx.Response(400, json={"status": "error", "errors": ["Variable `x`"]}),
            "PolicyEngine refused",
        ),
        (httpx.Response(200, json={"status": "error", "errors": None}), "PolicyEngine refused"),
    ],
)
def test_a_refusal_is_an_error(
    monkeypatch: pytest.MonkeyPatch, response: httpx.Response, message: str
) -> None:
    monkeypatch.setattr(oracle.httpx, "post", lambda *a, **k: response)
    with pytest.raises(OracleError, match=message):
        HttpCalculator("http://pe:8080").calculate({})


def test_an_unreachable_container_is_an_error_that_names_nobody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def post(*_: Any, **__: Any) -> httpx.Response:
        raise httpx.ConnectError("secret detail")

    monkeypatch.setattr(oracle.httpx, "post", post)
    with pytest.raises(OracleError) as raised:
        HttpCalculator("http://pe:8080").calculate({})
    assert str(raised.value) == "PolicyEngine could not be reached: ConnectError"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    def set_flag(on: bool) -> None:
        monkeypatch.setenv("POLICYENGINE_ORACLE", "true" if on else "false")
        command.get_settings.cache_clear()

    yield set_flag  # type: ignore[misc]
    command.get_settings.cache_clear()


def test_the_command_does_nothing_while_the_flag_is_off(
    settings: Callable[[bool], None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings(False)
    monkeypatch.setattr(command, "HttpCalculator", lambda url: pytest.fail("asked PolicyEngine"))
    assert command.main([]) == 0
    assert "oracle is off" in capsys.readouterr().out


def test_the_command_writes_the_report_and_fails_nothing_on_differences(
    settings: Callable[[bool], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings(True)
    urls: list[str] = []

    def calculator(url: str) -> Fake:
        urls.append(url)
        return Fake(lambda _: (False, "NONE", 9.0))

    monkeypatch.setattr(command, "HttpCalculator", calculator)
    out = tmp_path / "report.md"
    assert command.main([str(out)]) == 0
    assert urls == ["http://policyengine:8080"]
    assert out.read_text().startswith("# PolicyEngine-US oracle report")
    assert "differ unexplained" in capsys.readouterr().out
    assert command.main([]) == 0
    assert capsys.readouterr().out.startswith("# PolicyEngine-US oracle report")


def test_the_command_fails_only_when_policyengine_cannot_be_asked(
    settings: Callable[[bool], None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings(True)

    class Down:
        def __init__(self, url: str) -> None: ...

        def calculate(self, body: dict[str, Any]) -> dict[str, Any]:
            raise OracleError("PolicyEngine could not be reached: ConnectError")

    monkeypatch.setattr(command, "HttpCalculator", Down)
    assert command.main([]) == 1
    assert "could not be reached" in capsys.readouterr().err
    assert command.main(["a", "b"]) == 2
    assert "usage" in capsys.readouterr().err
