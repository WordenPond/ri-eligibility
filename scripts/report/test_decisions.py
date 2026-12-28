"""Every decision a person made is in one place: docs/decisions.md."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGISTER = ROOT / "docs/decisions.md"
DAY = r"20\d\d-\d\d-\d\d"
# How a document or a comment says that a person decided something, and when.
CITED = re.compile(
    rf"decisions?\s+of\s+({DAY})|(?:project\s+owner|maintainer|the\s+user)[^.|\n]{{0,25}}?({DAY})"
    rf"|(?:\(|; |## )decided\s+(?:on\s+)?\(?({DAY})",
    re.IGNORECASE,
)
SEARCHED = ("docs", "api/app", "api/params", "api/notices", "frontend/src")
TEXT = {".md", ".py", ".yaml", ".ts", ".tsx"}
OPEN_LISTS = re.compile(
    r"^(?:#+ |\*\*)(?:Interpretations to confirm|Questions for a person)", re.MULTILINE
)


def cited(text: str) -> set[str]:
    """The days of the decisions a text names, also where a line breaks in the middle."""
    joined = re.sub(r"\n\s*(?:#|//|\*)?\s*", " ", text)
    return {day for found in CITED.finditer(joined) for day in found.groups() if day}


def missing(day: str, path: str, register: str) -> bool:
    """Whether no row of that day names the file, or the folder it is in."""
    rows = [line for line in register.splitlines() if line.startswith(f"| {day} |")]
    short = path.removeprefix("docs/")
    folder = path.rsplit("/", 1)[0] + "/`"
    return not any(f"({short}" in r or f"`{path}`" in r or folder in r for r in rows)


def _files() -> list[Path]:
    return [
        path
        for folder in SEARCHED
        for path in sorted((ROOT / folder).rglob("*"))
        if path.suffix in TEXT and path != REGISTER and "node_modules" not in path.parts
    ]


def test_every_decision_a_document_names_is_in_the_register() -> None:
    """Add a row to docs/decisions.md, of that day, that names the document."""
    register = REGISTER.read_text()
    listed = set(re.findall(rf"^\| ({DAY}) \|", register, re.MULTILINE))
    absent = []
    for path in _files():
        name = str(path.relative_to(ROOT))
        for day in sorted(cited(path.read_text())):
            # Code repeats what its document says; a document has to be named itself.
            if day not in listed or (
                name.startswith("docs/") and missing(day, name, register)
            ):
                absent.append(f"{name}: {day}")
    assert absent == []


def test_every_list_of_open_questions_is_named_in_the_register() -> None:
    register = REGISTER.read_text()
    lists = [
        p for p in _files() if p.suffix == ".md" and OPEN_LISTS.search(p.read_text())
    ]
    assert len(lists) > 5
    assert [p.name for p in lists if f"architecture/{p.name}" not in register] == []


def test_what_the_register_links_to_exists() -> None:
    links = re.findall(r"\]\((?!https?:|#)([^)#]+)", REGISTER.read_text())
    assert links
    assert [link for link in links if not (REGISTER.parent / link).exists()] == []


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("kept as applied (decision of 2026-12-17)", {"2026-12-17"}),
        ("  so it says so (decision\n# of 2026-12-24).", {"2026-12-24"}),
        ("Made by the project owner on 2026-12-21:", {"2026-12-21"}),
        ("(decided by the project owner, 2026-12-23)", {"2026-12-23"}),
        ("## Decided (2026-12-21)", {"2026-12-21"}),
        ("(IA-2(1)(2); decided 2026-12-22, QA finding)", {"2026-12-22"}),
        ("an application decided 2026-12-04 for December", set()),
    ],
)
def test_how_a_decision_is_recognized(text: str, days: set[str]) -> None:
    assert cited(text) == days


def test_a_row_of_another_day_or_document_is_not_enough() -> None:
    register = "| 2026-12-21 | One | [a.md](architecture/a.md) |\n| 2026-12-22 | Two | `api/x/` |"
    assert not missing("2026-12-21", "docs/architecture/a.md", register)
    assert missing("2026-12-22", "docs/architecture/a.md", register)
    assert missing("2026-12-21", "docs/architecture/b.md", register)
    assert not missing("2026-12-22", "api/x/y.yaml", register)
