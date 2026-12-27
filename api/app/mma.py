"""``python -m app.mma monthly [YYYY-MM-DD]`` and ``python -m app.mma daily SINCE [YYYY-MM-DD]``:
the MMA file of dual eligibles for CMS (#52).

``monthly`` sends everyone dual in the month of the day given; ``daily`` sends each month, back
36 months, whose dual status changed in what is on record since ``SINCE``, an ISO 8601 date and
time with its offset: when the last file was made (42 CFR 423.910(d)). The day defaults to today
in Rhode Island. Run them from the deployment's own scheduler, monthly once and daily every
business day; this repository schedules nothing. Only the synthetic CMS exists, so outside
production this shows what would be sent, and in production it refuses. It prints and logs
counts, never anything about a person. See docs/architecture/mma.md.
"""

import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.services.mma import MmaFiles, MmaRefusedError, MmaSummary, SyntheticCms

# CMS uses the file to deem people eligible for Extra Help and enroll them in Part D.
ACTOR = AuditContext("mma-file", ActorType.SYSTEM, Purpose.ELIGIBILITY_DETERMINATION)
RHODE_ISLAND = ZoneInfo("America/New_York")
USAGE = "usage: python -m app.mma monthly [YYYY-MM-DD] | daily SINCE [YYYY-MM-DD]"

log = get_logger(__name__)


def _arguments(argv: list[str]) -> tuple[str, datetime | None, date] | None:
    """The kind of file, the time of the last one (daily) and the day; None if they don't
    parse."""
    if not argv or argv[0] not in ("monthly", "daily"):
        return None
    kind, rest = argv[0], argv[1:]
    since = None
    try:
        if kind == "daily":
            if not rest:
                return None
            since = datetime.fromisoformat(rest.pop(0))
            if since.tzinfo is None:
                return None
        if len(rest) > 1:
            return None
        on = date.fromisoformat(rest[0]) if rest else datetime.now(RHODE_ISLAND).date()
    except ValueError:
        return None
    return kind, since, on


def main(argv: list[str]) -> int:
    parsed = _arguments(argv)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    kind, since, on = parsed
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        files = MmaFiles(session, SyntheticCms())
        try:
            done: MmaSummary = files.daily(since, on) if since else files.monthly(on)
        except MmaRefusedError as refused:
            print(str(refused), file=sys.stderr)
            return 1
        session.commit()
    log.info("mma_file_sent", added=done.records)
    print(
        f"MMA {kind} file for {done.month:%B %Y} (synthetic CMS): {done.records} records, "
        f"{done.ended} of them no longer dual, "
        f"{done.left_out} left out for want of a name, birth date or number"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
