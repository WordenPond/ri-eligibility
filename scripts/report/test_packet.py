"""The review packet has everything the reviewer checks, and keeps the answers apart."""

import csv
from pathlib import Path

import packet
import pytest
import words
import yaml


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("packet") / "review-packet"
    out.mkdir()
    (out / "stale.txt").write_text("from an earlier packet")
    assert packet.main([str(out)]) == 0
    return out


def test_it_starts_afresh_with_the_instructions(built: Path) -> None:
    assert not (built / "stale.txt").exists()
    assert (built / "INSTRUCTIONS.md").read_text() == packet.INSTRUCTIONS.read_text()
    readme = (built / "README.txt").read_text()
    assert "No person has checked any of it yet" in readme
    assert "Work out each case yourself before you open" in readme


def test_every_golden_case_is_in_a_worksheet_once_with_its_answer_apart(
    built: Path,
) -> None:
    cases = [row for path in built.glob("2-batch-*/cases.csv") for row in _read(path)]
    answers = [
        row for path in built.glob("2-batch-*/answers.csv") for row in _read(path)
    ]
    every = {
        (path.name, case["name"])
        for path in packet.GOLDEN.glob("*.yaml")
        for case in yaml.safe_load(path.read_text())["cases"]
    }
    assert sorted((row["File"], row["Case"]) for row in cases) == sorted(every)
    assert [(r["File"], r["Case"]) for r in answers] == [
        (r["File"], r["Case"]) for r in cases
    ]
    assert not any("expect" in key.lower() for key in cases[0])
    assert {row["Expected outcome"] for row in answers} <= {
        "pass",
        "fail",
        "unknown",
        "pending_verification",
    }


def test_a_household_is_shown_whole_with_its_shared_parts(built: Path) -> None:
    (row,) = [
        r
        for r in _read(next(built.glob("2-batch-7-*/cases.csv")))
        if r["Case"]
        == "A mother on SSI is categorically eligible although her son refuses to give "
        "his number"
    ]
    household = yaml.safe_load(row["The household (input)"])
    assert [p["id"] for p in household["people"]] == ["ruth", "theo"]
    assert (
        household["people"][1]["ssn"] == "refused"
    )  # from the shared &ben, then overridden


def test_every_figure_on_the_checklist_has_its_value_and_source(built: Path) -> None:
    figures = [
        row for path in built.glob("2-batch-*/figures.csv") for row in _read(path)
    ]
    listed = {(f, e) for b in packet.batches() for f, e, *_ in b.figures}
    assert {(r["Figure (snap.)"], r["Effective"]) for r in figures} == listed
    maximum = next(r for r in figures if r["Figure (snap.)"] == "allotment.maximum")
    assert maximum["Source"] and maximum["Link"].startswith("https://")
    assert all(row["Right? (yes/no)"] == "" for row in figures)


def test_the_open_questions_come_from_every_list(built: Path) -> None:
    rows = _read(built / "1-questions.csv")
    assert {row["Listed in"] for row in rows} == {name for name, _ in packet.OPEN}
    ids = [row["Question"] for row in rows if row["Listed in"] == "snap-review.md"]
    assert ids[:2] == ["C1", "C2"] and "C21" in ids
    assert all(row["Decision"] == "" for row in rows)


def test_the_notices_and_screens_are_side_by_side(built: Path) -> None:
    texts = {row["Key"]: row for row in _read(built / "4-notices/texts.csv")}
    assert texts["texts.size.one"]["Spanish"] == "1 persona"
    assert texts["facts.ssn"]["English"].startswith("a Social Security number")
    samples = sorted(p.name for p in (built / "4-notices/samples").iterdir())
    assert samples == sorted(p.name for p in packet.SAMPLES.glob("*.txt"))
    screens = _read(built / "5-screens/words.csv")
    assert len(screens) == len(words.texts("en"))


def test_a_section_can_hold_more_than_one_table() -> None:
    text = "## A\n\n| x | y |\n|---|---|\n| 1 | 2 |\n\n| p | q |\n|---|---|\n| 3 | 4 |\n## B\n| z |"
    assert packet.tables(text, "A") == [
        (["x", "y"], [["1", "2"]]),
        (["p", "q"], [["3", "4"]]),
    ]
    assert packet.tables(text, "C") == []


def test_values_read_as_plain_text() -> None:
    assert packet.show({"a": [1, 2]}) == "a: [1, 2]"
    assert packet.show(7) == "7"
