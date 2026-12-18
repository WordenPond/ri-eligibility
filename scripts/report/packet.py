#!/usr/bin/env python3
"""The SNAP review packet: everything the human reviewer of #137 checks, as spreadsheets and plain
text, in the order of docs/review/README.md.

``make review-packet`` writes it to build/review-packet (and build/review-packet.zip). It is made
from the repository each time and never edited by hand: corrections go into the files it comes
from, as the instructions say.

The golden cases come as two files per batch. ``cases.csv`` has each household and the law it
cites, with room for the reviewer's own result; ``answers.csv`` has what the rules expect. The
instructions ask the reviewer to work out each result before reading the expectation.
"""

import csv
import re
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import words
import yaml

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = ROOT / "docs/architecture/snap-review.md"
INSTRUCTIONS = ROOT / "docs/review/README.md"
PARAMS = ROOT / "api/params/snap"
GOLDEN = ROOT / "api/golden/snap"
NOTICES = ROOT / "api/notices/snap/v1.yaml"
SAMPLES = ROOT / "api/tests/fixtures/notices"
# Where the sources leave something open, by the document and section it is listed in.
OPEN = [
    ("snap-review.md", "Questions for a person to decide"),
    ("snap-determination.md", "Interpretations to confirm"),
    ("snap-notice.md", "Interpretations to confirm"),
    ("snap-changes.md", "Interpretations to confirm"),
]
REVIEWER = ["Decision", "Source that settles it", "Signed by"]


def write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    """A CSV file that spreadsheets open with accented letters intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        out = csv.writer(file)
        out.writerow(header)
        out.writerows(rows)


def cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split(" | ")]


def tables(text: str, heading: str) -> list[tuple[list[str], list[list[str]]]]:
    """The tables in the section with this ``##`` heading: their headers and their rows."""
    found: list[tuple[list[str], list[list[str]]]] = []
    inside, previous = False, ""
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == heading
        elif inside and line.startswith("|"):
            if set(line) <= set("|-: "):
                continue
            if found and found[-1][0] and previous.startswith("|"):
                found[-1][1].append(cells(line))
            else:
                found.append((cells(line), []))
        previous = line if inside else ""
    return found


def questions() -> list[list[str]]:
    """Every open question and interpretation, with room for the decision."""
    rows = []
    for name, heading in OPEN:
        for header, body in tables(
            (CHECKLIST.parent / name).read_text("utf-8"), heading
        ):
            for row in body:
                details = "\n".join(
                    f"{h}: {c}" for h, c in zip(header[1:], row[1:], strict=False)
                )
                rows.append([name, row[0], details, "", "", ""])
    return rows


@dataclass
class Batch:
    number: int
    title: str
    figures: list[list[str]] = field(
        default_factory=list
    )  # parameter, effective, result, notes
    cases: list[list[str]] = field(default_factory=list)  # file, case, result, notes

    @property
    def folder(self) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", self.title.lower()).strip("-")
        return f"2-batch-{self.number}-{slug}"


def batches() -> list[Batch]:
    """The checklist's batches, with its rows for figures and golden cases."""
    found: list[Batch] = []
    file = ""
    for line in CHECKLIST.read_text("utf-8").splitlines():
        if batch := re.match(r"### Batch (\d+)\. (.+)", line):
            found.append(Batch(int(batch[1]), batch[2].strip()))
        elif not found:
            continue
        elif heading := re.match(r"\| Golden case in \[`(.+?)`\]", line):
            file = heading[1]
        elif figure := re.match(r"\| `(.+?)` \| ([\d-]+) \|", line):
            row = cells(line)
            found[-1].figures.append([figure[1], figure[2], row[2], row[4]])
        elif line.endswith(("| [ ] |", "| [x] |")):
            row = cells(line)
            found[-1].cases.append([file, row[0], row[1], row[3]])
    return found


def show(value: Any) -> str:
    """A value as a reviewer reads it: YAML without braces where it fits on a few lines."""
    if isinstance(value, dict | list):
        return yaml.safe_dump(
            value,
            sort_keys=False,
            allow_unicode=True,
            width=100,
            default_flow_style=None,
        ).strip()
    return str(value)


def figure(parameter: str, effective: str) -> list[str]:
    """What a dated value of a figure is, and where it comes from."""
    data = yaml.safe_load(
        (PARAMS / (parameter.replace(".", "/") + ".yaml")).read_text("utf-8")
    )
    value = next(v for v in data["values"] if str(v["effective"]) == effective)
    citation = value.get("citation", {})
    return [
        show(value["value"]),
        str(data.get("unit", "")),
        " ".join(str(data.get("description", "")).split()),
        citation.get("source", ""),
        citation.get("url", ""),
        value.get("provenance", ""),
    ]


def golden(file: str) -> dict[str, dict[str, Any]]:
    """The cases of a golden file by name, with every shared part filled in."""
    return {
        case["name"]: case
        for case in yaml.safe_load((GOLDEN / file).read_text("utf-8"))["cases"]
    }


