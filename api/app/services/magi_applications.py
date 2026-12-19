"""Record a MAGI Medicaid application as self-attested evidence, and decide it from the evidence
on record (#42): docs/architecture/magi-application.md. What every application shares is in
``ApplicationService``; each person applying gets a determination of ``magi.application``, on the
household as recorded.

Callers own the transaction. What is read for a decision is what was true on the application date,
or on the first day of a later month decided, as known now. People are called by their person id,
never by a name or a ``ref``.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import and_

from app.core.logging import get_logger
from app.db.temporal import EvidenceSource
from app.models.application import Application, ApplicationPerson
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import Frequency, Income, IncomeType
from app.models.household import (
    FilingStatus,
    Relationship,
    RelationshipType,
    TaxDependentClaim,
    TaxFilingIntent,
)
from app.models.person import SexAtBirth
from app.models.status import DisabilitySource, DisabilityType, MedicareEntitlement, MedicarePart
from app.notices.snap import RHODE_ISLAND
from app.rules import EvaluationDates, Program
from app.rules.programs.magi.application import MagiApplicationFacts, magi_application
from app.rules.programs.magi.community_engagement import magi_community_engagement
from app.rules.programs.magi.household import HouseholdFacts, Person
from app.rules.programs.magi.household import Relationship as Related
from app.rules.programs.magi.immigration import StatusFacts
from app.rules.programs.magi.income import (
    HouseholdIncomeFacts,
    IncomeItem,
    IncomeKind,
    PayFrequency,
    TaxYear,
)
from app.rules.programs.magi.verification import Explanation
from app.schemas.magi_application import MagiApplicationIn, MagiPersonIn
from app.services.community_engagement import EngagementReader, record_engagement
from app.services.determinations import conclusions
from app.services.evidence import Provenance
from app.services.facts import current_attributes
from app.services.filing import file_application
from app.services.person import DemographicsIn, NameIn
from app.services.snap_applications import LANGUAGE_NOT_ASKED, EvidenceReader
from app.services.snap_determinations import CannotDecideError
from app.services.ssi_applications import ApplicationService, age_on

log = get_logger(__name__)

# How often income can be paid for the rules to make it monthly (#94).
PAID = {f.value for f in PayFrequency}
# What each kind of income the form takes is for the MAGI rules (the others are refused).
KINDS: dict[IncomeType, IncomeKind] = {
    IncomeType.WAGES: IncomeKind.WAGES,
    IncomeType.TIPS: IncomeKind.TIPS,
    IncomeType.SELF_EMPLOYMENT: IncomeKind.SELF_EMPLOYMENT_NET,
    IncomeType.SOCIAL_SECURITY: IncomeKind.SOCIAL_SECURITY,
    IncomeType.SSI: IncomeKind.SSI,
    IncomeType.UNEMPLOYMENT: IncomeKind.UNEMPLOYMENT,
    IncomeType.WORKERS_COMPENSATION: IncomeKind.WORKERS_COMPENSATION,
    IncomeType.VETERANS_BENEFITS: IncomeKind.VETERANS_BENEFITS,
    IncomeType.CHILD_SUPPORT_RECEIVED: IncomeKind.CHILD_SUPPORT_RECEIVED,
    IncomeType.INTEREST: IncomeKind.INTEREST,
    IncomeType.DIVIDENDS: IncomeKind.DIVIDENDS,
    IncomeType.CAPITAL_GAINS: IncomeKind.CAPITAL_GAINS,
    IncomeType.TANF: IncomeKind.TANF,
    IncomeType.IN_KIND: IncomeKind.IN_KIND,
    IncomeType.LUMP_SUM: IncomeKind.LUMP_SUM,
}
RELATED = {
    "spouse": RelationshipType.SPOUSE,
    "parent": RelationshipType.PARENT,
    "sibling": RelationshipType.SIBLING,
}
PARENTS = {RelationshipType.PARENT, RelationshipType.STEP_PARENT, RelationshipType.ADOPTIVE_PARENT}
CHILDREN = {RelationshipType.CHILD, RelationshipType.STEP_CHILD, RelationshipType.ADOPTED_CHILD}
SIBLINGS = {RelationshipType.SIBLING, RelationshipType.HALF_SIBLING, RelationshipType.STEP_SIBLING}


class MagiApplicationService(ApplicationService[MagiApplicationIn, MagiApplicationFacts]):
    PROGRAM = Program.MAGI_MEDICAID
    ANSWERS = "magi_answers"
    RULE = magi_application
    TITLE = "MAGI Medicaid"

    def group(self, row: Determination) -> str | None:
        """The coverage group the person was placed in."""
        found = conclusions(row).get("coverage_group")
        return str(found) if found is not None else None

    def dates(self, applied: date, month: date, known_at: datetime) -> EvaluationDates:
        """With the day of the decision, in Rhode Island: it sets how long a period lasts."""
        decided = known_at.astimezone(RHODE_ISLAND).date()
        return EvaluationDates(application_date=applied, benefit_month=month, decision_date=decided)

    def logged_recorded(self, application_id: uuid.UUID) -> None:
        log.info("magi_application_recorded", application_id=str(application_id))

    def logged_determined(self, application_id: uuid.UUID, determination_id: uuid.UUID) -> None:
        log.info(
            "magi_determined",
            application_id=str(application_id),
            determination_id=str(determination_id),
        )

    # -- writing ------------------------------------------------------------------------

    def _record(
        self, body: MagiApplicationIn, key: uuid.UUID | None, digest: str
    ) -> tuple[Application, list[ApplicationPerson], bool]:
        on = body.application_date
        said = Provenance(source=EvidenceSource.SELF_ATTESTED, reported_on=on)
        ids: dict[str, uuid.UUID] = {}
        for person in body.people:
            row = self.people.create_person(
                said,
                on,
                NameIn(person.given_name, person.family_name),
                DemographicsIn(
                    person.birth_date, SexAtBirth.UNKNOWN, preferred_language=LANGUAGE_NOT_ASKED
                ),
            )
            ids[person.ref] = row.id
            self.record_ssn(row.id, person.ssn, said, on)
        for person in body.people:
            who = ids[person.ref]
            self.status.record_immigration_status(
                who,
                person.citizenship_status,
                said,
                on,
                status_granted_on=person.status_since,
                prior_status=person.prior_status,
                military_connection=person.military_connection,
            )
            if person.disabled:
                self.status.record_disability(
                    who, DisabilityType.DISABLED, DisabilitySource.SELF_REPORTED, said, on
                )
            if person.pregnancy is not None:
                expecting = {
                    "expected_due_date": person.pregnancy.due_date.isoformat(),
                    "number_expected": person.pregnancy.expected,
                }
                self.answers.record(who, "pregnancy", expecting, said, on)
            if person.school is not None:
                school = person.school.model_dump(exclude_none=True)
                self.answers.record(who, "student_status", school, said, on)
            medicare = person.medicare
            if medicare.part_a in ("premium_free", "bought"):
                free = medicare.part_a == "premium_free"
                self.status.record_medicare(who, MedicarePart.A, said, on, premium_free=free)
            if medicare.part_b:
                self.status.record_medicare(who, MedicarePart.B, said, on)
            self.record_answers(person, who, said, on)
        self.record_taxes(body, ids, said)
        for rel in body.relationships:
            self.graph.relate(ids[rel.a], ids[rel.b], RELATED[rel.kind], said, on)
        for group in body.living_together:
            self.graph.form_living_group([ids[r] for r in group], said, on)
        for item in body.income:
            self.finances.record_income(
                ids[item.person],
                item.type,
                Decimal(item.amount),
                Frequency(item.frequency.value),
                said,
                on,
                hours_per_week=item.hours_per_week,
                business_expenses=None
                if item.business_expenses is None
                else Decimal(item.business_expenses),
            )
        application, listed = file_application(
            self.session,
            self.PROGRAM,
            on,
            body.applicant,
            [p.ref for p in body.people],
            ids,
            submission_key=key,
            digest=digest,
        )
        self.logged_recorded(application.id)
        return application, listed, False

    def record_answers(
        self, person: MagiPersonIn, who: uuid.UUID, said: Provenance, on: date
    ) -> None:
        """The answers only this application asks (``magi_answers``)."""
        medicare = person.medicare
        without = medicare.part_a == "none" and medicare.part_b is False
        answers = {
            "applying": person.applying,
            "caretaker_relative": person.caretaker_relative,
            "without_medicare": True if without else None,
            "required_to_file": person.required_to_file,
            "indian_health_eligible": person.indian_health_eligible,
        }
        self.answers.record(
            who, self.ANSWERS, {k: v for k, v in answers.items() if v is not None}, said, on
        )
        if person.community_engagement is not None:
            record_engagement(self.answers, who, person.community_engagement, said, on)

    def record_taxes(
        self, body: MagiApplicationIn, ids: dict[str, uuid.UUID], said: Provenance
    ) -> None:
        """How each person expects to file for the year of the application, and who claims them."""
        on, year = body.application_date, body.application_date.year
        joint: set[frozenset[str]] = set()
        for person in body.people:
            who = ids[person.ref]
            if person.taxes == "not_filing":
                self.graph.record_filing_intent(who, year, None, said, on)
            elif person.taxes is FilingStatus.MARRIED_FILING_JOINTLY:
                assert person.files_jointly_with is not None  # noqa: S101 (the schema checks)
                pair = frozenset((person.ref, person.files_jointly_with))
                if pair not in joint:
                    joint.add(pair)
                    spouse = ids[person.files_jointly_with]
                    self.graph.file_jointly(who, spouse, year, said, on)
            elif person.taxes is not None:
                self.graph.record_filing_intent(who, year, person.taxes, said, on)
            if person.claimed_by is not None:
                self.graph.claim_dependent(ids[person.claimed_by], who, year, said, on)

    # -- reading ------------------------------------------------------------------------

    def decision_input(
        self, application: Application, people: list[uuid.UUID], known_at: datetime, month: date
    ) -> tuple[list[uuid.UUID], MagiApplicationFacts]:
        on = max(application.application_date, month)
        facts = EvidenceReader(on, known_at, {p: str(p) for p in people})
        ids = list(facts.refs)

        def of(code: str) -> dict[uuid.UUID, dict[str, Any]]:
            rows = facts.of_people(
                self.answers.facts, PersonFact.person_id, PersonFact.fact_type_code == code
            )
            return {row.person_id: current_attributes(row) for row in rows}

        def latest(code: str) -> dict[uuid.UUID, PersonFact]:
            """Each person's most recently recorded fact of ``code``: asked again, the newer
            answer counts."""
            rows = facts.of_people(
                self.answers.facts, PersonFact.person_id, PersonFact.fact_type_code == code
            )
            ordered = sorted(rows, key=lambda r: cast(datetime, r.recorded_period.lower))
            return {r.person_id: r for r in ordered}

        answers, pregnant, studying = of(self.ANSWERS), of("pregnancy"), of("student_status")
        applicant = application.applicant_person_id
        applying = [p for p in people if answers.get(p, {}).get("applying")]
        applying.sort(key=lambda p: p != applicant)  # the applicant first
        born = facts.by_person(self.people.demographics)
        with_medicare = {
            row.person_id
            for row in facts.of_people(self.status.medicare, MedicareEntitlement.person_id)
            if row.part in (MedicarePart.A, MedicarePart.B)
        }
        year = month.year
        intents = {
            row.person_id: row
            for row in facts.read(
                self.graph.filing_intents, TaxFilingIntent.person_id.in_(ids), tax_year=year
            )
        }
        claimed = {
            row.dependent_person_id: row.claimant_person_id
            for row in facts.read(
                self.graph.dependent_claims,
                TaxDependentClaim.dependent_person_id.in_(ids),
                TaxDependentClaim.claimant_person_id.in_(ids),
                tax_year=year,
                expected=True,
            )
        }

        def person(p: uuid.UUID) -> Person:
            intent = intents.get(p)
            joint = intent.joint_filer_person_id if intent is not None else None
            expecting = pregnant.get(p, {}).get("number_expected", 0)
            enrolled = studying.get(p, {}).get("enrollment")
            return Person(
                id=str(p),
                age=age_on(born[p].date_of_birth, on) if p in born else None,
                full_time_student=enrolled == "full_time",
                expected_children=int(expecting),
                expects_to_file=intent.expects_to_file if intent is not None else None,
                files_jointly_with=str(joint) if joint is not None else None,
                expects_to_be_claimed_by=str(claimed[p]) if p in claimed else None,
            )

        def medicare(p: uuid.UUID) -> bool | None:
            if p in with_medicare:
                return True
            return False if answers.get(p, {}).get("without_medicare") else None

        household = HouseholdFacts(
            applicant=str(applicant),
            people=[person(p) for p in people],
            relationships=self._relationships(facts, ids),
            living_together=facts.groups(self.graph.living_members, "living_group_id"),
        )
        income = HouseholdIncomeFacts(
            household=household,
            income=self._income(facts),
            tax_year=[
                TaxYear(person=str(p), required_to_file=bool(said["required_to_file"]))
                for p, said in answers.items()
                if said.get("required_to_file") is not None
            ],
        )
        said = {str(p): answers.get(p, {}) for p in people}
        engagement = None
        if magi_community_engagement.applies_on(month):
            reader = EngagementReader(self)
            engagement = {
                str(p): reader.read(application, p, known_at, month, household) for p in applying
            }
        statuses = facts.by_person(self.status.immigration)
        checks = {p: current_attributes(row) for p, row in latest("status_check").items()}
        data, explained = latest("income_data"), latest("income_explanation")
        sources = {row.source for row in data.values()}
        return applying, MagiApplicationFacts(
            applicant=str(applicant),
            income=income,
            medicare={str(p): medicare(p) for p in people},
            caretaker_relative={r: bool(a.get("caretaker_relative")) for r, a in said.items()},
            renewal_exempt={r: a.get("indian_health_eligible") for r, a in said.items()},
            income_data={
                str(p): Decimal(str(current_attributes(row)["monthly_amount"]))
                for p, row in data.items()
            },
            # One source names them all; with several, the State's own wage records.
            income_data_source=sources.pop() if len(sources) == 1 else EvidenceSource.SWICA,
            # The latest asking restarts the days to prove income: what was found is new.
            income_data_asked_on=max(
                (date.fromisoformat(current_attributes(r)["asked_on"]) for r in data.values()),
                default=None,
            ),
            explanation={
                str(p): Explanation(current_attributes(row)["explanation"])
                for p, row in explained.items()
            },
            engagement=engagement,
            immigration={
                str(p): StatusFacts(
                    status=row.status,
                    verification=row.verification_status,
                    fact_id=row.fact_id,
                    status_granted_on=row.status_granted_on,
                    prior_status=row.prior_status,
                    military_connection=row.military_connection,
                    # The period to prove it runs from the last check; one that confirmed it
                    # left it verified, so no period applies.
                    checked_on=date.fromisoformat(checks[p]["asked_on"]) if p in checks else None,
                    source=row.source,
                )
                for p, row in statuses.items()
            },
        )

    def _relationships(self, facts: EvidenceReader, ids: list[uuid.UUID]) -> list[Related]:
        """Spouses, parents and siblings among the people on it, in the rules' terms."""
        found = []
        for row in facts.read(
            self.graph.relationships,
            and_(Relationship.from_person_id.in_(ids), Relationship.to_person_id.in_(ids)),
        ):
            a, b, kind = str(row.from_person_id), str(row.to_person_id), row.rel_type
            if kind is RelationshipType.SPOUSE:
                found.append(Related(kind="spouse", a=a, b=b))
            elif kind in PARENTS:
                found.append(Related(kind="parent", a=a, b=b))
            elif kind in CHILDREN:
                found.append(Related(kind="parent", a=b, b=a))
            elif kind in SIBLINGS:
                found.append(Related(kind="sibling", a=a, b=b))
        return found

    def _income(self, facts: EvidenceReader) -> list[IncomeItem]:
        """Each income as paid, net of a business's expenses; the rules make it monthly (#94).
        Raises ``CannotDecideError`` for income paid less often than monthly, or of a kind the
        rules here can't treat."""
        items = []
        for row in facts.of_people(self.finances.income, Income.person_id):
            kind = KINDS.get(row.income_type)
            if row.frequency.value not in PAID or kind is None:
                raise CannotDecideError(
                    "income_not_taken",
                    "Income on record isn't paid at a frequency, or of a kind, decided here",
                )
            amount = row.amount - (row.business_expenses or Decimal(0))
            if amount < 0:
                raise CannotDecideError(
                    "income_not_taken", "A self-employment loss isn't decided here yet"
                )
            items.append(
                IncomeItem(
                    person=str(row.person_id),
                    kind=kind,
                    amount=amount,
                    frequency=PayFrequency(row.frequency.value),
                    hours_per_week=row.hours_per_week,
                    source=row.source,
                    verification=row.verification_status,
                )
            )
        return items
