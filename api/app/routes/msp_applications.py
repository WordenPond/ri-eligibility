"""Medicare Savings Program applications (#231): docs/architecture/msp-application.md. The work
of both endpoints is shared with the other applications decided by the SSI method."""

import uuid
from datetime import date, datetime
from itertools import groupby
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import Permission, Principal
from app.db.session import get_db
from app.db.temporal import EvidenceSource
from app.notices.snap import RHODE_ISLAND
from app.routes.determinations import disclose
from app.routes.security import authorize
from app.routes.snap_applications import submission_changed
from app.schemas.determination import DeterminationOut
from app.schemas.msp_application import (
    DataCheckOut,
    DecideMspIn,
    FiguresIn,
    ForMonthIn,
    MedicareAnswersIn,
    MspAnswersOut,
    MspApplicationIn,
    ProofIn,
    SsiApplicationListIn,
    SsiApplicationOut,
    SsiApplicationPage,
    SsiDeterminationSummary,
    StatusAnswerIn,
    StatusCheckOut,
    StatusProofIn,
)
from app.schemas.snap_application import PersonRefOut, SnapApplicationCreated
from app.services.application_proof import (
    ApplicationProof,
    NothingToProveError,
    NotOnApplicationError,
)
from app.services.application_status import ApplicationStatus, StatusProvedError
from app.services.asset_data import (
    AssetDataClient,
    AssetDataRefusedError,
    get_asset_data_client,
)
from app.services.audit import default_audit_log
from app.services.benefit_data import (
    BenefitDataClient,
    BenefitDataRefusedError,
    get_benefit_data_client,
)
from app.services.income_data import (
    IncomeDataClient,
    IncomeDataRefusedError,
    get_income_data_client,
)
from app.services.msp_answers import AnswerRefusedError, MspAnswerService
from app.services.msp_applications import MspApplicationService
from app.services.snap_applications import ApplicationNotFoundError, SubmissionConflictError
from app.services.snap_determinations import CannotDecideError
from app.services.ssi_applications import ApplicationService
from app.services.ssi_assets import SsiAssetService
from app.services.ssi_income import SsiIncomeService
from app.services.status_data import (
    StatusDataClient,
    StatusDataRefusedError,
    get_status_data_client,
)

router = APIRouter(prefix="/v1/msp/applications", tags=["msp"])
Db = Annotated[Session, Depends(get_db)]
AssetData = Annotated[AssetDataClient, Depends(get_asset_data_client)]
WageData = Annotated[IncomeDataClient, Depends(get_income_data_client)]
StatusData = Annotated[StatusDataClient, Depends(get_status_data_client)]
BenefitData = Annotated[BenefitDataClient, Depends(get_benefit_data_client)]


SEGMENT_FIELDS = ["person_id", "eligibility_group", "period", "determination_id"]
# What each read shows from each table (column names only), for the audit log.
LIST_DISCLOSED_FIELDS = {
    "application": ("application_date", "applicant_person_id", "status", "created_at"),
    "person_name": ("given_name", "family_name"),
}
DISCLOSED_FIELDS = {
    **LIST_DISCLOSED_FIELDS,
    "application_person": ("person_id", "ref"),
    "person_fact": ("applying",),
}
DETERMINATION_LIST_FIELDS = ["person_id", "dates", "outcome", "created_at"]
ANSWERS_DISCLOSED_FIELDS = {
    "application": ("application_date", "applicant_person_id"),
    "application_person": ("person_id", "ref"),
    "person_fact": (
        "applying",
        "without_part_a",
        "part_b_immunosuppressive_only",
        "may_buy_part_a_after_work",
        "figures_not_reported",
    ),
    "medicare_entitlement": ("part", "premium_free"),
}


class GrantedOut(BaseModel):
    """A period a decision made someone eligible for, from ``start`` until the day before
    ``end``."""

    person_id: uuid.UUID
    determination_id: uuid.UUID
    eligibility_group: str
    start: date
    end: date


class SsiDeterminationsOut(BaseModel):
    """One determination for each person applying, the applicant first, and the eligibility
    those that passed granted: none for a decision that gives nothing more than is on record."""

    determinations: list[DeterminationOut]
    granted: list[GrantedOut]


