"""Write the filing record of an application: who applied, for which program, and when. Every kind
of application is filed here, on its own or as part of one filing for several programs (#42)."""

import uuid
from collections.abc import Mapping, Sequence
from datetime import date

from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.models.application import Application, ApplicationPerson, ApplicationStatus
from app.rules import Program
from app.services.application_drafts import close_filed
from app.services.audit import audit_rows


def file_application(
    session: Session,
    program: Program,
    on: date,
    applicant: str,
    refs: Sequence[str],
    ids: Mapping[str, uuid.UUID],
    *,
    submission_key: uuid.UUID | None = None,
    digest: str | None = None,
    filing_id: uuid.UUID | None = None,
    kind: str | None = None,
) -> tuple[Application, list[ApplicationPerson]]:
    """File an application of ``refs``, in that order, whose person ids are ``ids``. ``digest`` is
    what was submitted with ``submission_key``, and is kept only with one. ``kind``: which
    application it is, where several share ``program``."""
    application = Application(
        program=program,
        kind=kind,
        application_date=on,
        applicant_person_id=ids[applicant],
        status=ApplicationStatus.SUBMITTED,
        created_by=current_context().actor_id,
        submission_key=submission_key,
        content_hash=digest if submission_key is not None else None,
        filing_id=filing_id,
    )
    session.add(application)
    session.flush()
    listed = [
        ApplicationPerson(application_id=application.id, person_id=ids[ref], ref=ref, position=n)
        for n, ref in enumerate(refs)
    ]
    session.add_all(listed)
    session.flush()
    audit_rows(session, AuditAction.CREATE, [application, *listed])
    # A draft saved with this key to finish later is finished now (#42).
    close_filed(session, submission_key)
    return application, listed
