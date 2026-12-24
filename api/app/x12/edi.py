"""X12 005010 encoding (#51): segments, and the ISA/GS/ST envelope of one 834 transaction set.

The separators are the ones Rhode Island Medicaid uses in the files it sends (Rhode Island
Medicaid HIPAA Companion Guide v3.17, EOHHS/Gainwell, sections on ISA and GS): ``*`` between
elements, ``:`` between components (ISA16), ``^`` between repetitions (ISA11) and ``~`` after
each segment. A value that holds a separator is refused, never escaped: X12 has no escape.
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

ELEMENT, COMPONENT, REPETITION, TERMINATOR = "*", ":", "^", "~"
SEPARATORS = frozenset(ELEMENT + COMPONENT + REPETITION + TERMINATOR)
# 834 Benefit Enrollment and Maintenance, version 005010X220A1.
VERSION = "005010X220A1"
FUNCTIONAL_GROUP = "BE"  # GS01 for an 834

Element = str | Sequence[str] | None  # a sequence is a composite: its components


class EdiError(Exception):
    """A value can't be written: which segment and element, never the value."""


def _text(value: str, where: str) -> str:
    if SEPARATORS & set(value):
        raise EdiError(f"{where} holds a separator")
    if not value.isascii() or not value.isprintable():
        raise EdiError(f"{where} holds a character X12's basic set doesn't have")
    return value


def plain(value: str) -> str:
    """``value`` in X12's character set where it can be without changing what it says: letters
    with accents or other marks lose the marks ("Peña" is "Pena"), as MMIS files spell names.
    Anything else is left as it is, for ``sendable`` to find."""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def sendable(*values: str | None) -> bool:
    """Whether every value can be an element as it is (after ``plain``)."""
    try:
        for value in values:
            if value is not None:
                _text(value, "")
    except EdiError:
        return False
    return True


def segment(name: str, *elements: Element) -> str:
    """One segment, without the empty elements at its end."""
    out: list[str] = []
    for n, element in enumerate(elements, start=1):
        where = f"{name}{n:02d}"
        if element is None:
            out.append("")
        elif isinstance(element, str):
            out.append(_text(element.strip(), where))
        else:
            out.append(COMPONENT.join(_text(c.strip(), where) for c in element).rstrip(COMPONENT))
    while out and out[-1] == "":
        out.pop()
    return ELEMENT.join([name, *out]) + TERMINATOR


@dataclass(frozen=True)
class Parties:
    """Who sends the interchange and who receives it (ISA06/GS02, ISA08/GS03)."""

    sender: str
    receiver: str


def envelope(body: list[str], parties: Parties, control: int, made: datetime) -> list[str]:
    """The ISA, GS and ST around one transaction set, and their trailers. ``control`` is the
    interchange's number, used for the group and the transaction set too. Always a test file
    (ISA15 ``T``): nothing here is sent to anyone."""
    if not 1 <= control <= 999_999_999:
        raise EdiError("ISA13 is from 1 to 999999999")
    number = f"{control:09d}"
    isa = ELEMENT.join(
        [
            "ISA",
            "00",
            " " * 10,
            "00",
            " " * 10,
            "ZZ",
            _text(parties.sender, "ISA06").ljust(15)[:15],
            "ZZ",
            _text(parties.receiver, "ISA08").ljust(15)[:15],
            f"{made:%y%m%d}",
            f"{made:%H%M}",
            REPETITION,
            "00501",
            number,
            "0",  # no acknowledgment asked for, as Rhode Island sends (ISA14)
            "T",
            COMPONENT,
        ]
    )
    transaction = [segment("ST", "834", number, VERSION), *body]
    transaction.append(segment("SE", str(len(transaction) + 1), number))
    return [
        isa + TERMINATOR,
        segment(
            "GS",
            FUNCTIONAL_GROUP,
            parties.sender,
            parties.receiver,
            f"{made:%Y%m%d}",
            f"{made:%H%M}",
            str(control),
            "X",
            VERSION,
        ),
        *transaction,
        segment("GE", "1", str(control)),
        segment("IEA", "1", number),
    ]