async def file(
    service: ApplicationService[Any, Any], body: Any, response: Response, session: Session
) -> SnapApplicationCreated:
    """Record an application, or return the one recorded with the same key (200)."""

    def run() -> SnapApplicationCreated:
        try:
            application, listed, replayed = service.submit(body)
        except SubmissionConflictError:
            raise submission_changed() from None
        if replayed:
            response.status_code = status.HTTP_200_OK
        default_audit_log().record_disclosure(
            session, listed, fields=["application_id", "person_id", "ref"]
        )
        session.commit()
        return SnapApplicationCreated(
            application_id=application.id,
            people=[PersonRefOut(ref=p.ref, person_id=p.person_id) for p in listed],
        )

    return await run_in_threadpool(run)


def disclosed(session: Session, rows: list[Any], fields: dict[str, tuple[str, ...]]) -> None:
    """Record what a read showed, one event for each table."""
    ordered = sorted(rows, key=lambda row: row.__tablename__)
    for table, same in groupby(ordered, key=lambda row: row.__tablename__):
        default_audit_log().record_disclosure(session, list(same), fields=fields[table])


async def listed(
    service: ApplicationService[Any, Any], how: SsiApplicationListIn, session: Session
) -> SsiApplicationPage:
    def run() -> SsiApplicationPage:
        found = service.list_applications(how)
        disclosed(session, found.rows, LIST_DISCLOSED_FIELDS)
        return found.out

    return await run_in_threadpool(run)


async def recorded(
    service: ApplicationService[Any, Any], application_id: uuid.UUID, session: Session
) -> SsiApplicationOut:
    def run() -> SsiApplicationOut:
        try:
            found = service.as_recorded(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        disclosed(session, found.rows, DISCLOSED_FIELDS)
        return found.out

    return await run_in_threadpool(run)


async def decisions(
    service: ApplicationService[Any, Any], application_id: uuid.UUID, session: Session
) -> list[SsiDeterminationSummary]:
    def run() -> list[SsiDeterminationSummary]:
        try:
            found = service.list_determinations(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        if found.rows:
            default_audit_log().record_disclosure(
                session, found.rows, fields=DETERMINATION_LIST_FIELDS
            )
        return found.out

    return await run_in_threadpool(run)


async def decide(
    service: ApplicationService[Any, Any],
    application_id: uuid.UUID,
    how: DecideMspIn,
    session: Session,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying; 409, with nothing recorded, when nothing can be
    decided yet. 422 for a ``received_on`` that is still ahead."""
    if how.received_on is not None and how.received_on > datetime.now(RHODE_ISLAND).date():
        problem = {"type": "invalid_date", "loc": ["body", "received_on"], "msg": "Still ahead"}
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[problem])

    def run() -> SsiDeterminationsOut:
        try:
            rows, granted = service.determine(application_id, how.month, how.received_on)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except CannotDecideError as exc:
            problem = {"type": exc.code, "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        shown = [disclose(session, row) for row in rows]  # before the commit
        if granted:
            default_audit_log().record_disclosure(
                session, [g.segment for g in granted], fields=SEGMENT_FIELDS
            )
        session.commit()
        return SsiDeterminationsOut(
            determinations=shown,
            granted=[
                GrantedOut(
                    person_id=g.person_id,
                    determination_id=g.determination_id,
                    eligibility_group=g.eligibility_group,
                    start=g.start,
                    end=g.end,
                )
                for g in granted
            ],
        )

    return await run_in_threadpool(run)


@router.post("", status_code=status.HTTP_201_CREATED)
async def submit_application(
    body: MspApplicationIn,
    response: Response,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_WRITE))],
    session: Db,
) -> SnapApplicationCreated:
    """Record the application and its facts as evidence, in one transaction. A retry with the
    same ``submission_key`` returns the one recorded, with 200."""
    return await file(MspApplicationService(session), body, response, session)


@router.get("")
async def list_applications(
    how: Annotated[SsiApplicationListIn, Query()],
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationPage:
    """A page of applications, newest first, for a worker looking for one. Filters by date filed
    and by whether it is decided. Each row shows only the applicant's name, the dates and whether
    it is decided."""
    return await listed(MspApplicationService(session), how, session)


@router.get("/{application_id}")
async def read_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.PERSON_READ))],
    session: Db,
) -> SsiApplicationOut:
    """The application's dates and its people, with whether each one applies. 404 if unknown."""
    return await recorded(MspApplicationService(session), application_id, session)


@router.get("/{application_id}/determinations")
async def list_determinations(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_READ))],
    session: Db,
) -> list[SsiDeterminationSummary]:
    """The decisions on the application, newest first: whom and which month each is about, and
    its outcome. 404 if unknown."""
    return await decisions(MspApplicationService(session), application_id, session)