def worksheets(batch: Batch, out: Path) -> None:
    folder = out / batch.folder
    write(
        folder / "figures.csv",
        ["Figure (snap.)", "Effective", "Value", "Unit", "What it is", "Source", "Link"]
        + [
            "Our check",
            "Our notes",
            "Right? (yes/no)",
            "Correction",
            "Source you checked",
        ],
        [
            [p, e, *figure(p, e)[:-1], result, notes, "", "", ""]
            for p, e, result, notes in batch.figures
        ],
    )
    cases, answers = [], []
    loaded: dict[str, dict[str, dict[str, Any]]] = {}
    for file, name, result, notes in batch.cases:
        case = loaded.setdefault(file, golden(file))[name]
        source = case.get("source", {})
        cases.append(
            [
                file,
                name,
                show(case.get("dates", "")),
                show(case.get("parameters", "")),
                show(case["input"]),
                source.get("reference", ""),
                source.get("url", ""),
                "",
                "",
                "",
            ]
        )
        expect = case["expect"]
        answers.append(
            [
                file,
                name,
                expect["outcome"],
                ", ".join(expect.get("reason_codes", [])),
                show(expect.get("values", "")),
                show(expect.get("criteria", "")),
                result,
                notes,
            ]
        )
    write(
        folder / "cases.csv",
        [
            "File",
            "Case",
            "Dates",
            "Figures changed for this case",
            "The household (input)",
        ]
        + ["Law it cites", "Link", "Your result", "Your amounts and reasons", "Notes"],
        cases,
    )
    write(
        folder / "answers.csv",
        ["File", "Case", "Expected outcome", "Reason codes", "Expected values", "Steps"]
        + ["Our check", "Working or notes"],
        answers,
    )


def notice_texts() -> Iterator[list[str]]:
    """Each text of the notices: English, Spanish and the law it rests on."""

    def walk(group: dict[str, Any], prefix: str) -> Iterator[list[str]]:
        for name, value in group.items():
            if isinstance(value, dict) and "en" in value and "es" in value:
                yield [
                    prefix + name,
                    show(value["en"]),
                    show(value["es"]),
                    "; ".join(value.get("cite", [])),
                    "",
                    "",
                ]
            elif isinstance(value, dict):
                yield from walk(value, f"{prefix}{name}.")

    data = yaml.safe_load(NOTICES.read_text("utf-8"))
    yield from walk({k: v for k, v in data.items() if isinstance(v, dict)}, "")


def readme(found: list[Batch], counts: dict[str, int]) -> str:
    listing = "\n".join(
        f"  {b.folder}/  {len(b.figures)} figures, {len(b.cases)} golden cases"
        for b in found
    )
    return f"""SNAP REVIEW PACKET (#137)

Everything in this folder was drafted by an AI. No person has checked any of it yet. It is made
from the repository and is never edited by hand: write corrections in the columns for them, or in
#137, and whoever works with the repository puts them into the files they come from.

Read INSTRUCTIONS.md first. It says what to check, against what, and how a sign-off is recorded.
Use made-up people only, and never write down anything about a real person.

Work in this order. An answer in step 1 can change what comes after it.

1-questions.csv  {counts["questions"]} questions the sources leave open. Fill in the decision and the source.
{listing}
  In each batch: figures.csv first, then cases.csv. Work out each case yourself before you open
  answers.csv, which has what the rules expect.
3  The rules in words: manual/index.html, under "Rules", then "SNAP".
4-notices/samples/  {counts["samples"]} sample notices, English and Spanish ({counts["samples"] // 2} of each).
4-notices/texts.csv  {counts["texts"]} texts of the notices, English beside Spanish, with the law.
5-screens/words.csv  {counts["words"]} texts of the screens, English beside Spanish.
6  What is missing: the lists named in step 6 of INSTRUCTIONS.md.
"""


def main(argv: list[str]) -> int:
    out = Path(argv[0])
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy(INSTRUCTIONS, out / "INSTRUCTIONS.md")
    asked = questions()
    write(
        out / "1-questions.csv",
        ["Listed in", "Question", "What it says", *REVIEWER],
        asked,
    )
    found = batches()
    for batch in found:
        worksheets(batch, out)
    shutil.copytree(SAMPLES, out / "4-notices/samples")
    texts = list(notice_texts())
    write(
        out / "4-notices/texts.csv",
        [
            "Key",
            "English",
            "Spanish",
            "Law",
            "Correction (English)",
            "Correction (Spanish)",
        ],
        texts,
    )
    (out / "5-screens").mkdir()
    words.main([str(out / "5-screens/words.csv")])
    counts = {
        "questions": len(asked),
        "samples": len(list(SAMPLES.glob("*.txt"))),
        "texts": len(texts),
        "words": len(words.texts("en")),
    }
    (out / "README.txt").write_text(readme(found, counts), "utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
