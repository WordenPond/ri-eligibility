"""A person's case view (#48): docs/architecture/case-view.md.

For those who may see a determination, as the history of a SNAP application is (assisters may
not: they would see a match in the disqualification records).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import DETERMINATION_LIST_FIELDS, SEGMENT_FIELDS, disclosed
from app.routes.security import authorize
from app.routes.snap_answers import disclose
from app.schemas.person_case import CaseHistoryOut, StaffCaseOut
from app.services.person_case import PersonCase, PersonHistory, PersonNotFoundError

router = APIRouter(prefix="/v1/people/{person_id}", tags=["people"])

# What the case shows from each table (column names only), for the audit log.
CASE_DISCLOSED_FIELDS = {
    "person_name": ("given_name", "family_name"),
    "person_fact": ("fact_type_code", "attributes"),  # a death
    "person_identifier": ("id_type",),  # that there is a Medicare number, and nothing of it
    "eligibility_case": ("program", "case_head_person_id", "renewal_due_date"),
    "application": ("program", "application_date", "applicant_person_id", "status"),
    "eligibility_segment": (*SEGMENT_FIELDS, "program", "ended_by_determination_id"),
    "determination": (*DETERMINATION_LIST_FIELDS, "program", "rule_id", "application_id"),
}


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="person not found")


@router.get("")
async def read_case(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> StaffCaseOut:
    """Their name, whether they died or have a Medicare number on record, the applications they
    are on, their coverage, what is to be renewed and every decision about them."""

    def run() -> StaffCaseOut:
        try:
            found = PersonCase(session, person_id).for_staff()
        except PersonNotFoundError:
            raise _not_found() from None
        disclosed(session, found.rows, CASE_DISCLOSED_FIELDS)
        return found.out

    return await run_in_threadpool(run)


@router.get("/history")
async def read_history(
    person_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Annotated[Session, Depends(get_db)],
) -> CaseHistoryOut:
    """Every version of every record about them, by whom and when, also what was ruled out."""

    def run() -> CaseHistoryOut:
        try:
            history = PersonHistory(session, person_id)
        except PersonNotFoundError:
            raise _not_found() from None
        found = history.read()
        disclose(session, [row for each in found for row in each.rows])
        return CaseHistoryOut(records=history.out(found))

    return await run_in_threadpool(run)
