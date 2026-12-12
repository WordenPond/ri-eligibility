"""Golden test cases: the format, the runner and the CLI (#25).

Toy rules in a private registry with made-up parameters; real cases arrive with program rules.
"""

import json
import sys
import textwrap
import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.db.temporal import EvidenceSource, VerificationStatus
from app.golden import (
    GOLDEN_DIR,
    GoldenError,
    load_cases,
    parse_file,
    repository_parameters,
    run_all,
)
from app.golden import __main__ as cli
from app.params import Citation, ParameterSet, ParameterValue, Provenance, Unit
from app.rules import (
    REGISTRY,
    Criterion,
    Outcome,
    Program,
    RelevantDate,
    RuleContext,
    RuleRegistry,
    load_rules,
    rule,
)

CITE = Citation(source="Test regulation 9.9", url="https://example.org/reg")


class Household(BaseModel):
    size: int
    gross_monthly_income: Decimal | None
    income_verified: bool = True
    resident: bool = True


def _registry() -> RuleRegistry:
    registry = RuleRegistry()

    @rule(
        id="toy.gross_income",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        reasons={"TOY-GROSS": "Income over the limit", "TOY-RES": "Not a resident"},
        registry=registry,
    )
    def gross_income(ctx: RuleContext, hh: Household) -> Criterion:
        """Gross income and residence"""
        status = VerificationStatus.VERIFIED if hh.income_verified else VerificationStatus.PENDING
        income = ctx.input(
            "gross_monthly_income",
            hh.gross_monthly_income,
            EvidenceSource.SELF_ATTESTED,
            verification=status,
            verify=True,
        )
        limit = ctx.parameter("toy.gross_limit")
        assert isinstance(limit.value, dict)
        within = ctx.compare(
            income,
            "<=",
            limit.value[str(hh.size)],
            label="Gross income test",
            reason_fail="TOY-GROSS",
        )
        resident = ctx.is_true(
            ctx.input("resident", hh.resident, EvidenceSource.SELF_ATTESTED),
            label="Residence",
            reason_fail="TOY-RES",
        )
        big_enough = ctx.compare(
            hh.size, ">=", ctx.parameter("toy.min_size"), label="Household size"
        )
        return ctx.all_of("Eligible", within, resident, big_enough)

    @rule(
        id="toy.two_inputs",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def two_inputs(ctx: RuleContext, a: Household, b: Household) -> Criterion:
        """Takes two households"""
        return Criterion("x", Outcome.PASS)

    @rule(
        id="toy.repeated",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def repeated(ctx: RuleContext, hh: Household) -> Criterion:
        """The same step label twice"""
        always = ctx.is_true(ctx.input("yes", True, EvidenceSource.SELF_ATTESTED), label="Check")
        resident = ctx.input("resident", hh.resident, EvidenceSource.SELF_ATTESTED)
        return ctx.any_of("Either", always, ctx.is_true(resident, label="Check"))

    @rule(
        id="toy.values",
        version=1,
        program=Program.SNAP,
        citation=CITE,
        effective=date(2020, 1, 1),
        relevant_date=RelevantDate.BENEFIT_MONTH,
        registry=registry,
    )
    def values(ctx: RuleContext, hh: Household) -> Criterion:
        """Establishes values of every kind"""
        seen = ctx.input("size", hh.size, EvidenceSource.SELF_ATTESTED)
        made = {
            "count": hh.size,
            "amount": Decimal("2.50"),
            "day": date(2026, 1, 1),
            "table": {"b": 1, "a": Decimal("2.0")},
            "members": {"y", "x"},
            "pair": ("x", 1),
            "reference": uuid.UUID(int=7),
            "flag": True,
        }
        return ctx.establish(
            "Values", *(ctx.derive(name, lambda _, v=v: v, seen) for name, v in made.items())
        )

    return registry


def _params(provenance: Provenance = Provenance.LLM_DRAFT) -> ParameterSet:
    limit = ParameterValue(
        parameter_id="toy.gross_limit",
        description="Toy gross monthly income limit by household size",
        unit=Unit.USD_PER_MONTH,
        start=date(2020, 1, 1),
        end=None,
        value={"1": Decimal("1000"), "2": Decimal("1350.50")},
        citation=CITE,
        provenance=provenance,
        approved_by="Test reviewer" if provenance is Provenance.REVIEWED else None,
    )
    min_size = ParameterValue(
        parameter_id="toy.min_size",
        description="Toy smallest household",
        unit=Unit.COUNT,
        start=date(2020, 1, 1),
        end=None,
        value=Decimal(1),
        citation=CITE,
        provenance=Provenance.REVIEWED,
        approved_by="Test reviewer",
    )
    return ParameterSet([limit, min_size], allow_drafts=True)


SOURCE = "source: {kind: worked_example, reference: Toy manual example 1}"


@pytest.fixture
def write(tmp_path: Path) -> Callable[..., Path]:
    def make(name: str, body: str) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body), encoding="utf-8")
        return path

    return make


