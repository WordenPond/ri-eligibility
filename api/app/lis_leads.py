"""``python -m app.lis_leads take-in FILE [YYYY-MM-DD]``: take in a day's Extra Help leads (#215).

SSA sends the State the data of the Extra Help applications it decided, every working day
(CMS SMDL #10-003). The State's file transfer turns each record into one JSON object a line
(``app.schemas.lis_lead.LisLead``); this records each as a Medicare Savings Program application
received on the day given (today by default). Run it from the deployment's own scheduler; this
repository schedules nothing. A lead sent again is not recorded twice. A line that can't be taken
in is named by its number and why, never by what it says, and the others are still taken in.
It prints and logs counts, never anything about a person. See docs/architecture/lis-leads.md.
"""

import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.schemas.lis_lead import LisLead
from app.services.lis_leads import LeadError, LisLeadService

ACTOR = AuditContext("lis-leads", ActorType.SYSTEM, Purpose.ELIGIBILITY_DETERMINATION)
USAGE = "usage: python -m app.lis_leads take-in FILE [YYYY-MM-DD]"

log = get_logger(__name__)


@dataclass
class Counts:
    taken_in: int = 0
    already: int = 0
    numbers_on_record: int = 0
    refused: list[tuple[int, str]] = field(default_factory=list)  # line number, why


def take_in(session: Session, lines: list[str], received_on: date) -> Counts:
    """Take in every lead of a file; the caller commits."""
    service, counts = LisLeadService(session), Counts()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            lead = LisLead.model_validate_json(line)
            done = service.take_in(lead, received_on)
        except ValidationError as invalid:
            # The first error's code and place, never its input (hidden by the schema).
            first = invalid.errors(include_input=False, include_url=False)[0]
            where = ".".join(str(part) for part in first["loc"])
            counts.refused.append(
                (number, f"{first['type']} at {where}" if where else first["type"])
            )
            continue
        except LeadError as refused:
            counts.refused.append((number, refused.code))
            continue
        if done.already:
            counts.already += 1
        else:
            counts.taken_in += 1
            counts.numbers_on_record += done.numbers_on_record
    return counts


def main(argv: list[str]) -> int:
    if not 2 <= len(argv) <= 3 or argv[0] != "take-in":
        print(USAGE, file=sys.stderr)
        return 2
    try:
        received_on = date.fromisoformat(argv[2]) if len(argv) == 3 else datetime.now(UTC).date()
        lines = Path(argv[1]).read_text(encoding="utf-8").splitlines()
    except (ValueError, OSError):
        print(USAGE, file=sys.stderr)
        return 2
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(ACTOR):
        counts = take_in(session, lines, received_on)
        session.commit()
    log.info(
        "lis_leads_taken_in",
        added=counts.taken_in,
        unchanged=counts.already,
        refused=len(counts.refused),
    )
    print(
        f"Extra Help leads received {received_on:%B %-d, %Y}: {counts.taken_in} taken in as "
        f"applications, {counts.already} taken in before, {len(counts.refused)} refused; "
        f"{counts.numbers_on_record} Social Security numbers already on record for someone"
    )
    for number, why in counts.refused:
        print(f"line {number}: {why}")
    return 1 if counts.refused else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
