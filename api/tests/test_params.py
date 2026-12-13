"""Parameter files: validation, YAML parsing and lookup by date (#21). No database needed."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from textwrap import dedent

import pytest

from app.params import (
    PARAMS_DIR,
    ParameterError,
    ParameterSet,
    Provenance,
    Unit,
    decode_value,
    encode_value,
    load_tree,
    parse_file,
    periods,
)
from app.params.__main__ import main


def _write(root: Path, rel: str, body: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(body), encoding="utf-8")
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "params"


def _good(root: Path) -> Path:
    return _write(
        root,
        "snap/gross_limit.yaml",
        """\
        description: SNAP gross income limit as a share of the poverty level
        unit: ratio
        values:
          - effective: 2008-10-01
            value: 1.30
            citation:
              source: 7 CFR 273.9(a)(1)
              url: https://www.ecfr.gov/current/title-7/section-273.9
            provenance: reviewed
            approved_by: Test reviewer
          - effective: 2020-10-01
            until: 2021-10-01
            value: 1.35
            citation:
              source: Hypothetical test memo
              url: https://example.org/memo
            provenance: llm-draft
            change_ref: "#21"
        """,
    )


# -- the happy path ---------------------------------------------------------------------


def test_a_valid_file_yields_exact_decimal_periods(root: Path) -> None:
    parsed = parse_file(_good(root), root)
    assert parsed.id == "snap.gross_limit"
    assert parsed.unit is Unit.RATIO
    values = periods(parsed)
    assert [(v.start, v.end, v.value) for v in values] == [
        (date(2008, 10, 1), date(2020, 10, 1), Decimal("1.30")),
        (date(2020, 10, 1), date(2021, 10, 1), Decimal("1.35")),
    ]
    assert str(values[0].value) == "1.30"  # Decimal from the text, never through float
    assert values[1].provenance is Provenance.LLM_DRAFT
    assert values[1].change_ref == "#21"


def test_lookup_by_date_with_citation_and_draft_refusal(root: Path) -> None:
    _good(root)
    params = ParameterSet.from_files(load_tree(root))
    found = params.get("snap.gross_limit", date(2020, 9, 30))
    assert found.value == Decimal("1.30")
    assert found.citation.source == "7 CFR 273.9(a)(1)"
    assert params.get("snap.gross_limit", date(2008, 10, 1)).start == date(2008, 10, 1)
    with pytest.raises(ParameterError, match="unreviewed llm-draft"):
        params.get("snap.gross_limit", date(2021, 1, 1))
    with pytest.raises(ParameterError, match="no value on 2021-10-01"):
        params.get("snap.gross_limit", date(2021, 10, 1))  # until is exclusive; nothing after
    with pytest.raises(ParameterError, match="no value on 2008-09-30"):
        params.get("snap.gross_limit", date(2008, 9, 30))
    with pytest.raises(ParameterError, match=r"unknown parameter snap\.nope"):
        params.get("snap.nope", date(2020, 1, 1))
    drafts = ParameterSet(params.values(), allow_drafts=True)
    assert drafts.get("snap.gross_limit", date(2020, 9, 30)).value == Decimal("1.30")
    assert drafts.drafts_used == set()  # that value is reviewed
    assert drafts.get("snap.gross_limit", date(2021, 1, 1)).value == Decimal("1.35")
    assert drafts.drafts_used == {"snap.gross_limit"}
    assert params.drafts_used == set()  # it refused the draft
    assert params.ids() == ["snap.gross_limit"]


def test_keyed_values_text_and_boolean_units(root: Path) -> None:
    _write(
        root,
        "fpl/by_size.yaml",
        """\
        description: Monthly amount by household size
        unit: usd_per_month
        values:
          - effective: 2026-01-01
            value: {1: 1_305, 2: 1763.50}
            citation: {source: Test, url: "https://example.org/a"}
            provenance: llm-draft
        """,
    )
    _write(
        root,
        "x/flag.yaml",
        """\
        description: A switch
        unit: boolean
        values:
          - effective: 2026-01-01
            value: true
            citation: {source: Test, url: "https://example.org/b"}
            provenance: llm-draft
        """,
    )
    _write(
        root,
        "x/label.yaml",
        """\
        description: A label
        unit: text
        values:
          - effective: 2026-01-01
            value: monthly
            citation: {source: Test, url: "https://example.org/c"}
            provenance: llm-draft
        """,
    )
    params = ParameterSet.from_files(load_tree(root), allow_drafts=True)
    on = date(2026, 6, 1)
    assert params.get("fpl.by_size", on).value == {"1": Decimal("1305"), "2": Decimal("1763.50")}
    assert params.get("x.flag", on).value is True
    assert params.get("x.label", on).value == "monthly"


def test_encoding_round_trips_and_hashes_are_stable(root: Path) -> None:
    keyed = {"2": Decimal("10.50"), "1": Decimal("3")}
    assert encode_value(keyed) == {"1": "3", "2": "10.50"}
    assert decode_value(Unit.USD, encode_value(keyed)) == keyed
    assert decode_value(Unit.TEXT, "a") == "a"
    assert decode_value(Unit.BOOLEAN, False) is False
    _good(root)
    first = ParameterSet.from_files(load_tree(root))
    again = ParameterSet.from_files(load_tree(root))
    assert first.snapshot_hash() == again.snapshot_hash()
    # Any change to a value, its period or its citation changes the snapshot.
    path = root / "snap/gross_limit.yaml"
    path.write_text(path.read_text().replace("1.30", "1.31"))
    assert ParameterSet.from_files(load_tree(root)).snapshot_hash() != first.snapshot_hash()


# -- every way a file can be wrong ------------------------------------------------------

BASE = """\
description: A test figure
unit: ratio
values:
  - effective: 2020-01-01
    value: 1.5
    citation: {source: Test, url: "https://example.org/x"}
    provenance: reviewed
    approved_by: Reviewer