def _case(name: str, income: str, expect: str, extra: str = "", **fields: str) -> str:
    lines = [
        f"  - name: {name}",
        "    dates: {benefit_month: 2026-01-01}",
        f"    input: {{size: {fields.get('size', '1')}, gross_monthly_income: {income}"
        f"{fields.get('more', '')}}}",
        f"    expect: {expect}",
        f"    {SOURCE}",
        "    provenance: llm-draft",
    ]
    return "\n".join(lines) + (f"\n{extra}" if extra else "") + "\n"


def _file(*cases: str, rule_id: str = "toy.gross_income") -> str:
    return f"rule: {rule_id}\ncases:\n" + "".join(cases)


def test_cases_that_match_the_rules_pass(write: Callable[..., Path], tmp_path: Path) -> None:
    write(
        "snap/gross.yaml",
        _file(
            _case("At the limit", "1000", "{outcome: pass, criteria: {Gross income test: pass}}"),
            _case(
                "A cent over, and not resident",
                "1000.01",
                "{outcome: fail, reason_codes: [TOY-RES, TOY-GROSS]}",  # any order
                more=", resident: false",
            ),
            _case("Two people, decimal limit", "1350.50", "{outcome: pass}", size="2"),
            _case("Income not reported", "null", "{outcome: unknown}"),
            _case(
                "Income awaiting verification",
                "900",
                "{outcome: pending_verification, criteria: {Residence: pass}}",
                more=", income_verified: false",
            ),
        ),
    )
    cases = load_cases(tmp_path)
    assert [c.id for c in cases][:2] == [
        "snap/gross.yaml::At the limit",
        "snap/gross.yaml::A cent over, and not resident",
    ]
    results = run_all(cases, _params(), _registry())
    assert [(r.passed, r.mismatches) for r in results] == [(True, [])] * 5
    assert results[0].drafts_used == ["toy.gross_limit"]
    assert results[0].trace is not None and results[0].trace.label == "Gross income and residence"
    reviewed = run_all(cases[:1], _params(Provenance.REVIEWED), _registry())
    assert reviewed[0].drafts_used == []


def test_mismatches_say_exactly_what_differed(write: Callable[..., Path], tmp_path: Path) -> None:
    write(
        "wrong.yaml",
        _file(
            _case(
                "Everything wrong",
                "5000",
                "{outcome: pass, reason_codes: [TOY-RES], "
                "criteria: {Gross income test: pass, Residence: fail, Work test: pass}}",
            ),
        ),
    )
    write(
        "repeated.yaml",
        _file(
            _case(
                "A label used twice must hold everywhere",
                "1",
                "{outcome: pass, criteria: {Check: pass}}",
                more=", resident: false",
            ),
            rule_id="toy.repeated",
        ),
    )
    repeated, result = run_all(load_cases(tmp_path), _params(), _registry())
    assert repeated.mismatches == ["criterion 'Check': expected pass, got fail, pass"]
    assert not result.passed
    assert result.mismatches == [
        "outcome: expected pass, got fail",
        "reason codes: expected ['TOY-RES'], got ['TOY-GROSS']",
        "criterion 'Gross income test': expected pass, got fail",
        "criterion 'Residence': expected fail, got pass",
        "criterion 'Work test': not in the explanation",
    ]


def test_cases_that_cannot_run_are_failures_not_crashes(
    write: Callable[..., Path], tmp_path: Path
) -> None:
    write(
        "broken.yaml",
        _file(
            _case("Unknown rule", "1", "{outcome: pass}", "    rule: toy.nope"),
            _case("Bad input", "lots", "{outcome: pass}"),
            _case(
                "Unknown parameter",
                "1",
                "{outcome: pass}",
                "    parameters: {toy.no_such: 1}",
            ),
            _case("Not a top-level rule", "1", "{outcome: pass}", "    rule: toy.two_inputs"),
            _case("Size with no limit", "1", "{outcome: pass}", size="7"),
        ),
    )
    results = run_all(load_cases(tmp_path), _params(), _registry())
    assert [r.passed for r in results] == [False] * 5
    assert [r.trace for r in results] == [None] * 5
    messages = [r.mismatches[0] for r in results]
    assert messages[0] == "could not run: unknown rule toy.nope"
    assert messages[1].startswith("could not run: 1 validation error for Household")
    assert messages[2] == "could not run: unknown parameter toy.no_such"
    assert messages[3] == "could not run: toy.two_inputs: a top-level rule takes one Pydantic model"
    assert messages[4] == "could not run: KeyError: '7'"


