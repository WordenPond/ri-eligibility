"""``python -m app.buy_in daily SINCE`` and ``python -m app.buy_in biec``: the State buy-in
exchange with CMS (#52).

``daily`` sends what changed on record since ``SINCE``, an ISO 8601 date and time with its
offset: when the last exchange was made. Run it every business day from the deployment's own
scheduler, each time with the last one's time (42 CFR 406.26(a)(1)(i), 407.40(c)(4)); this
repository schedules nothing. ``biec`` sends the Part B buy-in eligibility code of every record
open now: once, 5 to 7 business days after the first exchange, and again 3 business days after a
code 99 was rejected (CMS tip sheet of 2020-09-28). Only the synthetic CMS exists, so outside
production this shows what would be sent, and in production it refuses. It prints and logs
counts, never anything about a person. See docs/architecture/buy-in.md.
"""

import sys
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.services.buy_in import BuyInExchange, BuyInSummary
from app.services.mma import MmaRefusedError, SyntheticCms

# CMS bills the State the Medicare premiums of the people it names.
ACTOR = AuditContext("buy-in-exchange", ActorType.SYSTEM, Purpose.ELIGIBILITY_DETERMINATION)
USAGE = "usage: python -m app.buy_in daily SINCE | biec"

log = get_logger(__name__)


def _arguments(argv: list[str]) -> tuple[str, datetime | None] | None:
    """The kind of exchange and, for ``daily``, the time of the last one; None if they don't
    parse."""
    if argv == ["biec"]:
        return "biec", None
    if len(argv) != 2 or argv[0] != "daily":
        return None
    try:
        since = datetime.fromisoformat(argv[1])
    except ValueError:
        return None
    return ("daily", since) if since.tzinfo is not None else None


def main(argv: list[str]) -> int:
    parsed = _arguments(argv)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    kind, since = parsed
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    now = datetime.now(UTC)
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        exchange = BuyInExchange(session, SyntheticCms())
        try:
            done: BuyInSummary = exchange.daily(since, now) if since else exchange.biec(now)
        except MmaRefusedError as refused:
            print(str(refused), file=sys.stderr)
            return 1
        session.commit()
    total = sum(done.sent.values())
    log.info("buy_in_sent", added=total)
    counts = ", ".join(f"{k}: {v}" for k, v in sorted(done.sent.items())) or "nothing"
    print(
        f"Buy-in {kind} exchange (synthetic CMS): {total} records ({counts}), "
        f"{done.left_out} people left out for want of a Medicare number, name or birth date"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
