"""The federal forms that can be run to be submitted (#334), and what a copy for others has to know
of each: which of its lines are counts, and how they add up. docs/architecture/reports.md."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.reports import eligibility_processing as ep
from app.reports import fns_366b as fns
from app.reports import performance_indicators as pi
from app.reports.small_counts import Sum
from app.schemas.reports import FormOut


@dataclass(frozen=True)
class Form:
    """``not_counts``: lines whose value is no number of people or cases. ``medians``: of how many
    each median is, as the lines that add up to it: a median of a few says how long they took.
    ``notes``: explanations that give counts, and what a copy for others says instead."""

    make: Callable[[Session, date, date, datetime], FormOut]
    title: str
    sums: tuple[Sum, ...]
    not_counts: frozenset[str] = frozenset()
    medians: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    notes: Mapping[str, str] = field(default_factory=dict)


def _of(whole: str, *parts: str, rest: bool = False) -> Sum:
    return Sum((whole,), parts, rest)


def _fns_sums() -> tuple[Sum, ...]:
    found = []
    for row in ("3", "4", "5"):
        found.append(_of(f"{row}(c)", f"{row}(a)", f"{row}(b)"))
        found.append(_of(f"{row}(a)", *(f"{row}({band})" for band in fns.BANDS), rest=True))
    found += [_of(f"5({column})", f"3({column})", f"4({column})") for column in fns.COLUMNS]
    found.append(_of("6a(a)", *(f"6a({band})" for band in fns.BANDS), rest=True))
    found.append(_of("3(a)", "6a(a)", rest=True))
    # The rest: decisions that only modified the agency's action.
    found.append(_of("7(b)", "7(c)", "7(d)", rest=True))
    return tuple(found)


_PI_SUMS = (
    _of("5a", "5b"),
    _of("5a", "5c", rest=True),
    _of("7a", "7b", "7c", "7e"),
    _of("8a", "8b", "8e"),
    _of("8b", "8c", "8d"),
    _of("8e", "8f", "8g"),
    _of("9a", "9b", "9c"),
    _of("9a", "9d", "9g", "9i"),
    _of("9b", "9e", rest=True),
    _of("9c", "9f", rest=True),
    _of("9d", "9e", "9f"),
    _of("9e", "9n", "9o", "9p", rest=True),
    _of("10a", "10b", "10c"),
    _of("10a", "10d", "10e", "10f"),
    _of("10d", "10m", "10n", "10o", rest=True),
    Sum(("9d", "10d"), (*pi.MAGI_BANDS, *pi.OTHER_BANDS)),
    Sum(tuple(pi.MAGI_BANDS), ("9e",), rest=True),
    Sum(tuple(pi.OTHER_BANDS), ("9f",), rest=True),
)
_EP_SUMS = (
    _of("5", "5a", "5b", "5c", "5d"),
    _of("5a", "5a(1)", "5a(2)"),
    _of("5a", "9", "10", "11", rest=True),
    _of("5b", "12", rest=True),
    _of("5c", "13", rest=True),
)
_EP_NOTES = {
    ep.SEVERAL: "The renewals due were begun in more than one month. The value is the month most "
    "were."
}


def _ep(make: Callable[[Session, date, date, datetime], FormOut], title: str) -> Form:
    return Form(make, title, _EP_SUMS, not_counts=frozenset({"6"}), notes=_EP_NOTES)


FORMS: dict[str, Form] = {
    "fns_366b": Form(fns.fns_366b, "FNS-366B, Program Activity Statement", _fns_sums()),
    "performance_indicators": Form(
        pi.performance_indicators,
        "CMS Medicaid and CHIP Performance Indicators",
        _PI_SUMS,
        not_counts=frozenset({"11b"}),
        medians={
            "12a": ("9d", "10d"),
            "12b": tuple(pi.MAGI_BANDS),
            "12c": tuple(pi.OTHER_BANDS),
            "12d": ("9d", "10d"),
        },
    ),
    "eligibility_processing": _ep(
        ep.eligibility_processing, "CMS Eligibility Processing Data, monthly report"
    ),
    "eligibility_processing_update": _ep(
        ep.eligibility_processing_update,
        "CMS Eligibility Processing Data, updated monthly report",
    ),
}
