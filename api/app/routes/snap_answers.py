"""Record answers and proof after a SNAP application is filed (#124):
docs/architecture/snap-answers.md.

For the staff who decide it. Assisters can't vouch for proof, and can't see a match in the
disqualification records. A request for each kind of answer, and none that sets a field by name.
"""

import uuid
from collections.abc import Callable
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import Permission
from app.db.base import Base
from app.db.session import get_db
from app.routes.security import authorize
from app.schemas.magi_application import StatusCheckOut
from app.schemas.msp_application import DataCheckOut
from app.schemas.snap_answers import (
    AnswerIn,
    BirthDate,
    ChangeIn,
    ContradictIn,
    DisabilityBenefits,
    Disqualifications,
    EndIn,
    EnergyAssistanceAnswer,
    ExpenseAnswer,
    HeatingOrCoolingAnswer,
    Home,
    HouseholdAnswers,
    Identity,
    ImmigrationHistory,
    ImmigrationStatusAnswer,
    IncomeAnswer,
    InterviewAnswer,
    JoinedIdOut,
    JoinedIn,
    JoinedListOut,
    LivingSituation,
    NewExpense,
    NewIncome,
    NewResource,
    OnRecordOut,
    RaceEthnicityAnswer,
    RecordKind,
    RecordsOut,
    RelationshipAnswer,
    ResourceAnswer,
    RiWorks,
    Ssn,
    StatusDeclined,
    StudentStatus,
    Together,
    UscisCheckIn,
    VerifyIn,
    WorkStatus,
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
from app.services.snap_answers import (
    AnswerError,
    NotFoundError,
    SnapAnswerService,
    TooManyNumbersError,
    Touched,
    alone,
)
from app.services.snap_applications import ApplicationNotFoundError
from app.services.snap_income_check import SnapIncomeCheck
from app.services.snap_joined import JoinError, SnapJoinService
from app.services.snap_status_check import SnapStatusCheck
from app.services.state_benefit_data import (
    StateBenefitDataClient,
    StateBenefitDataRefusedError,
    get_state_benefit_data_client,
)
from app.services.status_data import (
    StatusDataClient,
    StatusDataRefusedError,
    get_status_data_client,
)

router = APIRouter(
    prefix="/v1/snap/applications/{application_id}",
    tags=["snap"],
    dependencies=[Depends(authorize(Permission.EVIDENCE_RECORD))],
)
Db = Annotated[Session, Depends(get_db)]
WageData = Annotated[IncomeDataClient, Depends(get_income_data_client)]
BenefitData = Annotated[BenefitDataClient, Depends(get_benefit_data_client)]
StateBenefitData = Annotated[StateBenefitDataClient, Depends(get_state_benefit_data_client)]
StatusData = Annotated[StatusDataClient, Depends(get_status_data_client)]
K = RecordKind

# What the records show from each table (column names only), for the audit log.
DISCLOSED_FIELDS = {
    "person_demographic": ("date_of_birth",),
    "residence": ("living_arrangement", "address_id"),
    "address": ("line1", "line2", "city", "state", "zip5"),
    "living_group_member": ("person_id",),
    "meal_group_member": ("person_id",),
    "person_identifier": ("id_type",),  # that there is a number, and nothing of it
    "immigration_status": (
        "status",
        "status_granted_on",
        "prior_status",
        "qualifying_quarters",
        "military_connection",
    ),
    "institutional_stay": ("person_id",),
    "disability": ("determined_by",),
    "person_fact": ("fact_type_code", "attributes"),
    "relationship": ("from_person_id", "to_person_id", "rel_type"),
    "parental_control": ("controlling_person_id", "child_person_id"),
    "employment": ("hours_per_week",),
    "income": (
        *("income_type", "amount", "frequency", "hours_per_week", "business_expenses"),
        "for_person_id",
    ),
    "expense": ("expense_type", "amount", "frequency", "for_person_id"),
    "resource_valuation": ("resource_type", "fair_market_value", "encumbrance"),
    "resource_ownership": ("person_id", "ownership_share", "can_access"),
    "person_name": ("given_name", "family_name"),
    "snap_joined": ("person_id", "since", "reported_on"),
    "medicare_entitlement": ("part", "premium_free"),  # in a person's case view (#48)
}


def disclose(session: Session, rows: list[Base]) -> None:
    """Record that the response shows these rows."""
    by_table: dict[str, dict[uuid.UUID, Base]] = {}
    for row in rows:
        by_table.setdefault(row.__tablename__, {})[row.id] = row  # type: ignore[attr-defined]
    for table, shown in by_table.items():
        default_audit_log().record_disclosure(
            session, list(shown.values()), fields=DISCLOSED_FIELDS[table]
        )


def _refused(exc: Exception) -> HTTPException:
    if not isinstance(exc, AnswerError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="not found")
    problem = {"type": exc.code, "loc": list(exc.where), "msg": str(exc)}
    if isinstance(exc, TooManyNumbersError):
        wait = {"Retry-After": str(exc.retry_after)}
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=[problem], headers=wait)
    code = status.HTTP_409_CONFLICT if exc.conflict else status.HTTP_422_UNPROCESSABLE_CONTENT
    return HTTPException(code, detail=[problem])


