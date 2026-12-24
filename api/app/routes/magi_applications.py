"""MAGI Medicaid applications (#42): docs/architecture/magi-application.md. The work of each
endpoint is shared with the other applications decided from the evidence."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.routes.msp_applications import (
    SsiDeterminationsOut,
    decide,
    decisions,
    file,
    listed,
    recorded,
)
from app.routes.security import authorize
from app.schemas.magi_application import (
    CommunityEngagementAnswerIn,
    IncomeCheckOut,
    IncomeExplanationIn,
    IncomeProofIn,
    MagiApplicationIn,
    StatusCheckOut,
    StatusProofIn,
)
from app.schemas.msp_application import (
    DecideMspIn,
    ForMonthIn,
    SsiApplicationListIn,
    SsiApplicationOut,
    SsiApplicationPage,
    SsiDeterminationSummary,
)
from app.schemas.snap_application import SnapApplicationCreated
from app.services.application_proof import NothingToProveError, NotOnApplicationError
from app.services.community_engagement import CommunityEngagementService
from app.services.income_data import (
    IncomeDataClient,
    IncomeDataRefusedError,
    get_income_data_client,
)
from app.services.magi_applications import MagiApplicationService
from app.services.magi_status import MagiStatusService
from app.services.magi_verification import MagiVerificationService
from app.services.snap_applications import ApplicationNotFoundError
from app.services.status_data import (
    StatusDataClient,
    StatusDataRefusedError,
    get_status_data_client,
)

router = APIRouter(prefix="/v1/magi/applications", tags=["magi"])
Db = Annotated[Session, Depends(get_db)]
IncomeData = Annotated[IncomeDataClient, Depends(get_income_data_client)]
StatusData = Annotated[StatusDataClient, Depends(get_status_data_client)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: MagiApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its household's facts as evidence, in one transaction. A
    retry with the same ``submission_key`` returns the one recorded, with 200."""
    return await file(MagiApplicationService(session), body, response, session)


@router.get("")
async def list_applications(
    how: Annotated[SsiApplicationListIn, Query()],
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationPage:
    """A page of applications, newest first. Each row shows only the applicant's name, the
    dates and whether it is decided."""
    return await listed(MagiApplicationService(session), how, session)


@router.get("/{application_id}")
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationOut:
    """The application's dates and its people, with whether each one applies. 404 if unknown."""
    return await recorded(MagiApplicationService(session), application_id, session)


@router.get("/{application_id}/determinations")
async def list_determinations(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Db,
) -> list[SsiDeterminationSummary]:
    """The decisions on the application, newest first. 404 if unknown."""
    return await decisions(MagiApplicationService(session), application_id, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying, from the evidence on record, and grant a period
    to each one who passes. 409 when nothing can be decided yet, and then nothing is recorded."""
    service = MagiApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)


@router.post("/{application_id}/income-check")
async def check_income(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
    client: IncomeData,
    body: ForMonthIn | None = None,
) -> IncomeCheckOut:
    """Ask the income data sources about everyone on the application who gave a Social Security
    number, and record what they found beside what was reported (#43). Says how many were asked,
    never what was found. For the month that renews a period, it begins the renewal (#365). 404 if
    unknown; 409 ``refused`` if the source wouldn't be asked."""

    month = body.month if body is not None else None

    def run() -> IncomeCheckOut:
        try:
            checked = MagiVerificationService(session, client).check_income(application_id, month)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except IncomeDataRefusedError as exc:
            problem = {"type": "refused", "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return IncomeCheckOut(
            asked=checked.asked, found=checked.found, without_ssn=checked.without_ssn
        )

    return await run_in_threadpool(run)


@router.post("/{application_id}/income-explanation", status_code=status.HTTP_204_NO_CONTENT)
async def explain_income(
    application_id: uuid.UUID,
    body: IncomeExplanationIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record the reasonable explanation a person gave for a difference in income (#43). 404 if
    the application is unknown or the person isn't on it."""

    def run() -> Response:
        service = MagiVerificationService(session, get_income_data_client())
        try:
            service.explain(application_id, body.person_id, body.explanation)
        except (ApplicationNotFoundError, NotOnApplicationError):
            raise HTTPException(status_code=404, detail="not found") from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)


@router.post("/{application_id}/community-engagement", status_code=status.HTTP_204_NO_CONTENT)
async def record_community_engagement(
    application_id: uuid.UUID,
    body: CommunityEngagementAnswerIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record a person's community engagement after filing (#46, 42 CFR 435.557(b)(4)): what
    they did in each month, and what excludes them, as said, documented or found by the worker.
    404 if the application is unknown or the person isn't on it."""

    def run() -> Response:
        service = CommunityEngagementService(session, MagiApplicationService(session))
        try:
            service.record(application_id, body)
        except (ApplicationNotFoundError, NotOnApplicationError):
            raise HTTPException(status_code=404, detail="not found") from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)


@router.post("/{application_id}/income-proof", status_code=status.HTTP_204_NO_CONTENT)
async def prove_income(
    application_id: uuid.UUID,
    body: IncomeProofIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record that documents prove the income a person reported (#43): every item of it on the
    application date not proved yet. 404 if the application is unknown or the person isn't on
    it; 409 ``nothing_to_prove`` if they have no such income."""

    def run() -> Response:
        service = MagiVerificationService(session, get_income_data_client())
        try:
            service.prove_income(application_id, body.person_id)
        except (ApplicationNotFoundError, NotOnApplicationError):
            raise HTTPException(status_code=404, detail="not found") from None
        except NothingToProveError as exc:
            problem = {"type": "nothing_to_prove", "loc": ["body", "person_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)


@router.post("/{application_id}/status-check")
async def check_status(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
    client: StatusData,
    body: ForMonthIn | None = None,
) -> StatusCheckOut:
    """Ask SSA and SAVE about everyone on the application whose citizenship or immigration
    status isn't verified and who gave a Social Security number (#43). A status they confirm
    becomes verified; one they don't has its reasonable opportunity period counted from today.
    Says how many were asked, never what was found. For the month that renews a period, it begins
    the renewal (#365). 404 if unknown; 409 ``refused`` if the sources wouldn't be asked."""

    month = body.month if body is not None else None

    def run() -> StatusCheckOut:
        try:
            checked = MagiStatusService(session, client).check_status(application_id, month)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except StatusDataRefusedError as exc:
            problem = {"type": "refused", "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return StatusCheckOut(
            asked=checked.asked, confirmed=checked.confirmed, without_ssn=checked.without_ssn
        )

    return await run_in_threadpool(run)


@router.post("/{application_id}/status-proof", status_code=status.HTTP_204_NO_CONTENT)
async def prove_status(
    application_id: uuid.UUID,
    body: StatusProofIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record that documents prove the status a person said they have (#43). 404 if the
    application is unknown or the person isn't on it; 409 ``nothing_to_prove`` if their status
    is verified already."""

    def run() -> Response:
        service = MagiStatusService(session, get_status_data_client())
        try:
            service.prove_status(application_id, body.person_id)
        except (ApplicationNotFoundError, NotOnApplicationError):
            raise HTTPException(status_code=404, detail="not found") from None
        except NothingToProveError as exc:
            problem = {"type": "nothing_to_prove", "loc": ["body", "person_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)
