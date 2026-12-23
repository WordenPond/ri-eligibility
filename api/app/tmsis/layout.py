"""The fixed-length layout of the T-MSIS Eligible file (#50), as CMS's T-MSIS Data Guide gives it.

``layout.json`` is read from the Data Guide's own pages by ``make tmsis-layout``
(scripts/tmsis_layout.py), never written by hand: every element's size, positions and valid values.
A record is written in the fixed-length format (FILE-ENCODING-SPECIFICATION ``FLF``), one segment a
line, each field at the positions the Data Guide gives and the rest of the segment blank.

Field pictures follow COBOL, as the Data Guide's do: ``X(n)`` is text, left-justified and padded
with spaces; ``9(n)`` is digits, right-justified and padded with zeros. A field left out is blank.
A value that doesn't fit its picture, or isn't on its element's list of valid values on the day it
is about, is refused (``LayoutError``) rather than sent.
"""

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from pathlib import Path

LAYOUT = Path(__file__).with_name("layout.json")
PICTURE = re.compile(r"(X|9)\((\d+)\)")
FOREVER = date(9999, 12, 31)


class LayoutError(ValueError):
    """A value the Data Guide doesn't allow where it was put."""


@dataclass(frozen=True)
class ValidValue:
    code: str
    start: date
    end: date


@dataclass(frozen=True)
class Element:
    number: str  # ELG019
    name: str  # MSIS-IDENTIFICATION-NUM
    numeric: bool
    size: int
    start: int  # 1-based, inclusive
    stop: int
    values: tuple[ValidValue, ...]

    def allows(self, value: str, on: date) -> bool:
        if not self.values:
            return True
        return any(v.code == value and v.start <= on <= v.end for v in self.values)

    def field(self, value: str | int | date | None, on: date) -> str:
        """``value`` written in this element's picture."""
        if value is None or value == "":
            return " " * self.size
        text = value.strftime("%Y%m%d") if isinstance(value, date) else str(value)
        if "|" in text or "*" in text:
            raise LayoutError(f"{self.name}: no pipe or asterisk")
        if self.numeric:
            if not text.isdigit():
                raise LayoutError(f"{self.name}: digits only")
            text = text.rjust(self.size, "0")
        if len(text) > self.size:
            raise LayoutError(f"{self.name}: at most {self.size} characters")
        if not self.allows(text, on):
            raise LayoutError(f"{self.name}: not a valid value on {on}")
        return text.ljust(self.size)


@dataclass(frozen=True)
class Segment:
    record_id: str  # ELG00002
    length: int
    elements: tuple[Element, ...]

    def element(self, name: str) -> Element:
        found = [e for e in self.elements if e.name == name]
        if len(found) != 1:
            raise LayoutError(f"{self.record_id} has no element {name}")
        return found[0]

    def record(self, values: dict[str, str | int | date | None], on: date) -> str:
        """One line of the file: ``values`` by element name, about the day ``on``. RECORD-ID is
        filled in; an element not given is blank."""
        unknown = set(values) - {e.name for e in self.elements}
        if unknown:
            raise LayoutError(f"{self.record_id}: no element {sorted(unknown)}")
        line = [" "] * self.length
        for e in self.elements:
            given = self.record_id if e.name == "RECORD-ID" else values.get(e.name)
            line[e.start - 1 : e.stop] = list(e.field(given, on))
        return "".join(line)


def _day(text: str) -> date:
    return datetime.strptime(text, "%m/%d/%Y").date()


def _element(raw: dict[str, object]) -> Element:
    picture = PICTURE.fullmatch(str(raw["size"]))
    if picture is None or raw["start"] is None or raw["stop"] is None:
        raise LayoutError(f"{raw['number']}: no fixed-length picture or position")
    values = tuple(
        ValidValue(str(v["code"]), _day(str(v["start"])), _day(str(v["end"])))
        for v in raw["values"]  # type: ignore[attr-defined]
    )
    return Element(
        number=str(raw["number"]),
        name=str(raw["name"]),
        numeric=picture.group(1) == "9",
        size=int(picture.group(2)),
        start=int(raw["start"]),  # type: ignore[call-overload]
        stop=int(raw["stop"]),  # type: ignore[call-overload]
        values=values,
    )


@cache
def layout() -> dict[str, Segment]:
    """Every segment the generator writes, by RECORD-ID."""
    raw = json.loads(LAYOUT.read_text())
    out: dict[str, Segment] = {}
    for record_id, segment in raw["segments"].items():
        elements = tuple(_element(e) for e in segment["elements"])
        out[record_id] = Segment(record_id, int(segment["length"]), elements)
    return out


def source() -> tuple[str, str, str]:
    """Where the layout came from: the Data Guide's address, its version, and when it was read."""
    raw = json.loads(LAYOUT.read_text())
    return raw["source"], raw["data_guide_version"], raw["retrieved"]
