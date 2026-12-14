"""The table of what a record is worth after an answer (docs/architecture/snap-answers.md) has the
same rows as the cases that api/tests/test_snap_answers_proof.py runs."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HEADING = "| On record | Sent | The record is then |"


def test_the_table_and_the_cases_are_the_same() -> None:
    lines = (ROOT / "docs/architecture/snap-answers.md").read_text().splitlines()
    start = lines.index(HEADING) + 2
    table = lines[start : lines.index("", start)]
    cases = yaml.safe_load((ROOT / "api/tests/snap_proof_cases.yaml").read_text())
    assert len(cases) > 20
    assert table == [f"| {c['record']} | {c['sent']} | {c['then']} |" for c in cases]
