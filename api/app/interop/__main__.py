"""One person's Medicaid record on a day, or who used it, as other systems read it (#49):

    python -m app.interop fhir PERSON DAY FILE          an HL7 FHIR R4 bundle
    python -m app.interop niem PERSON DAY FILE          a NIEM 6.0 message
    python -m app.interop fhir-access PERSON FILE       their access history, an HL7 FHIR R4 bundle

PERSON is this system's id of the person; DAY (YYYY-MM-DD) the day the record is of. Only a test
file is written: it refuses to run in production and refuses anyone with a real Social Security
number. Nothing is sent anywhere. It prints and logs counts, never anything about the person. See
docs/architecture/fhir.md and docs/architecture/niem.md.
"""

import json
import sys
import uuid
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.interop.fhir.bundle import PersonBundle, access_history
from app.interop.niem import writer as niem
from app.interop.record import REASONS, ExchangeRefusedError
from app.notices.snap import RHODE_ISLAND
from app.services.person import PersonNotFoundError

# Administering the person's coverage (42 CFR 431.302), as the X12 834 files are.
FHIR = AuditContext("fhir-record", ActorType.SYSTEM, Purpose.CASE_MANAGEMENT)
NIEM = AuditContext("niem-record", ActorType.SYSTEM, Purpose.CASE_MANAGEMENT)
ACCESS = AuditContext("fhir-access", ActorType.SYSTEM, Purpose.AUDIT_REVIEW)
AS = {"fhir": FHIR, "niem": NIEM, "fhir-access": ACCESS}
USAGE = "usage: python -m app.interop fhir|niem PERSON YYYY-MM-DD FILE | fhir-access PERSON FILE"

log = get_logger(__name__)


def _arguments(argv: list[str]) -> tuple[str, uuid.UUID, date | None, Path] | None:
    try:
        match argv:
            case ["fhir" | "niem" as kind, person, day, out]:
                return kind, uuid.UUID(person), date.fromisoformat(day), Path(out)
            case ["fhir-access", person, out]:
                return "fhir-access", uuid.UUID(person), None, Path(out)
    except ValueError:
        pass
    return None


def _write(
    session: Session, kind: str, person: uuid.UUID, on: date | None
) -> tuple[str, dict[str, Any], Counter[str], Counter[str]]:
    """What the file is, the file, and how many of what is in it and was left out."""
    made = datetime.now(RHODE_ISLAND)
    if on is not None and kind == "niem":
        message = niem.write(session, person, on, made)
        return "NIEM 6.0 test message", message.message, message.objects, message.left_out
    bundle = (
        access_history(session, person, made)
        if on is None
        else PersonBundle(session).write(person, on, made)
    )
    said = f"FHIR R4 test bundle: {bundle.resources.total()} resources"
    return said, bundle.bundle, bundle.resources, bundle.left_out


def main(argv: list[str]) -> int:
    parsed = _arguments(argv)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    kind, person, on, out = parsed
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(AS[kind]):
        try:
            said, content, counts, left_out = _write(session, kind, person, on)
        except ExchangeRefusedError as refused:
            print(str(refused), file=sys.stderr)
            return 1
        except PersonNotFoundError:
            print("nobody on record has that id", file=sys.stderr)
            return 1
        written = json.dumps(content, indent=2, ensure_ascii=False)
        out.write_text(written + "\n", encoding="utf-8")
        session.commit()
    log.info("exchange_file_written", added=counts.total())
    print(said)
    for name, count in sorted(counts.items()):
        print(f"  {name}: {count}")
    for reason, count in sorted(left_out.items()):
        print(f"  left out, {REASONS[reason]}: {count}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
