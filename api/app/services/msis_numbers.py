"""The State's short number for a person, shared by every file sent to CMS that needs one: T-MSIS's
MSIS-IDENTIFICATION-NUM (#50) and the buy-in exchange's agency client ID (#52). A person gets one
the first time either file names them, and keeps it: a row is never changed or deleted
(``app/models/tmsis.py``)."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.tmsis import MsisId


def msis_number(session: Session, person: uuid.UUID) -> MsisId:
    """The person's number, given now if they have none yet."""
    session.execute(
        insert(MsisId).values(person_id=person).on_conflict_do_nothing(index_elements=["person_id"])
    )
    return session.scalars(select(MsisId).where(MsisId.person_id == person)).one()
