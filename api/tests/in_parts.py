"""A long property test run as several shorter ones, so it can't hold up a parallel run alone.

One test of 1000 examples runs on one worker however many there are, so the run can never be
shorter than it. ``in_parts`` makes it ``parts`` tests (``part`` 0, 1, …), each its own seed and
a share of the examples, at least as many in all: the same property, checked as often, spread
over the workers (and over CI's shards, ``--shard`` in ``tests/conftest.py``).

A seed takes the place of the repository's ``derandomize`` profile (hypothesis ``seed``), so each
part draws the same examples every run, as before, and a failure is reproduced by its part.
"""

from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import given, seed, settings
from hypothesis.strategies import SearchStrategy

Body = Callable[..., None]


def in_parts(
    parts: int, examples: int, seconds: float, *strategies: SearchStrategy[Any]
) -> Callable[[Body], Callable[[int], None]]:
    """``@given(*strategies)`` with ``max_examples=examples``, as ``parts`` tests. ``seconds``:
    the whole test alone without coverage, for ``@pytest.mark.slow``; each part gets its share."""
    each = -(-examples // parts)

    def wrap(body: Body) -> Callable[[int], None]:
        runs = [
            settings(max_examples=each)(seed(part)(given(*strategies)(body)))
            for part in range(parts)
        ]

        def test(part: int) -> None:
            runs[part]()

        # Not functools.wraps: pytest would read the body's arguments as fixtures.
        test.__name__, test.__qualname__ = body.__name__, body.__qualname__
        test.__doc__, test.__module__ = body.__doc__, body.__module__
        marked = pytest.mark.parametrize("part", range(parts))(test)
        return pytest.mark.slow(seconds=seconds / parts)(marked)

    return wrap
