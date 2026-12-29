"""A person's case view (#48): the applications they are on, the coverage they have been granted,
every determination about them, and every version of every record about them.

Nothing here is stored for the view. Applications, determinations and eligibility segments keep
the keys they have (ADR 0008); the view reads them by person.
"""

import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Any, cast

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.temporal import VerificationStatus
from app.models.application import Application, ApplicationPerson, SnapJoined
from app.models.case import Case, CaseStatus
from app.models.determinations import Determination, EligibilitySegment
from app.models.facts import PersonFact
from app.models.household import ParentalControl, Relationship
from app.models.person import NameUse, Person, PersonName
from app.models.status import MedicareEntitlement
from app.notices.snap import RHODE_ISLAND
from app.rules import Program
from app.schemas.person_case import (
    ApplicationKind,
    CaseApplicationOut,
    CaseDeathOut,
    CaseDeterminationOut,
    CaseOut,
    CaseRenewalOut,
    CoverageOut,
    StaffCaseOut,
)
from app.schemas.snap_answers import RecordKind
from app.services.cases import CaseService
from app.services.community_engagement import EXCLUSION, MONTH
from app.services.deaths import CODE as DEATH
from app.services.deaths import Deaths
from app.services.medicaid_renewals import RenewalReader
from app.services.medicare_number import MedicareNumbers
from app.services.person import PersonService
from app.services.renewals_due import RenewalsDue
from app.services.snap_applications import as_said
from app.services.snap_history import SnapHistory
from app.services.snap_records import Record, fact_answers, relationship
from app.services.ssi_applications import Shown

K = RecordKind

# How an application of a program shared by several kinds is told apart: by the answers its
# applicant has on record, as the lists of each kind tell their own (ssi_applications.py).
_ANSWERS: dict[str, ApplicationKind] = {"ead_answers": "ead", "ltss_answers": "ltss"}
_KINDS: dict[Program, ApplicationKind] = {
    Program.SNAP: "snap",
    Program.MSP: "msp",
    Program.MAGI_MEDICAID: "magi",
}

# Registered facts that no SNAP record covers.
_FACTS = {
    "level_of_care": K.LEVEL_OF_CARE,
    "asset_transfer": K.ASSET_TRANSFER,
    MONTH: K.COMMUNITY_ENGAGEMENT,
    EXCLUSION: K.COMMUNITY_ENGAGEMENT_EXCLUSION,
    DEATH: K.DEATH,
}


def kinds_of(
    session: Session, applications: Iterable[Application]
) -> dict[uuid.UUID, ApplicationKind | None]:
    """Which worker's page shows each application, by its id: ``_KINDS`` for a program with only
    one, or else what the application says, or else which of ``_ANSWERS`` its applicant has on
    record. ``None`` when it can't be told (no page shows the program, or more than one answer
    is on record)."""
    listed = list(applications)
    applicants = {a.applicant_person_id for a in listed if a.program not in _KINDS}
    answers: dict[uuid.UUID, set[str]] = {}
    if applicants:
        for person, code in session.execute(
            select(PersonFact.person_id, PersonFact.fact_type_code).where(
                PersonFact.person_id.in_(applicants),
                PersonFact.fact_type_code.in_(list(_ANSWERS)),
            )
        ):
            answers.setdefault(person, set()).add(code)

    def kind(a: Application) -> ApplicationKind | None:
        if a.program in _KINDS:
            return _KINDS[a.program]
        if a.program is not Program.NON_MAGI_MEDICAID:
            return None
        if a.kind is not None:
            return cast(ApplicationKind, a.kind)
        found = answers.get(a.applicant_person_id, set())
        # Only one kind, or it can't be told which: then no page is offered for it.
        return _ANSWERS[next(iter(found))] if len(found) == 1 else None

    return {a.id: kind(a) for a in listed}


class PersonNotFoundError(LookupError):
    pass


