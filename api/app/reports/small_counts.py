"""Which lines of a report a copy for anyone but its agency can't show (ADR 0012, #334):
docs/architecture/reports.md#copies-for-others.

"No cell can be reported that allows a value of 1 to 10 to be derived from other reported cells or
information" (CMS cell size suppression policy). So a small count is hidden, and then as many other
lines as it takes until none can be worked out from the sums the form's lines make. Every hidden
line reads the same: telling which of them are small would help to work them out.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Sum:
    """``whole`` adds up to ``parts``, and, with ``rest``, to people or cases that no line of the
    form counts. The rest is protected as a line is: a reader could work it out."""

    whole: tuple[str, ...]
    parts: tuple[str, ...]
    rest: bool = False


@dataclass(frozen=True)
class _Equation:
    whole: tuple[str, ...]
    parts: tuple[str, ...]

    @property
    def cells(self) -> tuple[str, ...]:
        return self.whole + self.parts


def hidden(values: Mapping[str, int], sums: Iterable[Sum], largest: int) -> frozenset[str]:
    """The lines to hide. ``values``: every line that is a count and isn't blank. A sum with a
    blank line in it gives nothing away, so it is left out. Raises ``ValueError`` for a sum that
    doesn't hold: then what a reader could work out isn't known, and no copy can be made."""
    known = dict(values)
    unseen: set[str] = set()
    equations = []
    for number, s in enumerate(sums):
        if not all(line in values for line in s.whole + s.parts):
            continue
        rest = sum(values[x] for x in s.whole) - sum(values[x] for x in s.parts)
        if rest < 0 or (rest and not s.rest):
            raise ValueError(f"{s.whole} is not the sum of {s.parts}")
        name = f"rest {number}"
        known[name] = rest
        unseen.add(name)
        equations.append(_Equation(s.whole, (*s.parts, name) if s.rest else s.parts))
    small = {line for line, n in known.items() if 1 <= n <= largest}
    out = small | unseen
    while (more := _to_hide(known, equations, out, small, largest)) is not None:
        out.add(more)
    return frozenset(out - unseen)


def _to_hide(
    known: Mapping[str, int],
    equations: Sequence[_Equation],
    out: set[str],
    small: set[str],
    largest: int,
) -> str | None:
    """One more line to hide, or None when nothing small can be worked out."""
    for e in equations:
        # What is hidden on one side only is known together, by subtraction.
        for side, other in ((e.whole, e.parts), (e.parts, e.whole)):
            together = sum(known[x] for x in side if x in out)
            if 1 <= together <= largest and not out & set(other):
                return _least(known, e.cells, out)
    solved = _solved(equations, out) & small
    if not solved:
        return None
    cell = min(solved)
    near = [x for e in equations if cell in e.cells for x in e.cells]
    # Something shown isn't zero, or the solution would be zero, which isn't small.
    return _least(known, near, out) or _least(known, [x for e in equations for x in e.cells], out)


def _least(known: Mapping[str, int], cells: Iterable[str], out: set[str]) -> str | None:
    """The smallest count shown, but zero, so that a copy keeps its largest ones."""
    shown = [x for x in cells if x not in out and known[x]]
    return min(shown, key=lambda x: (known[x], x), default=None)


def _solved(equations: Sequence[_Equation], out: set[str]) -> set[str]:
    """The hidden cells whose value the equations settle: those alone in a row once the system is
    reduced (Gauss-Jordan). What is shown is known, so only the hidden columns matter."""
    columns = sorted({x for e in equations for x in e.cells if x in out})
    rows = [
        [Fraction((x in e.whole) - (x in e.parts)) for x in columns]
        for e in equations
        if out & set(e.cells)
    ]
    top = 0
    for column in range(len(columns)):
        pivot = next((i for i in range(top, len(rows)) if rows[i][column]), None)
        if pivot is None:
            continue
        rows[top], rows[pivot] = rows[pivot], rows[top]
        lead = rows[top][column]
        rows[top] = [n / lead for n in rows[top]]
        for i, row in enumerate(rows):
            if i != top and row[column]:
                times = row[column]
                rows[i] = [a - times * b for a, b in zip(row, rows[top], strict=True)]
        top += 1
    alone = [[c for c, n in zip(columns, row, strict=True) if n] for row in rows]
    return {cells[0] for cells in alone if len(cells) == 1}