def test_parameter_overrides_test_logic_independently_of_the_figures(
    write: Callable[..., Path], tmp_path: Path
) -> None:
    write(
        "override.yaml",
        _file(
            _case("Usual limit", "1200", "{outcome: fail, reason_codes: [TOY-GROSS]}"),
            _case(
                "Raised limit",
                "1200",
                "{outcome: pass}",
                "    parameters: {toy.gross_limit: {1: 1200.00, 2: 1500}}",
            ),
            _case(
                "Smallest household raised",
                "10",
                "{outcome: fail, criteria: {Household size: fail}}",
                "    parameters: {toy.min_size: 2}",
            ),
        ),
    )
    results = run_all(load_cases(tmp_path), _params(), _registry())
    assert [(r.passed, r.mismatches) for r in results] == [(True, [])] * 3
    trace = results[1].trace
    assert trace is not None
    assert "1200 <= 1200.00" in [n.detail for n in trace.walk()]
    used = {p.parameter_id: p.value for n in trace.walk() for p in n.parameters}
    assert used == {
        "toy.gross_limit": {"1": Decimal("1200.00"), "2": Decimal("1500")},
        "toy.min_size": Decimal(1),
    }


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        (
            _file(_case("A", "1", "{outcome: pass}").replace("llm-draft", "reviewed")),
            "a reviewed case needs approved_by",
        ),
        (
            _file(_case("A", "1", "{outcome: pass}", "    approved_by: Someone")),
            "an llm-draft case cannot be approved",
        ),
        (_file(_case("A", "1", "{outcome: pass}"), _case("A", "2", "{outcome: fail}")), "unique"),
        (
            _file(_case("A", "1", "{outcome: pass}").replace("2026-01-01", "2026-01-15")),
            "benefit_month must be the first day of a month",
        ),
        (_file(_case("A", "1", "{outcome: maybe}")), "outcome"),
        (_file(_case("A", "1", "{outcome: pass}").replace(f"    {SOURCE}\n", "")), "source"),
        (_file(_case("A", "1", "{outcome: pass}", "    notes: extra")), "notes"),
        (_file(_case("A", "1", "{outcome: pass}"), rule_id="null"), "rule"),
        ("rule: toy.gross_income\ncases: []\n", "cases"),
        ("cases: [unclosed\n", "while parsing"),
        ("- just a list\n", "CaseFile"),
        ("y-shared: 1\n" + _file(_case("A", "1", "{outcome: pass}")), "y-shared"),
    ],
)
def test_invalid_case_files_are_refused(
    write: Callable[..., Path], tmp_path: Path, body: str, problem: str
) -> None:
    path = write("bad.yaml", body)
    with pytest.raises(GoldenError, match=problem) as caught:
        parse_file(path, tmp_path)
    assert str(caught.value).startswith("bad.yaml: ")


def test_loading_reports_every_bad_file_and_accepts_paths(
    write: Callable[..., Path], tmp_path: Path
) -> None:
    good = write("a/good.yaml", _file(_case("Good", "1", "{outcome: pass}")))
    write("a/more.yaml", _file(_case("More", "1", "{outcome: pass}")))
    write("b/bad1.yaml", "cases: 3\n")
    write("b/bad2.yaml", "rule: x\n")
    with pytest.raises(GoldenError) as caught:
        load_cases(tmp_path)
    assert [line.split(":")[0] for line in str(caught.value).splitlines() if ".yaml" in line] == [
        "b/bad1.yaml",
        "b/bad2.yaml",
    ]
    assert [c.name for c in load_cases(tmp_path, [good])] == ["Good"]
    assert [c.name for c in load_cases(tmp_path, [tmp_path / "a"])] == ["Good", "More"]
    case = load_cases(tmp_path, [good])[0]
    assert case.input == {"size": Decimal("1"), "gross_monthly_income": Decimal("1")}
    assert isinstance(case.input["gross_monthly_income"], Decimal)  # never float