def _found(session: Session, person_id: uuid.UUID) -> None:
    if session.get(Person, person_id) is None:
        raise PersonNotFoundError(str(person_id))


def _month(row: Determination) -> date | None:
    found = row.dates.get("benefit_month") or row.dates.get("service_month")
    return date.fromisoformat(found) if found else None


class PersonCase:
    """Raises ``PersonNotFoundError``."""

    def __init__(self, session: Session, person_id: uuid.UUID) -> None:
        _found(session, person_id)
        self.session = session
        self.person_id = person_id

    def read(self) -> Shown[CaseOut]:
        name = self._name()
        applications = self._applications()
        segments = self._coverage()
        determinations = self._determinations()
        renewals = RenewalReader(self.session)
        today = datetime.now(RHODE_ISLAND).date()
        out = CaseOut(
            person_id=self.person_id,
            given_name=name.given_name if name else None,
            family_name=name.family_name if name else None,
            applications=[
                CaseApplicationOut(
                    application_id=a.id,
                    program=a.program,
                    kind=kind,
                    application_date=a.application_date,
                    status=a.status,
                    applicant=a.applicant_person_id == self.person_id,
                )
                for a, kind in applications
            ],
            coverage=[
                CoverageOut(
                    program=s.program,
                    eligibility_group=s.eligibility_group,
                    start=cast(date, s.period.lower),
                    end=s.period.upper,
                    determination_id=s.determination_id,
                    ended_by_determination_id=s.ended_by_determination_id,
                    goes_on=renewals.goes_on(s, today),
                )
                for s in segments
            ],
            determinations=[
                CaseDeterminationOut(
                    determination_id=d.id,
                    application_id=d.application_id,
                    program=d.program,
                    rule_id=d.rule_id,
                    month=_month(d),
                    created_at=d.created_at,
                    outcome=d.outcome,
                    demo=d.demo,
                    about_them=d.person_id == self.person_id,
                )
                for d in determinations
            ],
        )
        rows: list[Base] = [
            *([name] if name else []),
            *(a for a, _ in applications),
            *segments,
            *determinations,
        ]
        return Shown(out, rows)

    def for_staff(self) -> Shown[StaffCaseOut]:
        """``read``, with what only a worker sees: a death, a Medicare number and renewals."""
        case = self.read()
        today = datetime.now(RHODE_ISLAND).date()
        died = Deaths(self.session).on_record(self.person_id)
        number = MedicareNumbers(self.session).on_record(self.person_id, today)
        due = self._renewals(today)
        out = StaffCaseOut(
            **dict(case.out),
            death=CaseDeathOut(
                died_on=cast(date, died.valid_period.lower),
                reported_by=fact_answers(died)["reported_by"],
                confirmed=died.verification_status is VerificationStatus.VERIFIED,
            )
            if died
            else None,
            medicare_number=None
            if number is None
            else "verified"
            if number.verification_status is VerificationStatus.VERIFIED
            else "unverified",
            renewals=[renewal for _, renewal in due],
        )
        shown: list[Base] = [
            *([died] if died else []),
            *([number] if number else []),
            *(row for row, _ in due),
        ]
        return Shown(out, [*case.rows, *shown])

    def _name(self) -> PersonName | None:
        """Their legal name today."""
        names = PersonService(self.session).names.as_of(
            datetime.now(UTC).date(),
            where=(PersonName.person_id == self.person_id,),
            name_use=NameUse.LEGAL,
        )
        return next(iter(names), None)

    def _renewals(self, today: date) -> list[tuple[Case, CaseRenewalOut]]:
        """Their cases with something to renew, the soonest first. A SNAP household's case is
        its applicant's."""
        waiting, cases = RenewalsDue(self.session), CaseService(self.session)
        rows = self.session.scalars(
            select(Case).where(
                Case.case_head_person_id.in_(cases.people.records_of(self.person_id)),
                Case.status == CaseStatus.OPEN,
            )
        ).all()
        found = [
            (
                case,
                CaseRenewalOut(
                    program=case.program,
                    last_day=last,
                    application_id=cases.latest_application(case.id, case.case_head_person_id),
                ),
            )
            for case in rows
            if (last := waiting.last_day(case, today)) is not None
        ]
        return sorted(found, key=lambda each: (each[1].last_day, each[1].program))

    def _applications(self) -> list[tuple[Application, ApplicationKind | None]]:
        """The applications they are on, or joined later, newest first."""
        on = select(ApplicationPerson.application_id).where(
            ApplicationPerson.person_id == self.person_id
        )
        joined = select(SnapJoined.application_id).where(SnapJoined.person_id == self.person_id)
        rows = list(
            self.session.scalars(
                select(Application)
                .where(
                    or_(
                        Application.applicant_person_id == self.person_id,
                        Application.id.in_(on),
                        Application.id.in_(joined),
                    )
                )
                .order_by(Application.application_date.desc(), Application.created_at.desc())
            )
        )
        kinds = kinds_of(self.session, rows)
        return [(a, kinds[a.id]) for a in rows]

    def _coverage(self) -> list[EligibilitySegment]:
        """The eligibility on record now, the latest first."""
        return list(
            self.session.scalars(
                select(EligibilitySegment)
                .where(
                    EligibilitySegment.person_id == self.person_id,
                    func.upper_inf(EligibilitySegment.recorded_period),
                )
                .order_by(EligibilitySegment.period.desc(), EligibilitySegment.id)
            )
        )

    def _determinations(self) -> list[Determination]:
        """Every determination about them, or with facts about them in it, newest first."""
        return list(
            self.session.scalars(
                select(Determination)
                .where(
                    or_(
                        Determination.person_id == self.person_id,
                        Determination.other_person_ids.contains([self.person_id]),
                    )
                )
                .order_by(Determination.created_at.desc(), Determination.id)
            )
        )


