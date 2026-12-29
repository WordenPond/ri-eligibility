"""Who signed an application, and its Medicaid renewal forms (#42):
docs/architecture/signed-forms.md."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.base import Base
from app.db.session import get_db
from app.routes.msp_applications import disclosed
from app.routes.security import authorize
from app.schemas.one_application import SignatureOut
from app.schemas.signed_form import MaySignOut, SignedFormIn, SignedFormOut
from app.services.signed_forms import Signable, SignedFormRefusedError, SignedForms

router = APIRouter(prefix="/v1/signed-forms/{application_id}", tags=["signed forms"])
Db = Annotated[Session, Depends(get_db)]
Reader = Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))]
Worker = Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))]
FIELDS = {
    "person_fact": ("form", "month", "signed_as", "name", "method", "signed_on", "received_on"),
    "application_signature": ("signed_as", "signed_name", "attestation", "language", "signed_at"),
}


class SignedFormsOut(BaseModel):
    """``online``: how the application was signed when it was filed online. ``forms``: what a worker
    recorded. ``representatives``: who may sign something of it, as named now."""

    online: SignatureOut | None
    forms: list[SignedFormOut]
    representatives: list[MaySignOut]


async def _answer(
    session: Session,
    application_id: uuid.UUID,
    act: Callable[[SignedForms, Signable], object] | None = None,
) -> SignedFormsOut:
    """Do what was asked, if anything, and show what is on record after it."""

    def run() -> SignedFormsOut:
        signed = SignedForms(session)
        try:
            of = signed.of_application(application_id)
            if act is not None:
                act(signed, of)
        except LookupError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        except SignedFormRefusedError as refused:
            code = (
                status.HTTP_409_CONFLICT
                if refused.code == "already_signed"
                else status.HTTP_422_UNPROCESSABLE_CONTENT
            )
            problem = {"type": refused.code, "loc": ["body", refused.field], "msg": str(refused)}
            raise HTTPException(code, detail=[problem]) from None
        forms, named = signed.on_record(of), signed.may_sign(of)
        shown = SignedFormsOut(
            online=None if of.online is None else SignatureOut.of(of.online),
            forms=[SignedFormOut.of(row, signed.named(of, row)) for row in forms],
            representatives=[MaySignOut(name=d.value.name, forms=may) for d, may in named],
        )
        rows: list[Base] = [*forms, *(d.row for d, _ in named)]
        if of.online is not None:
            rows.append(of.online)
        if rows:
            disclosed(session, rows, FIELDS)
        session.commit()
        return shown

    return await run_in_threadpool(run)


@router.get("")
async def read_signed_forms(application_id: uuid.UUID, _: Reader, session: Db) -> SignedFormsOut:
    """Who signed the application and its renewal forms. 404 if unknown."""
    return await _answer(session, application_id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def record_signed_form(
    application_id: uuid.UUID, body: SignedFormIn, _: Worker, session: Db
) -> SignedFormsOut:
    """Record who signed the application or a renewal form. 409 ``already_signed``; 422
    ``future_date``, ``signer_not_for_snap``, ``month_needed``, ``received_needed``,
    ``received_before_signed``, ``not_a_renewal`` or ``only_renewal``."""
    return await _answer(session, application_id, lambda s, of: s.record(of, body))


@router.post("/{form_id}/retraction")
async def retract_signed_form(
    application_id: uuid.UUID, form_id: uuid.UUID, _: Worker, session: Db
) -> SignedFormsOut:
    """It was recorded in error. Its history is kept."""
    return await _answer(session, application_id, lambda s, of: s.retract(of, form_id))
