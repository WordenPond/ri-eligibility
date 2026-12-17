"""``python -m app.nac upload [YYYY-MM-DD]``: the daily upload to the NAC (#37).

Sends everyone approved for SNAP in the month of the day given (today by default) to the
National Accuracy Clearinghouse, once each working day (7 CFR 272.18(b)(2)). Run it from the
deployment's own scheduler; this repository schedules nothing. Only the synthetic NAC exists, so
outside production this shows what would be sent, and in production it refuses. It prints and
logs counts, never anything about a person. See docs/architecture/nac.md.
"""

import sys
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.services.nac import NacRefusedError, NacUploads, SyntheticNac

ACTOR = AuditContext("nac-upload", ActorType.SYSTEM, Purpose.PROGRAM_INTEGRITY)
USAGE = "usage: python -m app.nac upload [YYYY-MM-DD]"

log = get_logger(__name__)


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "upload" or len(argv) > 2:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        on = date.fromisoformat(argv[1]) if len(argv) == 2 else datetime.now(UTC).date()
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        try:
            done = NacUploads(session, SyntheticNac()).upload(on)
        except NacRefusedError as refused:
            print(str(refused), file=sys.stderr)
            return 1
        session.commit()
    log.info("nac_upload_sent", added=done.participants)
    # Counts only, and not how many are vulnerable: in a small batch that could point at someone.
    print(
        f"NAC upload for {done.benefit_month:%B %Y} (synthetic NAC): {done.participants} sent, "
        f"{done.without_number} without a Social Security number, "
        f"{done.without_name_or_birth_date} left out for want of a name or birth date"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
