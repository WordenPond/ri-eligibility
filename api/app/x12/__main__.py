"""``python -m app.x12 834 KIND PLAN DAY FILE``: an X12 834 file for a managed care plan (#51).

KIND is one of the State's 834 files (``rite_care_roster``, ``rite_care_daily``,
``expansion_payment``, ``expansion_adjustment``, ``rhp_payment``, ``rhp_adjustment``,
``rite_smiles``); PLAN the plan's number; DAY (YYYY-MM-DD) the day a daily file reports, or any day
of a monthly file's month. Only a test file is written (ISA15 ``T``): it refuses to run in
production and refuses any real Social Security number. Nothing is sent anywhere. It prints and
logs counts, never anything about a person. See docs/architecture/x12-834.md.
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
from app.x12.enrollment import REASONS, SENT_ANYWAY, EnrollmentFile, X12RefusedError

# Enrollment sent to the plans that serve the members, as case management: administering each
# member's coverage (42 CFR 431.302(a), (c)), as the MMA file's exchange with CMS is.
ACTOR = AuditContext("x12-834", ActorType.SYSTEM, Purpose.CASE_MANAGEMENT)
USAGE = "usage: python -m app.x12 834 KIND PLAN YYYY-MM-DD FILE"

log = get_logger(__name__)


def main(argv: list[str]) -> int:
    if len(argv) != 5 or argv[0] != "834":
        print(USAGE, file=sys.stderr)
        return 2
    try:
        day = date.fromisoformat(argv[3])
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    kind, plan, out = argv[1], argv[2], Path(argv[4])
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    made = dt.now(RHODE_ISLAND)
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        try:
            run = EnrollmentFile(session).write(kind, plan, day, made)
        except X12RefusedError as refused:
            # Which rule or element, never a value: nothing is written.
            print(str(refused), file=sys.stderr)
            return 1
        out.write_text("\n".join(run.lines) + "\n", encoding="ascii")
        session.commit()
    log.info("x12_834_written", added=run.members)
    print(f"834 {kind} for plan {plan} (test file, control number {run.control_number}):")
    print(f"  {run.members} member loops")
    for code, count in sorted(run.transactions.items()):
        print(f"  {code}: {count}")
    for reason, count in sorted(run.left_out.items()):
        how = "sent anyway" if reason in SENT_ANYWAY else "left out"
        print(f"  {how}, {REASONS[reason]}: {count}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
