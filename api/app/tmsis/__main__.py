"""``python -m app.tmsis eligible YYYY-MM FILE [SEQUENCE]``: the T-MSIS Eligible file (#50).

Writes the fixed-length Eligible file for the reporting month to FILE: everyone with Medicaid or
an MSP on record, each segment from its first day (a true full file refresh). SEQUENCE is how many
files for that month this is (1 by default). Only a test file is written: it refuses to run in
production and refuses any real Social Security number. Nothing is sent anywhere. It prints and
logs counts, never anything about a person. See docs/architecture/tmsis.md.
"""

import sys
from datetime import date
from datetime import datetime as dt
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.notices.snap import RHODE_ISLAND
from app.tmsis.coding import REASONS
from app.tmsis.eligible import EligibleFile, EligibleRefusedError
from app.tmsis.layout import LayoutError

# T-MSIS is reported to CMS for program oversight and integrity (42 CFR 433.112(b)(14)).
ACTOR = AuditContext("tmsis-eligible", ActorType.SYSTEM, Purpose.PROGRAM_INTEGRITY)
USAGE = "usage: python -m app.tmsis eligible YYYY-MM FILE [SEQUENCE]"

log = get_logger(__name__)


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4) or argv[0] != "eligible":
        print(USAGE, file=sys.stderr)
        return 2
    try:
        month = date.fromisoformat(f"{argv[1]}-01")
        sequence = int(argv[3]) if len(argv) == 4 else 1
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    out = Path(argv[2])
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    today = dt.now(RHODE_ISLAND).date()
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        try:
            run = EligibleFile(session).write(month, today, sequence)
        except (EligibleRefusedError, LayoutError) as refused:
            # Which element, never its value: nothing is written.
            print(str(refused), file=sys.stderr)
            return 1
        out.write_text("".join(f"{line}\n" for line in run.lines), encoding="ascii")
        session.commit()
    log.info("tmsis_eligible_written", added=run.people)
    print(f"T-MSIS Eligible file for {month:%B %Y} (test file): {run.people} people")
    for record_id, count in sorted(run.records.items()):
        print(f"  {record_id}: {count} records")
    for reason, count in sorted(run.left_out.items()):
        print(f"  left out, {REASONS[reason]}: {count}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