async def _record(
    session: Session, application_id: uuid.UUID, work: Callable[[SnapAnswerService], Touched]
) -> RecordsOut:
    def run() -> RecordsOut:
        def write(service: SnapAnswerService) -> RecordsOut:
            touched = work(service)
            out = RecordsOut(records=[r.out(service.application) for r in touched.records])
            disclose(session, touched.rows)  # before the commit: unrecorded, nothing is saved
            session.commit()
            return out

        try:
            return alone(session, application_id, write)
        except (AnswerError, NotFoundError) as exc:
            session.rollback()
            raise _refused(exc) from None

    return await run_in_threadpool(run)


@router.get("/records")
async def read_records(
    application_id: uuid.UUID, session: Db, on: date | None = None
) -> OnRecordOut:
    """What a decision on this application would read: true on the application date, or on
    ``on``, such as the first day of a later month (#182)."""

    def run() -> OnRecordOut:
        try:
            service = SnapAnswerService(session, application_id)
        except (AnswerError, NotFoundError) as exc:
            raise _refused(exc) from None
        found = service.records.on(on)
        disclose(session, [row for record in found for row in record.rows])
        return OnRecordOut(
            records=[record.out(service.application) for record in found],
            latest_determination_id=service.records.latest_determination(),
        )

    return await run_in_threadpool(run)


# -- someone who joined later ------------------------------------------------------------------


@router.post("/joined", status_code=status.HTTP_201_CREATED)
async def record_joined(application_id: uuid.UUID, body: JoinedIn, session: Db) -> JoinedIdOut:
    """Someone joined the household after it applied (#182). They count from the month after."""

    def run() -> JoinedIdOut:
        def write(_: SnapAnswerService) -> JoinedIdOut:
            row = SnapJoinService(session).join(application_id, body)
            out = JoinedIdOut(person_id=row.person_id)
            session.commit()
            return out

        try:
            return alone(session, application_id, write)
        except (AnswerError, NotFoundError, ApplicationNotFoundError) as exc:
            session.rollback()
            raise _refused(exc) from None
        except JoinError as exc:
            session.rollback()
            problem = {"type": exc.code, "loc": ["body", exc.field], "msg": str(exc)}
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=[problem]) from None

    return await run_in_threadpool(run)


@router.get("/joined")
async def read_joined(application_id: uuid.UUID, session: Db) -> JoinedListOut:
    """Who joined the household after it applied, with their names, in the order they joined."""

    def run() -> JoinedListOut:
        try:
            found, rows = SnapJoinService(session).list(application_id)
        except ApplicationNotFoundError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not found") from None
        disclose(session, rows)
        return JoinedListOut(joined=found)

    return await run_in_threadpool(run)


# -- about a person ----------------------------------------------------------------------------


@router.post("/people/{person_id}/identity")
async def record_identity(
    application_id: uuid.UUID, person_id: uuid.UUID, body: AnswerIn[Identity], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.fact(K.IDENTITY, person_id, body))


@router.post("/people/{person_id}/birth-date")
async def record_birth_date(
    application_id: uuid.UUID, person_id: uuid.UUID, body: AnswerIn[BirthDate], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.birth_date(person_id, body))


@router.post("/people/{person_id}/home")
async def record_home(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[Home], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.home(person_id, body))


@router.post("/people/{person_id}/living-situation")
async def record_living_situation(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[LivingSituation], session: Db
) -> RecordsOut:
    return await _record(
        session, application_id, lambda s: s.fact(K.LIVING_SITUATION, person_id, body)
    )


@router.post("/people/{person_id}/lives-together")
async def record_lives_together(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[Together], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.lives_together(person_id, body))


@router.post("/people/{person_id}/eats-together")
async def record_eats_together(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[Together], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.eats_together(person_id, body))


@router.post("/people/{person_id}/ssn")
async def record_ssn(
    application_id: uuid.UUID, person_id: uuid.UUID, body: AnswerIn[Ssn], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.ssn(person_id, body))


