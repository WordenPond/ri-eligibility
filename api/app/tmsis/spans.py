"""Dated values for the T-MSIS Eligible file (#50): docs/architecture/tmsis.md."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.tmsis.layout import FOREVER


@dataclass(frozen=True)
class Span:
    """Values that hold from ``start`` up to, not including, ``end`` (None: open)."""

    start: date
    end: date | None
    values: tuple[tuple[str, Any], ...]


def joined(spans: Iterable[Span]) -> list[Span]:
    """Spans with the same values, one starting where the other ends, made one."""
    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (repr(s.values), s.start)):
        last = out[-1] if out else None
        if last is not None and last.values == s.values and last.end == s.start:
            out[-1] = Span(last.start, s.end, s.values)
        else:
            out.append(s)
    return sorted(out, key=lambda s: (s.start, repr(s.values)))


def last_day(end: date | None) -> date:
    """The last day a span holds, as the file writes it: an open end is 9999-12-31."""
    return FOREVER if end is None else end - timedelta(days=1)


def dates(span: Span, prefix: str) -> dict[str, date]:
    return {f"{prefix}-EFF-DATE": span.start, f"{prefix}-END-DATE": last_day(span.end)}


def pieces[T](
    held: Iterable[tuple[date | None, date | None, T]], start: date
) -> list[tuple[date, date | None, list[T]]]:
    """From ``start`` on, the stretches over which the same things hold: each one's start, end
    and what holds then (possibly nothing). ``held``: each thing's first day and end (exclusive),
    either open."""
    things = list(held)
    cuts = {start}
    for lower, upper, _ in things:
        cuts |= {d for d in (lower, upper) if d is not None and d > start}
    points = sorted(cuts)
    out = []
    for first, end in zip(points, [*points[1:], None], strict=True):
        on = [
            t
            for lower, upper, t in things
            if (lower or first) <= first and (upper is None or first < upper)
        ]
        out.append((first, end, on))
    return out


def coded_spans[T](
    held: Iterable[tuple[date | None, date | None, T]],
    start: date,
    codes: Callable[[list[T]], Iterable[tuple[tuple[str, Any], ...]]],
) -> list[Span]:
    """One span for each set of values ``codes`` gives over each stretch from ``start``, the same
    values on stretches that follow each other joined."""
    return joined(
        Span(first, end, values) for first, end, on in pieces(held, start) for values in codes(on)
    )
