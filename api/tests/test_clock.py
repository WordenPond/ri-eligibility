"""Tests read today when they run, and none straddles midnight in Rhode Island (tests/clock.py)."""

import ast
from datetime import datetime, timedelta
from pathlib import Path

from app.notices.snap import RHODE_ISLAND
from tests.clock import MIDNIGHT_WINDOW, after_notice, next_month, today, wait_out_midnight

CLOCK = ("datetime.now(", "date.today(", "today(", "next_month(", "after_notice(")


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 31, hour, minute, second, tzinfo=RHODE_ISLAND)


def test_a_test_near_midnight_waits_until_it_has_passed() -> None:
    slept: list[float] = []
    assert wait_out_midnight(lambda: at(23, 55), slept.append) == 301.0
    assert slept == [301.0]


def test_a_test_far_from_midnight_does_not_wait() -> None:
    slept: list[float] = []
    edge = at(0, 0) + timedelta(days=1) - MIDNIGHT_WINDOW
    assert wait_out_midnight(lambda: edge, slept.append) == 0.0
    assert wait_out_midnight(lambda: at(0, 0, 1), slept.append) == 0.0
    assert slept == []


def test_the_dates_are_read_from_the_clock_in_rhode_island() -> None:
    now = datetime.now(RHODE_ISLAND).date()
    assert today() in {now, now + timedelta(days=1)}
    assert next_month() > today() and next_month().day == 1
    assert after_notice() >= next_month() and after_notice().day == 1


def _calls(node: ast.AST) -> list[ast.Call]:
    """The clock calls made when ``node`` is evaluated: not those inside a lambda or function."""
    if isinstance(node, ast.Lambda | ast.FunctionDef):
        return []
    own = [node] if isinstance(node, ast.Call) and ast.unparse(node).startswith(CLOCK) else []
    return own + [c for child in ast.iter_child_nodes(node) for c in _calls(child)]


def test_no_test_module_reads_the_clock_when_it_is_imported() -> None:
    """A date worked out at import goes stale in a run that crosses midnight."""
    found = []
    for path in sorted(Path(__file__).parent.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            parts: list[ast.AST] = []
            if isinstance(node, ast.Assign | ast.AnnAssign):
                parts = [node]
            elif isinstance(node, ast.FunctionDef):
                parts = [*node.decorator_list, *node.args.defaults]
            found += [f"{path.name}:{call.lineno}" for part in parts for call in _calls(part)]
    assert found == []
