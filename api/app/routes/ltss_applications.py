"""Applications for Medicaid long-term services and supports (#231):
docs/architecture/ltss-application.md."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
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
    file,
    listed,
    prove,
    record_status,
    recorded,
)
from app.routes.security import authorize
from app.schemas.ltss_application import LtssApplicationIn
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
from app.services.ltss_applications import LtssApplicationService

router = APIRouter(prefix="/v1/ltss/applications", tags=["ltss"])
Db = Annotated[Session, Depends(get_db)]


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