@router.post("/people/{person_id}/immigration-status")
async def record_immigration_status(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    body: ChangeIn[ImmigrationStatusAnswer],
    session: Db,
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.immigration_status(person_id, body))


@router.post("/people/{person_id}/immigration-history")
async def record_immigration_history(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    body: ChangeIn[ImmigrationHistory],
    session: Db,
) -> RecordsOut:
    return await _record(
        session, application_id, lambda s: s.fact(K.IMMIGRATION_HISTORY, person_id, body)
    )


@router.post("/people/{person_id}/disability-benefits")
async def record_disability_benefits(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    body: AnswerIn[DisabilityBenefits],
    session: Db,
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.disability_benefit(person_id, body))


@router.post("/people/{person_id}/disqualifications")
async def record_disqualifications(
    application_id: uuid.UUID,
    person_id: uuid.UUID,
    body: AnswerIn[Disqualifications],
    session: Db,
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.disqualifications(person_id, body))


@router.post("/people/{person_id}/student-status")
async def record_student_status(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[StudentStatus], session: Db
) -> RecordsOut:
    return await _record(
        session, application_id, lambda s: s.fact(K.STUDENT_STATUS, person_id, body)
    )


@router.post("/people/{person_id}/work-status")
async def record_work_status(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[WorkStatus], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.fact(K.WORK_STATUS, person_id, body))


@router.post("/people/{person_id}/ri-works-coverage")
async def record_ri_works_coverage(
    application_id: uuid.UUID, person_id: uuid.UUID, body: ChangeIn[RiWorks], session: Db
) -> RecordsOut:
    return await _record(
        session, application_id, lambda s: s.fact(K.RI_WORKS_COVERAGE, person_id, body)
    )


@router.post("/people/{person_id}/status-declined")
async def record_status_declined(
    application_id: uuid.UUID, person_id: uuid.UUID, body: AnswerIn[StatusDeclined], session: Db
) -> RecordsOut:
    """That the household chose not to give this person's status. Refused while a status is on
    record: giving one ends the decline instead."""
    return await _record(
        session, application_id, lambda s: s.fact(K.STATUS_DECLINED, person_id, body)
    )


# -- about the household, and what it receives, pays and owns ----------------------------------


@router.post("/household")
async def record_household(
    application_id: uuid.UUID, body: ChangeIn[HouseholdAnswers], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.fact(K.HOUSEHOLD, None, body))


@router.post("/energy-assistance")
async def record_energy_assistance(
    application_id: uuid.UUID, body: ChangeIn[EnergyAssistanceAnswer], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.fact(K.ENERGY_ASSISTANCE, None, body))


@router.post("/interview")
async def record_interview(
    application_id: uuid.UUID, body: AnswerIn[InterviewAnswer], session: Db
) -> RecordsOut:
    """An interview of the household for this application, held or missed (#45)."""
    return await _record(session, application_id, lambda s: s.interview(body))


@router.post("/race-ethnicity")
async def record_race_ethnicity(
    application_id: uuid.UUID, body: AnswerIn[RaceEthnicityAnswer], session: Db
) -> RecordsOut:
    """The applicant's own race and ethnicity, if they want to say (7 CFR 272.6(g))."""
    return await _record(session, application_id, lambda s: s.race_ethnicity(body))


@router.post("/heating-or-cooling")
async def record_heating_or_cooling(
    application_id: uuid.UUID, body: ChangeIn[HeatingOrCoolingAnswer], session: Db
) -> RecordsOut:
    return await _record(
        session, application_id, lambda s: s.fact(K.HEATING_OR_COOLING, None, body)
    )


@router.post("/relationships")
async def record_relationship(
    application_id: uuid.UUID, body: AnswerIn[RelationshipAnswer], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.relationship(body))


@router.post("/income/{record_id}")
async def record_income(
    application_id: uuid.UUID, record_id: uuid.UUID, body: ChangeIn[IncomeAnswer], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.income(record_id, body))


@router.post("/expenses/{record_id}")
async def record_expense(
    application_id: uuid.UUID, record_id: uuid.UUID, body: ChangeIn[ExpenseAnswer], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.expense(record_id, body))


@router.post("/resources/{record_id}")
async def record_resource(
    application_id: uuid.UUID, record_id: uuid.UUID, body: AnswerIn[ResourceAnswer], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.resource(record_id, body))


# -- added or ended after filing (#182) --------------------------------------------------------


