"""Counts the reports supervisors asked for, outside the processes that serve pages (#399).

``python -m app.reports.worker`` runs until stopped, in its own container (``reports`` in the
Compose files), as the API's least-privilege role. ``--once`` counts every report waiting and ends.
See ``app/services/report_requests.py`` and docs/architecture/reports.md.
"""

import signal
import sys
import time
from types import FrameType

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.services.report_requests import prepare_next

# Seconds between looks when nothing waits. A report takes longer than that to count.
IDLE = 2.0
USAGE = "usage: python -m app.reports.worker [--once]"

log = get_logger(__name__)


class Stop:
    """Set by SIGTERM or SIGINT: the report being counted is finished first."""

    def __init__(self) -> None:
        self.asked = False

    def __call__(self, signum: int, frame: FrameType | None) -> None:
        self.asked = True


def work(stop: Stop, *, once: bool = False, idle: float = IDLE) -> int:
    """Count reports until stopped (or, ``once``, until none waits). How many it counted."""
    counted = 0
    with Session(get_engine(), expire_on_commit=False) as session:
        while not stop.asked:
            if prepare_next(session):
                counted += 1
                continue
            if once:
                break
            time.sleep(idle)
    return counted


def main(argv: list[str]) -> int:
    if argv not in ([], ["--once"]):
        print(USAGE, file=sys.stderr)
        return 2
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    stop = Stop()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("report_worker_started")
    counted = work(stop, once=argv == ["--once"])
    log.info("report_worker_stopped", counted=counted)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
