"""Record community engagement for a MAGI application (#46):
docs/architecture/community-engagement.md.

What someone did in a month is the fact ``community_engagement``, recorded for that month only.
What excludes them is ``community_engagement_exclusion``, from the application date. Said again,
the fact on record is corrected: a month as a whole, and exclusions answer by answer, so that
answering one question later never erases another. Income is never recorded here: it is the
income records.

Callers own the transaction. Nothing about a person is logged.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.base import Base
from app.db.temporal import EvidenceSource
from app.models.application import Application
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.notices import NoticeDelivery
from app.models.status import (
    DisabilityFact,
    DisabilitySource,
    FacilityType,
    InstitutionalStay,
    MedicarePart,
)
from app.notices.snap import RHODE_ISLAND
from app.rules import Outcome, Program
from app.rules.programs.magi.application import magi_application
from app.rules.programs.magi.community_engagement import (
    ASKED,
    MONTHS,
    EngagementFacts,
    EngagementMonth,
    Enrollment,
    Exclusion,
    Hardship,
    NoticeGiven,
    Said,
    assessment,
)
from app.rules.programs.magi.household import HouseholdFacts
from app.rules.programs.snap.certification import add_months
from app.rules.programs.snap.eligibility import snap_eligibility
from app.schemas.magi_application import CommunityEngagementAnswerIn, CommunityEngagementIn
from app.services.application_proof import NotOnApplicationError
from app.services.determinations import conclusions
from app.services.evidence import Provenance
from app.services.facts import PersonFactService, current_attributes
from app.services.snap_applications import EvidenceReader
from app.services.ssi_applications import ApplicationService

if TYPE_CHECKING:
    from app.services.magi_applications import MagiApplicationService

log = get_logger(__name__)

MONTH = "community_engagement"
EXCLUSION = "community_engagement_exclusion"


def record_engagement(
    facts: PersonFactService,
    who: uuid.UUID,
    said: CommunityEngagementIn,
    provenance: Provenance,
    on: date,
) -> list[PersonFact]:
    """Record ``said`` about ``who``: each month for itself, exclusions from ``on``. Said again,
    the fact on record is corrected, so there is only ever one of each: a month as a whole,
    exclusions answer by answer laid over those before."""
    rows = []
    for month in said.months:
        attributes = month.model_dump(mode="json", exclude={"month"}, exclude_none=True)
        before = latest(facts, who, MONTH, month.month)
        if before is not None:  # said again: the month as now said, in place of the old
            rows.append(facts.correct(before.fact_id, attributes, provenance))
            continue
        next_month = add_months(month.month, 1)
        rows.append(facts.record(who, MONTH, attributes, provenance, month.month, next_month))
    answered = said.exclusions.model_dump(exclude_none=True)
    if answered:
        before = latest(facts, who, EXCLUSION, on)
        if before is None:
            rows.append(facts.record(who, EXCLUSION, answered, provenance, on))
        else:  # laid over what was answered before
            merged = current_attributes(before) | answered
            rows.append(facts.correct(before.fact_id, merged, provenance))
    return rows


def latest(
    facts: PersonFactService, who: uuid.UUID, code: str, on: date, known_at: datetime | None = None
) -> PersonFact | None:
    """The most recently recorded fact of ``code`` about ``who`` true on ``on``."""
    rows = facts.facts.as_of(on, known_at, person_id=who, fact_type_code=code)
    ordered = sorted(rows, key=lambda r: cast(datetime, r.recorded_period.lower))
    return ordered[-1] if ordered else None


def month_said(row: PersonFact) -> dict[str, Any]:
    """A recorded month as the rule takes it, with where it came from."""
    return current_attributes(row) | {"source": row.source, "fact_id": row.fact_id}


class CommunityEngagementService:
    def __init__(self, session: Session, applications: ApplicationService[Any, Any]) -> None:
        self.session = session
        self.applications = applications
        self.facts = PersonFactService(session)

    def record(self, application_id: uuid.UUID, body: CommunityEngagementAnswerIn) -> list[Base]:
        """Record community engagement of someone on the application after it was filed (42 CFR
        435.557(b)(4)). Raises ``ApplicationNotFoundError``, or ``NotOnApplicationError``."""
        application, listed = self.applications.get(application_id)
        if body.person_id not in {p.person_id for p in listed}:
            raise NotOnApplicationError("The person isn't on this application")
        today = datetime.now(RHODE_ISLAND).date()
        provenance = Provenance(source=EvidenceSource(body.source), reported_on=today)
        rows = record_engagement(
            self.facts, body.person_id, body, provenance, application.application_date
        )
        log.info("magi_community_engagement_recorded", application_id=str(application.id))
        return [application, *rows]


# How many months before the month of application the regulation lets a State look at (42 CFR
# 435.556(a)(1)): the rule takes as many of them as the State chose.
MOST_BEFORE = 3
# Facilities a stay in which is a hardship (435.555(d)(1)), an exclusion (435.554(c)(8), (9)).
INPATIENT = {
    FacilityType.HOSPITAL,
    FacilityType.PSYCHIATRIC_HOSPITAL,
    FacilityType.NURSING_FACILITY,
    FacilityType.REHABILITATION,
    FacilityType.ICF_IID,
}
STAY_EXCLUSIONS = {
    FacilityType.CORRECTIONAL: Exclusion.INMATE,
    FacilityType.SUBSTANCE_USE_TREATMENT: Exclusion.TREATMENT_PROGRAM,
}
# Findings made by the definitions of Social Security Act 1614 (435.554(c)(5)(i)).
SECTION_1614 = {
    DisabilitySource.SSA,
    DisabilitySource.STATE_REVIEW_TEAM,
    DisabilitySource.RAILROAD_RETIREMENT_BOARD,
}
FRAIL_BENEFITS = {"ssi", "social_security_disability", "state_supplement", "railroad_disability"}


class EngagementReader:
    """What is on record about community engagement for someone on a MAGI application (42 CFR
    435.557(a), (c)): every record the system holds is checked before anyone is asked."""

    def __init__(self, applications: "MagiApplicationService") -> None:
        self.applications = applications
        self.session = applications.session

    def read(
        self,
        application: Application,
        who: uuid.UUID,
        known_at: datetime,
        month: date,
        household: HouseholdFacts,
    ) -> EngagementFacts:
        on = max(application.application_date, month)
        enrollment = self._enrollment(who, month, known_at)
        kind, assessed = assessment(enrollment, month, application.application_date, MOST_BEFORE)
        now = self._reader(who, on, known_at)
        said = latest_of(now, self.applications, EXCLUSION)
        exclusions = self._exclusions(who, now, said, month)
        seasonal = None
        if said is not None and current_attributes(said).get("seasonal_worker") is not None:
            seasonal = Said(
                value=current_attributes(said)["seasonal_worker"],
                source=said.source,
                fact_id=said.fact_id,
            )
        # The months assessed, and the three before them in which an inmate is deemed (435.553(b)).
        months: list[EngagementMonth] = []
        if kind != "none":
            first = assessed[0] if assessed else month
            span = [add_months(first, -n) for n in range(MOST_BEFORE, 0, -1)] + assessed
            averaged = seasonal is not None and seasonal.value
            months = [self._month(who, m, known_at, averaged and m in assessed) for m in span]
        born = now.by_person(self.applications.people.demographics).get(who)
        return EngagementFacts(
            person=str(who),
            enrollment=enrollment,
            exclusions=exclusions,
            children_ages=self._children(str(who), household),
            nineteen_on=_birthday(born.date_of_birth, 19) if born is not None else None,
            seasonal_worker=seasonal,
            months=months,
            notices=self._notices(application, who, known_at),
        )

    def _reader(self, who: uuid.UUID, on: date, known_at: datetime) -> EvidenceReader:
        return EvidenceReader(on, known_at, {who: str(who)})

    def _enrollment(self, who: uuid.UUID, month: date, known_at: datetime) -> Enrollment | None:
        """The MAGI period that stood for ``month``: one under way, or one ending with it."""
        segments = self.applications.determinations.segments(
            who, Program.MAGI_MEDICAID, as_of=known_at
        )
        standing = [
            s
            for s in segments
            if s.period.lower is not None
            and s.period.upper is not None
            and s.period.lower < month <= s.period.upper
        ]
        if not standing:
            return None
        found = max(standing, key=lambda s: cast(date, s.period.lower))
        return Enrollment(
            start=cast(date, found.period.lower),
            end=cast(date, found.period.upper),
            group=found.eligibility_group or "",
        )

    def _exclusions(
        self, who: uuid.UUID, now: EvidenceReader, said: PersonFact | None, month: date
    ) -> dict[Exclusion, Said]:
        """What excludes them on the day the decision looks at: the answers, then other records,
        which only ever add an exclusion."""
        found: dict[Exclusion, Said] = {}
        if said is not None:
            answers = current_attributes(said)
            for kind in Exclusion:
                if answers.get(kind.value) is not None:
                    found[kind] = Said(
                        value=answers[kind.value], source=said.source, fact_id=said.fact_id
                    )

        def add(kind: Exclusion, source: EvidenceSource, fact_id: uuid.UUID | None) -> None:
            if not (kind in found and found[kind].value):
                found[kind] = Said(value=True, source=source, fact_id=fact_id)

        facts = self.applications
        answers_row = latest_of(now, facts, facts.ANSWERS)
        if answers_row is not None and current_attributes(answers_row).get(
            "indian_health_eligible"
        ):
            add(Exclusion.INDIAN, answers_row.source, answers_row.fact_id)
        benefit = latest_of(now, facts, "disability_benefit")
        if benefit is not None:
            kind_of = current_attributes(benefit)["benefit"]
            if kind_of == "va_total_disability":
                add(Exclusion.DISABLED_VETERAN, benefit.source, benefit.fact_id)
            if kind_of in FRAIL_BENEFITS:
                add(Exclusion.MEDICALLY_FRAIL, benefit.source, benefit.fact_id)
        for finding in now.of_people(facts.status.disability, DisabilityFact.person_id):
            if finding.determined_by in SECTION_1614:
                add(Exclusion.MEDICALLY_FRAIL, finding.source, finding.fact_id)
            if (
                finding.determined_by is DisabilitySource.VETERANS_AFFAIRS
                and finding.va_rating_percent == 100
            ):
                add(Exclusion.DISABLED_VETERAN, finding.source, finding.fact_id)
        work = latest_of(now, facts, "snap_work_status")
        if work is not None and current_attributes(work).get("complying_with_ri_works"):
            add(Exclusion.TANF_COMPLIANT, work.source, work.fact_id)
        for stay in now.of_people(facts.status.stays, InstitutionalStay.person_id):
            if (by_stay := STAY_EXCLUSIONS.get(stay.facility_type)) is not None:
                add(by_stay, stay.source, stay.fact_id)
        if self._snap_work_registrant(who, month):
            add(Exclusion.SNAP_WORK_REGISTRANT, EvidenceSource.CASEWORKER, None)
        return found

    def _month(
        self, who: uuid.UUID, month: date, known_at: datetime, averaged: bool
    ) -> EngagementMonth:
        """What is on record for one month: what they said or showed, their income, Medicare,
        stays, and SNAP's work rules."""
        first = self._reader(who, month, known_at)
        facts = self.applications
        row = latest_of(first, facts, MONTH)
        said = current_attributes(row) if row is not None else {}
        income = facts._income(first)
        hourly = [i.hours_per_week for i in income if i.hours_per_week is not None]
        excluded: set[Exclusion] = set()
        hardship = {Hardship(h) for h in said.get("hardship", [])}
        next_month = add_months(month, 1)
        stays = facts.status.stays.during(month, next_month, known_at, person_id=who)
        for stay in stays:
            if stay.facility_type in INPATIENT:
                hardship.add(Hardship.INPATIENT)
            if (kind := STAY_EXCLUSIONS.get(stay.facility_type)) is not None:
                excluded.add(kind)
        if self._snap_work_registrant(who, month):
            excluded.add(Exclusion.SNAP_WORK_REGISTRANT)
        medicare = any(
            m.part in (MedicarePart.A, MedicarePart.B)
            for m in facts.status.medicare.during(month, next_month, known_at, person_id=who)
        )
        preceding = []
        if averaged:
            preceding = [
                facts._income(self._reader(who, add_months(month, -n), known_at))
                for n in range(1, 7)
            ]
        return EngagementMonth(
            month=month,
            work_hours=said.get("work_hours"),
            weekly_work_hours=sum(hourly, Decimal(0))
            if hourly and "work_hours" not in said
            else None,
            community_service_hours=said.get("community_service_hours"),
            work_program_hours=said.get("work_program_hours"),
            education=said.get("education"),
            credit_hours=said.get("credit_hours"),
            class_hours=said.get("class_hours"),
            income=income,
            preceding_income=preceding,
            hardship=sorted(hardship),
            excluded=sorted(excluded),
            medicare=medicare,
            source=row.source if row is not None else EvidenceSource.SELF_ATTESTED,
            fact_id=row.fact_id if row is not None else None,
        )

    def _snap_work_registrant(self, who: uuid.UUID, month: date) -> bool:
        """Whether an approved SNAP decision covering ``month`` found them a work registrant: in
        a SNAP household and not exempt from its work requirements (435.554(c)(7))."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.rule_id == snap_eligibility.id,
                Determination.outcome == Outcome.PASS,
                or_(Determination.person_id == who, Determination.other_person_ids.contains([who])),
            )
            .order_by(Determination.created_at)
        ).all()
        covering = [
            r
            for r in rows
            if date.fromisoformat(r.dates["benefit_month"]) <= month
            and (end := _traced(r.trace, "certification_end")) is not None
            and month <= date.fromisoformat(end)
        ]
        if not covering:
            return False
        return _registrant(covering[-1].trace, str(who)) is True

    def _children(self, who: str, household: HouseholdFacts) -> list[int]:
        """The ages of their children who live with them (435.554(c)(3))."""
        together = {p for group in household.living_together if who in group for p in group}
        ages = {p.id: p.age for p in household.people}
        return sorted(
            age
            for r in household.relationships
            if r.kind == "parent"
            and r.a == who
            and r.b in together
            and (age := ages.get(r.b)) is not None
        )

    def _notices(
        self, application: Application, who: uuid.UUID, known_at: datetime
    ) -> list[NoticeGiven]:
        """Notices of noncompliance given them on this application, by the decisions that asked."""
        rows = self.session.execute(
            select(NoticeDelivery.given_on, Determination)
            .join(Determination, NoticeDelivery.determination_id == Determination.id)
            .where(
                Determination.person_id == who,
                Determination.application_id == application.id,
                Determination.rule_id == magi_application.id,
                NoticeDelivery.created_at <= known_at,
            )
        ).all()
        given = []
        for given_on, row in rows:
            found = conclusions(row)
            if found.get(ASKED):
                months = [date.fromisoformat(m) for m in found.get(MONTHS, [])]
                given.append(NoticeGiven(months=months, given_on=given_on))
        return given


def latest_of(
    reader: EvidenceReader, applications: "MagiApplicationService", code: str
) -> PersonFact | None:
    """The most recently recorded fact of ``code`` the reader finds."""
    rows = reader.of_people(
        applications.answers.facts, PersonFact.person_id, PersonFact.fact_type_code == code
    )
    ordered = sorted(rows, key=lambda r: cast(datetime, r.recorded_period.lower))
    return ordered[-1] if ordered else None


def _registrant(node: dict[str, Any], who: str) -> bool | None:
    """Whether a stored SNAP trace found ``who`` a work registrant."""
    rule_of = node.get("rule") or {}
    if rule_of.get("id") == "snap.work_registration":
        inputs = {i["name"]: i["value"] for i in _all_inputs(node)}
        if inputs.get("person") == who:
            return cast(bool | None, inputs.get("work_registrant"))
        return None
    for child in node["children"]:
        if (found := _registrant(child, who)) is not None:
            return found
    return None


def _traced(trace: dict[str, Any], name: str) -> Any:
    """The first value called ``name`` in a stored trace, or None."""
    return next((i["value"] for i in _all_inputs(trace) if i["name"] == name), None)


def _all_inputs(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [*node["inputs"], *(i for c in node["children"] for i in _all_inputs(c))]


def _birthday(born: date, years: int) -> date:
    """The day someone born on ``born`` turns ``years`` old; on February 28 for a leap day."""
    try:
        return born.replace(year=born.year + years)
    except ValueError:
        return born.replace(year=born.year + years, day=28)