"""


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            ('    citation: {source: Test, url: "https://example.org/x"}\n', ""),
            "citation: Field required",
        ),
        (("source: Test", "source: ' '"), "citation.source"),
        (("https://example.org/x", "http://example.org/x"), "must use https"),
        (("https://example.org/x", "not a url"), "citation.url"),
        (("    approved_by: Reviewer\n", ""), "a reviewed value needs approved_by"),
        (
            ("provenance: reviewed", "provenance: llm-draft"),
            "an llm-draft value cannot be approved",
        ),
        (("provenance: reviewed", "provenance: guessed"), "provenance"),
        (("value: 1.5", "value: yes"), "is not a valid ratio value"),
        (("value: 1.5", "value: {}"), "a keyed value needs at least one key"),
        (("value: 1.5", "value: {Bad Key: 1}"), "bad key 'Bad Key'"),
        (("unit: ratio", "unit: furlongs"), "unit"),
        (("unit: ratio", "unit: boolean"), "is not a valid boolean value"),
        (("unit: ratio", "unit: text"), "is not a valid text value"),
        (("values:\n", "values: []\nx:\n"), "values"),
        (("description: A test figure", "description: ''"), "description"),
        (("    approved_by: Reviewer\n", "    approved_by: Reviewer\n    extra: 1\n"), "extra"),
        (("    value: 1.5\n", "    until: 2019-01-01\n    value: 1.5\n"), "until must be after"),
    ],
)
def test_invalid_files_are_rejected(root: Path, change: tuple[str, str], message: str) -> None:
    old, new = change
    assert old in BASE
    _write(root, "t/figure.yaml", BASE.replace(old, new, 1))
    with pytest.raises(ParameterError, match=message) as err:
        load_tree(root)
    assert str(err.value).startswith("t/figure.yaml: ")


def test_overlapping_and_duplicate_periods_are_rejected(root: Path) -> None:
    second = BASE.split("values:\n")[1].replace("2020-01-01", "2021-01-01")
    _write(root, "t/dup.yaml", BASE + BASE.split("values:\n")[1])
    _write(
        root,
        "t/overlap.yaml",
        BASE.replace("    value: 1.5", "    until: 2021-06-01\n    value: 1.5") + second,
    )
    _write(  # ending exactly where the next begins is fine
        root,
        "t/adjacent.yaml",
        BASE.replace("    value: 1.5", "    until: 2021-01-01\n    value: 1.5") + second,
    )
    with pytest.raises(ParameterError) as err:
        load_tree(root)
    problems = str(err.value).splitlines()
    assert problems == [
        "t/dup.yaml: file: Value error, two values take effect on 2020-01-01",
        "t/overlap.yaml: file: Value error, value from 2020-01-01 runs to 2021-06-01, "
        "overlapping the value from 2021-01-01",
    ]


def test_ids_must_match_paths_and_files_must_be_mappings(root: Path) -> None:
    _write(root, "t/one.yaml", "id: t.other\n" + BASE)
    _write(root, "t/two.yaml", "- just\n- a list\n")
    _write(root, "t/three.yaml", "key: [unclosed\n")
    _write(root, "Bad/Name.yaml", BASE)
    with pytest.raises(ParameterError) as err:
        load_tree(root)
    assert str(err.value).splitlines() == [
        "Bad/Name.yaml: id: String should match pattern '^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+$'",
        "t/one.yaml: id t.other does not match its path (t.one)",
        "t/three.yaml: not valid YAML (ParserError)",
        "t/two.yaml: expected a mapping",
    ]


# -- the repository's own parameters and the CLI ----------------------------------------


def test_the_repository_parameters_are_valid() -> None:
    files = load_tree(PARAMS_DIR)
    assert files, "the parameter store should not be empty"
    for f in files:
        for value in periods(f):
            assert str(value.citation.url).startswith("https://")
    # The first parameter is still a language-model draft, so rules cannot use it yet.
    params = ParameterSet.from_files(files)
    with pytest.raises(ParameterError, match="unreviewed llm-draft"):
        params.get("magi.income_disregard_pct_fpl", date(2026, 1, 1))


def test_cli_check_list_and_usage(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _good(root)
    assert main(["check", str(root)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("parameters: 1 files, 2 values valid (1 unreviewed llm-draft); snapshot ")
    assert main(["list", str(root)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "snap.gross_limit [2008-10-01, 2020-10-01) reviewed: 7 CFR 273.9(a)(1)",
        "snap.gross_limit [2020-10-01, 2021-10-01) llm-draft: Hypothetical test memo",
    ]
    assert main([]) == 2
    assert "usage:" in capsys.readouterr().err
    _write(root, "t/two.yaml", "- a list\n")
    assert main(["check", str(root)]) == 1
    assert (
        capsys.readouterr().err == "parameter files are invalid:\nt/two.yaml: expected a mapping\n"
    )
