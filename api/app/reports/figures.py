"""What the reports share when they write their lines."""

from collections.abc import Mapping, Sequence
from datetime import date
from statistics import median
from typing import Any

from app.core.config import get_settings
from app.reports.records import Records
from app.schemas.reports import FigureOut

DISCLAIMER = (
    "Independent open-source software, not an official State product. This is not a State or "
    "federal filing."
)


def header(report: str, records: Records, since: date, until: date) -> dict[str, Any]:
    return {
        "report": report,
        "since": since,
        "until": until,
        "as_of": records.as_of,
        "demo": get_settings().demo_mode,
        "demo_decisions_left_out": records.demos(since, until),
        "disclaimer": DISCLAIMER,
    }


def middle(days: Sequence[int]) -> float | None:
    """The median; None of nothing."""
    return float(median(days)) if days else None


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


class Lines:
    """The lines of a form, in order, and the explanations they use."""

    def __init__(self, titles: Mapping[str, str], texts: Mapping[str, str]) -> None:
        self.titles, self.texts = titles, texts
        self.found: dict[str, FigureOut] = {}

    def put(self, line: str, value: int | float | str | None, note: str | None = None) -> None:
        self.found[line] = FigureOut(line=line, title=self.titles[line], value=value, note=note)

    def blank(self, why: str, *lines: str) -> None:
        for line in lines:
            self.found[line] = FigureOut(line=line, title=self.titles[line], value=None, blank=why)

    def out(self) -> dict[str, Any]:
        """Every line of the form, in its order. A line nobody filled is a mistake here."""
        figures = [self.found[line] for line in self.titles]
        used = {key for f in figures for key in (f.blank, f.note) if key is not None}
        return {"figures": figures, "explanations": {k: self.texts[k] for k in sorted(used)}}