def test_shared_anchors_and_files_outside_the_golden_folder(
    write: Callable[..., Path], tmp_path: Path
) -> None:
    # Keys starting "x-" hold YAML anchors several cases share; they are not cases.
    body = "x-shared:\n  income: &income 7\n" + _file(_case("A", "*income", "{outcome: pass}"))
    path = write("shared.yaml", body)
    (case,) = parse_file(path, tmp_path)
    assert case.input["gross_monthly_income"] == Decimal(7)
    assert case.file == "shared.yaml"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (case,) = parse_file(path, elsewhere)
    assert case.file == path.resolve().as_posix()


def test_the_repository_cases_all_pass() -> None:
    """Every case under api/golden/ agrees with the rules."""
    load_rules()
    results = run_all(load_cases(GOLDEN_DIR), repository_parameters(), REGISTRY)
    failures = {r.case.id: r.mismatches for r in results if not r.passed}
    assert failures == {}
    assert len(results) >= 15  # MAGI household composition (#28) onward
    assert (GOLDEN_DIR / "README.md").is_file()


def test_load_rules_imports_every_program_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "toyrules"
    (package / "snap").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "snap" / "__init__.py").write_text("", encoding="utf-8")
    (package / "snap" / "gross.py").write_text("LOADED = True\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert load_rules("toyrules") == ["toyrules.snap", "toyrules.snap.gross"]
    assert sys.modules["toyrules.snap.gross"].LOADED is True
    assert "app.rules.programs.magi.household" in load_rules()


def test_the_cli(
    write: Callable[..., Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "REGISTRY", _registry())
    monkeypatch.setattr(cli, "repository_parameters", _params)
    monkeypatch.setattr(cli, "GOLDEN_DIR", tmp_path)
    ok = write("ok.yaml", _file(_case("Passes", "10", "{outcome: pass}")))
    assert cli.main(["run", str(ok)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "PASS ok.yaml::Passes [llm-draft case] (draft parameters: toy.gross_limit)",
        "golden: 1 passed, 0 failed",
    ]
    write("no.yaml", _file(_case("Fails", "5000", "{outcome: pass}")))
    assert cli.main(["run"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "FAIL no.yaml::Fails [llm-draft case] (draft parameters: toy.gross_limit)",
        "  - outcome: expected pass, got fail",
        "  - reason codes: expected [], got ['TOY-GROSS']",
        "PASS ok.yaml::Passes [llm-draft case] (draft parameters: toy.gross_limit)",
        "golden: 1 passed, 1 failed",
    ]
    reviewed = write(
        "rev.yaml",
        _file(
            _case("Reviewed", "10", "{outcome: pass}").replace(
                "provenance: llm-draft", "provenance: reviewed\n    approved_by: Policy reviewer"
            )
        ),
    )
    monkeypatch.setattr(cli, "repository_parameters", lambda: _params(Provenance.REVIEWED))
    assert cli.main(["run", str(reviewed)]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "PASS rev.yaml::Reviewed"
    bad = write("bad.yaml", "cases: 3\n")
    assert cli.main(["run", str(bad)]) == 1
    assert "golden case files are invalid:\nbad.yaml:" in capsys.readouterr().err
    assert cli.main(["schema"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert {"name", "rule", "dates", "input", "expect", "source", "provenance"} <= set(
        schema["required"]
    )
    assert cli.main([]) == 2
    assert "usage: python -m app.golden" in capsys.readouterr().err


def test_expected_values_compare_as_plain_data(write: Callable[..., Path], tmp_path: Path) -> None:
    write(
        "values.yaml",
        _file(
            _case(
                "Matches",
                "1",
                "{outcome: pass, values: {count: 1.0, amount: 2.5, day: 2026-01-01, "
                "table: {a: 2, b: 1}, members: [x, y], pair: [x, 1], "
                "reference: 00000000-0000-0000-0000-000000000007, flag: true}}",
            ),
            _case(
                "Differs",
                "1",
                "{outcome: pass, values: {count: 2, members: [y, x], flag: false, absent: 1}}",
            ),
            rule_id="toy.values",
        ),
    )
    matches, differs = run_all(load_cases(tmp_path), _params(), _registry())
    assert matches.mismatches == []
    assert differs.mismatches == [
        "value 'count': expected '2', got '1'",
        "value 'members': expected ['y', 'x'], got ['x', 'y']",
        "value 'flag': expected False, got True",
        "value 'absent': not in the explanation",
    ]