@router.post("/{application_id}/determine", status_code=status.HTTP_201_CREATED)
async def determine_application(
    application_id: uuid.UUID,
    _: Annotated[Principal, Depends(authorize(Permission.DETERMINATION_CREATE))],
    session: Db,
    body: DecideMspIn | None = None,
) -> SsiDeterminationsOut:
    """Decide a month for each person applying, from the evidence on record. 409 when nothing
    can be decided yet, and then nothing is recorded."""
    service = MspApplicationService(session)
    return await decide(service, application_id, body or DecideMspIn(), session)


async def prove(
    service: ApplicationService[Any, Any],
    application_id: uuid.UUID,
    body: ProofIn,
    what: str,
    session: Session,
) -> Response:
    """Record that documents prove ``what`` (``income`` or ``resources``) the person reported
    on the application date (#43). 404 if the application is unknown or the person isn't on it;
    409 ``nothing_to_prove`` if nothing of it is left to prove."""

    def run() -> Response:
        proof = ApplicationProof(service)
        record = proof.prove_income if what == "income" else proof.prove_resources
        try:
            record(application_id, body.person_id)
        except (ApplicationNotFoundError, NotOnApplicationError):
            raise HTTPException(status_code=404, detail="not found") from None
        except NothingToProveError as exc:
            problem = {"type": "nothing_to_prove", "loc": ["body", "person_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)


async def ask_status(
    service: ApplicationService[Any, Any],
    application_id: uuid.UUID,
    client: StatusDataClient,
    session: Session,
    how: ForMonthIn,
) -> StatusCheckOut:
    """Ask SSA and SAVE about everyone applying whose status isn't verified (#43)."""

    def run() -> StatusCheckOut:
        try:
            checked = ApplicationStatus(service, client).check_status(application_id, how.month)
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


async def record_status(
    service: ApplicationService[Any, Any],
    application_id: uuid.UUID,
    body: StatusProofIn | StatusAnswerIn,
    session: Session,
) -> Response:
    """Record that documents prove a status, or what someone says about theirs (#43)."""

    def run() -> Response:
        statuses = ApplicationStatus(service, get_status_data_client())
        try:
            if isinstance(body, StatusAnswerIn):
                source = EvidenceSource(body.source)
                statuses.say_status(application_id, body.person_id, body, source)
            else:
                statuses.prove_status(application_id, body.person_id)
        except (ApplicationNotFoundError, NotOnApplicationError):
            raise HTTPException(status_code=404, detail="not found") from None
        except (NothingToProveError, StatusProvedError) as exc:
            code = "already_proved" if isinstance(exc, StatusProvedError) else "nothing_to_prove"
            problem = {"type": code, "loc": ["body", "person_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return await run_in_threadpool(run)


async def check_assets(
    service: ApplicationService[Any, Any],
    application_id: uuid.UUID,
    client: AssetDataClient,
    session: Session,
    body: ForMonthIn,
) -> DataCheckOut:
    """Ask the asset verification system about everyone on the application who gave a Social
    Security number, and record what it found beside what was reported (#43). Says how many
    were asked, never what was found. 404 if unknown; 409 ``refused`` if it wouldn't be asked,
    and then nothing is recorded."""

    def run() -> DataCheckOut:
        try:
            checked = SsiAssetService(service, client).check_assets(application_id, body.month)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except AssetDataRefusedError as exc:
            problem = {"type": "refused", "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return DataCheckOut(asked=checked.asked, without_ssn=checked.without_ssn)

    return await run_in_threadpool(run)


async def check_income(
    service: ApplicationService[Any, Any],
    application_id: uuid.UUID,
    wages: IncomeDataClient,
    benefits: BenefitDataClient,
    session: Session,
    body: ForMonthIn,
) -> DataCheckOut:
    """Ask wage data and SSA about everyone on the application who gave a Social Security
    number, and record what they found beside what was reported (#43). Says how many were asked,
    never what was found. 404 if unknown; 409 ``refused`` if a source wouldn't be asked, and then
    nothing is recorded."""

    def run() -> DataCheckOut:
        try:
            asking = SsiIncomeService(service, wages, benefits)
            checked = asking.check_income(application_id, body.month)
        except ApplicationNotFoundError:
            raise HTTPException(status_code=404, detail="application not found") from None
        except (IncomeDataRefusedError, BenefitDataRefusedError) as exc:
            problem = {"type": "refused", "loc": ["path", "application_id"], "msg": str(exc)}
            raise HTTPException(status.HTTP_409_CONFLICT, detail=[problem]) from None
        session.commit()
        return DataCheckOut(asked=checked.asked, without_ssn=checked.without_ssn)

    return await run_in_threadpool(run)


def _answers(session: Session, application_id: uuid.UUID, write: Any = None) -> MspAnswersOut:
    """Record what ``write`` records, if anything, then show what is on record (404 for an
    unknown application or person, 409 for an answer refused, and nothing is then recorded)."""
    service = MspAnswerService(session)
    try:
        if write is not None:
            write(service)
        found = service.on_record(application_id)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="application not found") from None
    except AnswerRefusedError as refused:
        if refused.not_found:
            raise HTTPException(status_code=404, detail="person not on the application") from None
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
) -> MspAnswersOut:
    """What a decision reads about each person's Medicare, and whether the income and resources
    are reported. 404 if unknown."""
    return await run_in_threadpool(_answers, session, application_id)


@router.post("/{application_id}/people/{person_id}/medicare")
async def answer_medicare(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    body: MedicareAnswersIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> MspAnswersOut:
    """Record one person's Medicare answers, then show what is on record. 409, with nothing
    recorded, for an answer that contradicts a Medicare record on file."""

    def write(service: MspAnswerService) -> None:
        service.medicare(application_id, person_id, body)

    return await run_in_threadpool(_answers, session, application_id, write)


@router.post("/{application_id}/figures")
async def answer_figures(
    application_id: uuid.UUID,
    body: FiguresIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> MspAnswersOut:
    """Record the income and resources of an application filed without them, then show what is
    on record. 409 when it has them already."""

    def write(service: MspAnswerService) -> None:
        service.figures(application_id, body)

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
    return await prove(MspApplicationService(session), application_id, body, "income", session)


@router.post("/{application_id}/resource-proof", status_code=status.HTTP_204_NO_CONTENT)
async def prove_resources(
    application_id: uuid.UUID,
    body: ProofIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record that documents prove the value of the resources a person owns (#43): every one on
    the application date not proved yet. 404 if unknown; 409 ``nothing_to_prove``."""
    return await prove(MspApplicationService(session), application_id, body, "resources", session)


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
    service = MspApplicationService(session)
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
    service = MspApplicationService(session)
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
    service = MspApplicationService(session)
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
    return await record_status(MspApplicationService(session), application_id, body, session)


@router.post("/{application_id}/status-answer", status_code=status.HTTP_204_NO_CONTENT)
async def answer_status(
    application_id: uuid.UUID,
    body: StatusAnswerIn,
    _: Annotated[Principal, Depends(authorize(Permission.EVIDENCE_RECORD))],
    session: Db,
) -> Response:
    """Record what someone applying says about their status after filing (#43). 404 if unknown;
    409 ``already_proved``, with nothing recorded, when the status on record is proved."""
    return await record_status(MspApplicationService(session), application_id, body, session)