class PersonHistory(SnapHistory):
    """Every version of every record about one person, whatever application it came with, and
    the records that SNAP has none of: Medicare, the level of care, transfers of assets, community
    engagement and a death.

    Not who lives or eats with whom: that is said of a household on an application, and its
    history is that application's (``SnapHistory``). Raises ``PersonNotFoundError``."""

    def __init__(self, session: Session, person_id: uuid.UUID) -> None:
        _found(session, person_id)
        self.session = session
        self.applicant = person_id
        self.people = [person_id]
        self.refs = {person_id: str(person_id)}
        self.since = None

    def _records(self) -> Iterable[Record]:
        yield from super()._records()
        for row in self._of_people(MedicareEntitlement):
            yield Record(K.MEDICARE, row, row.person_id, _medicare(row))
        for fact in self._of_people(PersonFact, PersonFact.fact_type_code.in_(list(_FACTS))):
            yield Record(_FACTS[fact.fact_type_code], fact, fact.person_id, fact_answers(fact))

    def _together(self, kind: RecordKind, model: Any, group: str) -> Iterable[Record]:
        return ()

    def _relationships(self) -> Iterable[Record]:
        """Theirs with anyone. The other person is named by id."""
        me = self.applicant
        ends = or_(Relationship.from_person_id == me, Relationship.to_person_id == me)
        for row in self._all(Relationship, ends):
            other = row.to_person_id if row.from_person_id == me else row.from_person_id
            if said := as_said(row, {me: str(me), other: str(other)}):
                yield relationship(said.kind, uuid.UUID(said.a), uuid.UUID(said.b), row)
        control = or_(
            ParentalControl.controlling_person_id == me, ParentalControl.child_person_id == me
        )
        for c in self._all(ParentalControl, control):
            yield relationship("parental_control", c.controlling_person_id, c.child_person_id, c)


def _medicare(row: MedicareEntitlement) -> dict[str, Any]:
    return {"part": row.part.value, "premium_free": row.premium_free}