@router.post("/income")
async def add_income(
    application_id: uuid.UUID, body: ChangeIn[NewIncome], session: Db
) -> RecordsOut:
    """An income that is not on record: begun since, or left off the application."""
    return await _record(session, application_id, lambda s: s.new_income(body))


@router.post("/expenses")
async def add_expense(
    application_id: uuid.UUID, body: ChangeIn[NewExpense], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.new_expense(body))


@router.post("/resources")
async def add_resource(
    application_id: uuid.UUID, body: ChangeIn[NewResource], session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.new_resource(body))


@router.post("/income/{record_id}/end")
async def end_income(
    application_id: uuid.UUID, record_id: uuid.UUID, body: EndIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.end(record_id, K.INCOME, body))


@router.post("/expenses/{record_id}/end")
async def end_expense(
    application_id: uuid.UUID, record_id: uuid.UUID, body: EndIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.end(record_id, K.EXPENSES, body))


@router.post("/resources/{record_id}/end")
async def end_resource(
    application_id: uuid.UUID, record_id: uuid.UUID, body: EndIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.end(record_id, K.RESOURCES, body))


# -- electronic sources (#43) ------------------------------------------------------------------


async def _ask[T](
    session: Session, application_id: uuid.UUID, ask: Callable[[SnapAnswerService], T]
) -> T:
    """Ask an electronic source and record what it says, or nothing if it refuses."""

    def run() -> T:
        def write(service: SnapAnswerService) -> T:
            out = ask(service)
            session.commit()
            return out

        try:
            return alone(session, application_id, write)
        except (AnswerError, NotFoundError) as exc:
            session.rollback()
            raise _refused(exc) from None
        except (
            IncomeDataRefusedError,
            BenefitDataRefusedError,
            StateBenefitDataRefusedError,
            StatusDataRefusedError,
        ) as exc:
            session.rollback()
            where = ("path", "application_id")
            raise _refused(AnswerError("refused", where, str(exc), conflict=True)) from None

    return await run_in_threadpool(run)


@router.post("/income-check")
async def check_income(
    application_id: uuid.UUID,
    session: Db,
    wages: WageData,
    benefits: BenefitData,
    state_benefits: StateBenefitData,
) -> DataCheckOut:
    """Ask wage data, SSA, and the agencies for unemployment insurance and TANF about everyone
    on the application with a Social Security number. What a benefit agency pays is verified upon
    receipt; wage data is a lead that has to be verified (7 CFR 273.2(f)(9)). Says how many were
    asked, never what was found: read ``/records``. 409 ``refused`` if a source wouldn't be asked,
    and then nothing is recorded."""

    def ask(service: SnapAnswerService) -> DataCheckOut:
        checked = SnapIncomeCheck(service, wages, benefits, state_benefits).check()
        return DataCheckOut(asked=checked.asked, without_ssn=checked.without_ssn)

    return await _ask(session, application_id, ask)


@router.post("/status-check")
async def check_status(
    application_id: uuid.UUID, session: Db, statuses: StatusData
) -> StatusCheckOut:
    """Ask SAVE about every noncitizen on the application who gave a status that isn't proved and
    has a Social Security number (7 CFR 273.2(f)(10)). A status it confirms is verified. Any other
    stays as it is: send USCIS Form G-845 and record that with ``uscis-check``. Says how many,
    never who or what: read ``/records``. 409 ``refused`` if the source wouldn't be asked, and then
    nothing is recorded."""

    def ask(service: SnapAnswerService) -> StatusCheckOut:
        checked = SnapStatusCheck(service, statuses).check()
        return StatusCheckOut(
            asked=checked.asked, confirmed=checked.confirmed, without_ssn=checked.without_ssn
        )

    return await _ask(session, application_id, ask)


# -- proof, and what another source says -------------------------------------------------------


@router.post("/records/{record_id}/verify")
async def verify_record(
    application_id: uuid.UUID, record_id: uuid.UUID, body: VerifyIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.verify(record_id, body))


@router.post("/records/{record_id}/contradict")
async def contradict_record(
    application_id: uuid.UUID, record_id: uuid.UUID, body: ContradictIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.contradict(record_id, body))


@router.post("/records/{record_id}/rule-out")
async def rule_out_record(
    application_id: uuid.UUID, record_id: uuid.UUID, body: VerifyIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.rule_out(record_id, body))


@router.post("/records/{record_id}/uscis-check")
async def send_record_to_uscis(
    application_id: uuid.UUID, record_id: uuid.UUID, body: UscisCheckIn, session: Db
) -> RecordsOut:
    return await _record(session, application_id, lambda s: s.uscis_check(record_id, body))
