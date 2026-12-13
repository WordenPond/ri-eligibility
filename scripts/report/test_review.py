"""What the human reviewer works with is complete: docs/review/README.md."""

import csv
import re
from pathlib import Path

import pytest
import yaml

import words

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = "docs/architecture/snap-review.md"
Entries = dict[tuple[str, str], str]


def _figures() -> Entries:
    """Every dated value of a SNAP figure, with its review state."""
    folder = ROOT / "api/params/snap"
    return {
        (".".join(path.relative_to(folder).with_suffix("").parts), str(value["effective"])): value[
            "provenance"
        ]
        for path in folder.rglob("*.yaml")
        for value in yaml.safe_load(path.read_text())["values"]
    }


def _cases() -> Entries:
    """Every SNAP golden case, with its review state."""
    return {
        (path.name, case["name"]): case["provenance"]
        for path in (ROOT / "api/golden/snap").glob("*.yaml")
        for case in yaml.safe_load(path.read_text())["cases"]
    }


def _rows() -> dict[str, set[tuple[str, str]]]:
    """What the checklist has a row for."""
    rows: dict[str, set[tuple[str, str]]] = {"figures": set(), "cases": set()}
    file = ""
    for line in (ROOT / CHECKLIST).read_text().splitlines():
        if heading := re.match(r"\| Golden case in \[`(.+?)`\]", line):
            file = heading[1]
        elif figure := re.match(r"\| `(.+?)` \| ([\d-]+) \|", line):
            rows["figures"].add((figure[1], figure[2]))
        elif line.endswith("| [ ] |") or line.endswith("| [x] |"):
            rows["cases"].add((file, line.removeprefix("| ").split(" | ")[0]))
    return rows


@pytest.mark.parametrize(("kind", "entries"), [("figures", _figures()), ("cases", _cases())])
def test_every_draft_is_on_the_checklist(kind: str, entries: Entries) -> None:
    rows = _rows()[kind]
    missing = {entry for entry, state in entries.items() if state == "llm-draft"} - rows
    assert not missing, f"{CHECKLIST} needs a row for each: {sorted(missing)}"
    gone = rows - entries.keys()
    assert not gone, f"{CHECKLIST} has rows for what no longer exists: {sorted(gone)}"


def test_the_words_of_the_screens_side_by_side(tmp_path: Path) -> None:
    out = tmp_path / "words.csv"
    assert words.main([str(out)]) == 0
    with out.open(encoding="utf-8-sig", newline="") as file:
        rows = {row["Key"]: row for row in csv.DictReader(file)}
    assert rows.keys() == words.texts("en").keys() == words.texts("es").keys()
    assert rows["app.language"] == {
        "Key": "app.language",
        "English": "Language",
        "Spanish": "Idioma",
        "Correction": "",
    }
