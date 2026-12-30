"""Today in Rhode Island, for tests: always read when a test runs, never when a module is imported.

A date worked out at import goes stale in a run that crosses midnight in Rhode Island, while
the API reads today on each request (``RHODE_ISLAND``). ``tests/conftest.py`` also keeps any one
test from straddling midnight (``one_day_a_test``), so a test and the API see the same day.
"""

import time
from collections.abc import Callable
from datetime import date, datetime, timedelta

from app.notices.snap import RHODE_ISLAND
from app.services.snap_changes import month_after


def today() -> date:
    return datetime.now(RHODE_ISLAND).date()


def next_month() -> date:
    return month_after(today())


def after_notice() -> date:
    """The month a change takes effect when its notice of adverse action is given today."""
    return month_after(today() + timedelta(days=10))


# A test that starts this close to midnight in Rhode Island waits until midnight has passed. The
# slowest single test seen on a loaded machine took about five minutes.
MIDNIGHT_WINDOW = timedelta(minutes=10)


def wait_out_midnight(
    now: Callable[[], datetime] = lambda: datetime.now(RHODE_ISLAND),
    sleep: Callable[[float], None] = time.sleep,
) -> float:
    """Sleep past midnight in Rhode Island when it is less than ``MIDNIGHT_WINDOW`` away, so the
    test that follows reads one day from start to end. Returns the seconds slept."""
    moment = now()
    midnight = datetime.combine(
        moment.date() + timedelta(days=1), datetime.min.time(), moment.tzinfo
    )
    left = (midnight - moment).total_seconds()
    if left >= MIDNIGHT_WINDOW.total_seconds():
        return 0.0
    sleep(left + 1)
    return left + 1
