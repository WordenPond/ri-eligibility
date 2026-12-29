"""Applications for Medicaid long-term services and supports (#231):
docs/architecture/ltss-application.md."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import (
    AssetData,
    BenefitData,
    SsiDeterminationsOut,
    StatusData,
    WageData,
    ask_status,
    check_assets,
    check_income,
    decide,
    decisions,
    disclosed,
    file,
    listed,
    prove,
    record_status,
    recorded,
)
from app.routes.security import authorize
from app.schemas.ltss_application import LtssAnswersIn, LtssAnswersOut, LtssApplicationIn
from app.schemas.msp_application import (
    DataCheckOut,
    DecideMspIn,
    ForMonthIn,
    ProofIn,
    SsiApplicationListIn,
    SsiApplicationOut,
    SsiApplicationPage,
    SsiDeterminationSummary,
    StatusAnswerIn,
    StatusCheckOut,
    StatusProofIn,
)
from app.schemas.snap_application import SnapApplicationCreated
from app.services.ltss_answers import LtssAnswerService
from app.services.ltss_applications import LtssApplicationService
from app.services.msp_answers import AnswerRefusedError
from app.services.snap_applications import ApplicationNotFoundError

router = APIRouter(prefix="/v1/ltss/applications", tags=["ltss"])
Db = Annotated[Session, Depends(get_db)]
ANSWERS_DISCLOSED_FIELDS = {
    "application": ("application_date", "applicant_person_id"),
    "application_person": ("person_id", "ref"),
    "person_fact": (
        "setting",
        "level",
        "medical_expenses",
        "transfers_open",
        "share_answered",
        "equity_value",
        "exemption",
    ),
    "medicare_entitlement": ("part", "premium_free"),
    "expense": ("expense_type", "amount"),
}


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: LtssApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its facts as evidence, in one transaction. A retry with the
    same ``submission_key`` returns the one recorded, with 200."""
    return await file(LtssApplicationService(session), body, response, session)


@router.get("")
async def list_applications(
    how: Annotated[SsiApplicationListIn, Query()],
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationPage:
    """A page of applications, newest first, as for MSP. Only LTSS applications: EAD ones share
    the program, and are listed with EAD."""
    return await listed(LtssApplicationService(session), how, session)


@router.get("/{application_id}")
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationOut:
    """The application's dates and its people, with whether each one applies. 404 if unknown."""
    return await recorded(LtssApplicationService(session), application_id, session)


@router.get("/{application_id}/determinations")
async def list_determinations(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Db,
) -> list[SsiDeterminationSummary]:
    """The decisions on the application, newest first: whom, which month, and the outcome."""
    return await decisions(LtssApplicationService(session), application_id, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for the applicant, from the evidence on record: the month of application
    by default, or a later one, or one before it that the application asked for. 409 when
    nothing can be decided yet, and then nothing is recorded."""
    service = LtssApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)


def _answers(session: Session, application_id: uuid.UUID, write: Any = None) -> LtssAnswersOut:
    """Record what ``write`` records, if anything, then show what is on record (404 for an
    unknown application, 409 for an answer refused, and nothing is then recorded)."""
    service = LtssAnswerService(session)
    try:
        if write is not None:
            write(service)
        found = service.on_record(application_id)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="application not found") from None
    except AnswerRefusedError as refused:
        problem = {"type": refused.code, "loc": list(refused.loc), "msg": str(refused)}
        raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
    disclosed(session, found.rows, ANSWERS_DISCLOSED_FIELDS)
    session.commit()
    return found.out


@router.get("/{application_id}/answers")
async def read_answers(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> LtssAnswersOut:
    """What a decision reads about the applicant's care, and what is still open. 404 if
    unknown."""
    return await run_in_threadpool(_answers, session, application_id)


@router.post("/{application_id}/answers")
async def answer(
    application_id: uuid.UUID,
    body: LtssAnswersIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> LtssAnswersOut:
    """Record answers given after filing (#42), such as the level of care the State's assessment
    found, then show what is on record. 404 if unknown; 409, with nothing recorded, for an
    answer that contradicts what is on record."""

    def write(service: LtssAnswerService) -> None:
        service.record(application_id, body)

    return await run_in_threadpool(_answers, session, application_id, write)


@router.post("/{application_id}/income-proof", status_code=status.HTTP_204_NO_CONTENT)
async def prove_income(
    application_id: uuid.UUID,
    body: ProofIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record that documents prove the income a person reported (#43): every item of it on the
    application date not proved yet. 404 if unknown; 409 ``nothing_to_prove``."""
    return await prove(LtssApplicationService(session), application_id, body, "income", session)


@router.post("/{application_id}/resource-proof", status_code=status.HTTP_204_NO_CONTENT)
async def prove_resources(
    application_id: uuid.UUID,
    body: ProofIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record that documents prove the value of the resources a person owns (#43): every one on
    the application date not proved yet. 404 if unknown; 409 ``nothing_to_prove``."""
    return await prove(LtssApplicationService(session), application_id, body, "resources", session)


@router.post("/{application_id}/asset-check")
async def ask_about_assets(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
    client: AssetData,
    body: ForMonthIn | None = None,
) -> DataCheckOut:
    """Ask the asset verification system about everyone on the application who gave a Social
    Security number (#43). Says how many were asked, never what was found. For the
    month that renews a period, it begins the renewal (#365). 404 if unknown; 409 ``refused``
    if it wouldn't be asked."""
    service = LtssApplicationService(session)
    return await check_assets(service, application_id, client, session, body or ForMonthIn())


@router.post("/{application_id}/income-check")
async def ask_about_income(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
    wages: WageData,
    benefits: BenefitData,
    body: ForMonthIn | None = None,
) -> DataCheckOut:
    """Ask wage data and SSA about everyone on the application who gave a Social Security
    number (#43). Says how many were asked, never what was found. For the month that renews a
    period, it begins the renewal (#365). 404 if unknown; 409 ``refused`` if a source wouldn't be
    asked."""
    service = LtssApplicationService(session)
    return await check_income(
        service, application_id, wages, benefits, session, body or ForMonthIn()
    )


@router.post("/{application_id}/status-check")
async def ask_about_status(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
    client: StatusData,
    body: ForMonthIn | None = None,
) -> StatusCheckOut:
    """Ask SSA and SAVE about everyone applying whose citizenship or immigration status isn't
    verified and who gave a Social Security number (#43). A status they confirm becomes verified;
    one they don't has its reasonable opportunity period counted from today. Says how many were
    asked, never what was found. For the month that renews a period, it begins the renewal (#365).
    404 if unknown; 409 ``refused`` if the sources wouldn't be asked."""
    service = LtssApplicationService(session)
    return await ask_status(service, application_id, client, session, body or ForMonthIn())


@router.post("/{application_id}/status-proof", status_code=status.HTTP_204_NO_CONTENT)
async def prove_status(
    application_id: uuid.UUID,
    body: StatusProofIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record that documents prove the status a person said they have (#43). 404 if unknown; 409
    ``nothing_to_prove``."""
    return await record_status(LtssApplicationService(session), application_id, body, session)


@router.post("/{application_id}/status-answer", status_code=status.HTTP_204_NO_CONTENT)
async def answer_status(
    application_id: uuid.UUID,
    body: StatusAnswerIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record what someone applying says about their status after filing (#43). 404 if unknown;
    409 ``already_proved``, with nothing recorded, when the status on record is proved."""
    return await record_status(LtssApplicationService(session), application_id, body, session)
