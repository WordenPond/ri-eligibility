"""``python -m app.interop fhir PERSON DAY FILE`` and ``python -m app.interop fhir-access PERSON
FILE``: one person's Medicaid record on a day, or their access history, as an HL7 FHIR R4 bundle
(#49).

PERSON is this system's id of the person; DAY (YYYY-MM-DD) the day the record is of. Only a test
bundle is written: it refuses to run in production and refuses anyone with a real Social Security
number. Nothing is sent anywhere. It prints and logs counts, never anything about the person. See
docs/architecture/fhir.md.
"""

import json
import sys
import uuid
from datetime import date, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.audit import ActorType, AuditContext, Purpose, acting_as
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_engine
from app.interop.fhir.bundle import REASONS, FhirRefusedError, PersonBundle, access_history
from app.notices.snap import RHODE_ISLAND
from app.services.person import PersonNotFoundError

# Administering the person's coverage (42 CFR 431.302), as the X12 834 files are.
RECORD = AuditContext("fhir-record", ActorType.SYSTEM, Purpose.CASE_MANAGEMENT)
ACCESS = AuditContext("fhir-access", ActorType.SYSTEM, Purpose.AUDIT_REVIEW)
USAGE = "usage: python -m app.interop fhir PERSON YYYY-MM-DD FILE | fhir-access PERSON FILE"

log = get_logger(__name__)


def _arguments(argv: list[str]) -> tuple[uuid.UUID, date | None, Path] | None:
    try:
        if len(argv) == 4 and argv[0] == "fhir":
            return uuid.UUID(argv[1]), date.fromisoformat(argv[2]), Path(argv[3])
        if len(argv) == 3 and argv[0] == "fhir-access":
            return uuid.UUID(argv[1]), None, Path(argv[2])
    except ValueError:
        pass
    return None


def main(argv: list[str]) -> int:
    parsed = _arguments(argv)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    person, on, out = parsed
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    made = datetime.now(RHODE_ISLAND)
    who = RECORD if on is not None else ACCESS
    with Session(get_engine(), expire_on_commit=False) as session, acting_as(who):
        try:
            run = (
                PersonBundle(session).write(person, on, made)
                if on is not None
                else access_history(session, person, made)
            )
        except FhirRefusedError as refused:
            print(str(refused), file=sys.stderr)
            return 1
        except PersonNotFoundError:
            print("nobody on record has that id", file=sys.stderr)
            return 1
        written = json.dumps(run.bundle, indent=2, ensure_ascii=False)
        out.write_text(written + "\n", encoding="utf-8")
        session.commit()
    log.info("fhir_bundle_written", added=run.resources.total())
    print(f"FHIR R4 test bundle: {run.resources.total()} resources")
    for kind, count in sorted(run.resources.items()):
        print(f"  {kind}: {count}")
    for reason, count in sorted(run.left_out.items()):
        print(f"  left out, {REASONS[reason]}: {count}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
