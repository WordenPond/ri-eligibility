#!/usr/bin/env python3
"""The texts of the screens in English and Spanish, side by side, for whoever reviews the words.

``make words`` writes them to build/words.csv. See docs/review/README.md.
"""

import csv
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

LOCALES = Path(__file__).resolve().parents[2] / "frontend/src/i18n/locales"


def texts(language: str) -> dict[str, str]:
    """Every text by its key, such as ``decide.title``."""

    def walk(group: dict[str, Any], prefix: str) -> Iterator[tuple[str, str]]:
        for name, value in group.items():
            if isinstance(value, dict):
                yield from walk(value, f"{prefix}{name}.")
            else:
                yield prefix + name, value

    return dict(walk(json.loads((LOCALES / f"{language}.json").read_text("utf-8")), ""))


def main(argv: list[str]) -> int:
    spanish = texts("es")
    # utf-8-sig: without its mark, spreadsheets show accented letters wrong.
    with Path(argv[0]).open("w", encoding="utf-8-sig", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["Key", "English", "Spanish", "Correction"])
        rows.writerows([key, english, spanish[key], ""] for key, english in texts("en").items())
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
