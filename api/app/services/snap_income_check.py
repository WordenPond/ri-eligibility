"""Asking electronic sources about the income of the people on a SNAP application (#43):
7 CFR 272.8, 273.2(f)(9); docs/architecture/snap-answers.md#electronic-income-checks.

SNAP has no reasonable compatibility test. What matters is who says it:

- **What SSA and the agencies for unemployment insurance and TANF pay is verified upon receipt**
  (273.2(f)(9)(iii)). It proves the benefit reported, corrects it, or adds what was left off. Where
  that is in question, because documents show something else or nothing is paid, the record is
  contradicted instead and the household settles it.
- **Wage data is not** (273.2(f)(9)(iv)). It proves nothing and changes no amount. Wages nobody
  reported are put on record as a lead, unverified, so the decision waits until they are
  verified independently. Wages reported that are less than what was found are contradicted,
  unless documents prove them already.

Everything is recorded as a worker would, through ``SnapAnswerService``, and what each source
said is kept as the registered facts ``income_data``, ``benefit_data`` and ``state_benefit_data``
(272.8(e)). Recording
decides nothing; the worker decides again. Never the IRS: what it says is federal tax
information. Callers own the transaction and hold the application's lock (``alone``).
"""

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select

from app.core.logging import get_logger
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.financial import Frequency, Income, IncomeType
from app.models.person import IdentifierType, PersonIdentifier
from app.notices.snap import RHODE_ISLAND
from app.rules.programs.snap.financial import dollars
from app.rules.programs.snap.reported import LEADS
from app.schemas.snap_answers import (
    ChangeIn,
    ContradictIn,
    IncomeAnswer,
    NewIncome,
    Proof,
    VerifyIn,
)
from app.services.benefit_data import BenefitDataClient, BenefitsFound
from app.services.evidence import Provenance
from app.services.facts import PersonFactService
from app.services.income_data import DataSource, IncomeDataClient
from app.services.parameters import parameter_set
from app.services.snap_answers import SnapAnswerService
from app.services.snap_records import Record, contradicted_by
from app.services.state_benefit_data import StateBenefitDataClient, StateBenefitsFound

log = get_logger(__name__)

SSA: Proof = "ssa_sves"
UNEMPLOYMENT: Proof = "ui_agency"
TANF: Proof = "tanf_agency"
NONE_FOUND: DataSource = "swica"  # the State's own wage records, which found nothing
# What an employer reports as wages to the State has the tips in it.
EARNED = frozenset({IncomeType.WAGES, IncomeType.TIPS})


@dataclass(frozen=True)
class IncomeChecked:
    """How many people were asked about, and how many couldn't be for want of a Social Security
    number."""

    asked: int
    without_ssn: int


class SnapIncomeCheck:
    def __init__(
        self,
        answers: SnapAnswerService,
        wages: IncomeDataClient,
        benefits: BenefitDataClient,
        state_benefits: StateBenefitDataClient,
    ) -> None:
        self.answers = answers
        self.wages = wages
        self.benefits = benefits
        self.state_benefits = state_benefits
        self.facts = PersonFactService(answers.session)
        self.today = datetime.now(RHODE_ISLAND).date()

    def check(self) -> IncomeChecked:
        """Ask about everyone on the application with a Social Security number, members or not
        (272.8(a)(1)), from the day the application is about them. Raises a client's refusal; the
        caller must then roll back."""
        people = self.answers.evidence.people
        asked = without = 0
        for person in self.answers.people:
            on = self.answers.joined.get(person, self.answers.applied)
            numbers = people.identifiers.as_of(
                on, where=(PersonIdentifier.person_id == person,), id_type=IdentifierType.SSN
            )
            if not numbers:
                without += 1
                continue
            ssn = people.reveal_identifier(numbers[0])
            earned, paid = self.wages.income(ssn), self.benefits.benefits(ssn)
            by_state = self.state_benefits.benefits(ssn) or StateBenefitsFound()
            asked += 1
            source = earned.source if earned else NONE_FOUND
            wages = earned.monthly_amount if earned else Decimal(0)
            benefits = paid or BenefitsFound()
            self._keep(person, "income_data", {"monthly_amount": wages}, source, on)
            self._keep(
                person,
                "benefit_data",
                {"social_security": benefits.social_security, "ssi": benefits.ssi},
                SSA,
                on,
            )
            weekly, monthly = by_state.unemployment_weekly, by_state.tanf_monthly
            self._keep(
                person,
                "state_benefit_data",
                {"amount": weekly},
                UNEMPLOYMENT,
                on,
                benefit="unemployment",
            )
            self._keep(person, "state_benefit_data", {"amount": monthly}, TANF, on, benefit="tanf")
            self._paid(person, IncomeType.SOCIAL_SECURITY, benefits.social_security, SSA, on)
            self._paid(person, IncomeType.SSI, benefits.ssi, SSA, on)
            self._paid(person, IncomeType.UNEMPLOYMENT, weekly, UNEMPLOYMENT, on, Frequency.WEEKLY)
            self._paid(person, IncomeType.TANF, monthly, TANF, on)
            self._earned(person, wages, source, on)
        log.info("snap_income_checked", application_id=str(self.answers.application.id))
        return IncomeChecked(asked, without)

    def _keep(
        self,
        person: uuid.UUID,
        code: str,
        found: Mapping[str, Decimal],
        source: Proof,
        on: date,
        **which: str,
    ) -> None:
        """What the source said, beside the income on record."""
        said = {name: str(amount) for name, amount in found.items()}
        self.facts.record(
            person,
            code,
            said | which | {"asked_on": self.today.isoformat()},
            Provenance(EvidenceSource(source), VerificationStatus.VERIFIED, reported_on=self.today),
            on,
        )

    def _paid(
        self,
        person: uuid.UUID,
        kind: IncomeType,
        found: Decimal,
        source: Proof,
        on: date,
        frequency: Frequency = Frequency.MONTHLY,
    ) -> None:
        """What the agency that pays a benefit says it pays, which is verified upon receipt
        unless it is questionable."""
        held = self._held(person, {kind}, on)
        if not held:
            if found:
                self._add(person, kind, found, source, frequency, verified=True)
            return
        open_still = [r for r, _ in held if not r.accepted and not r.discrepant]
        factor = self._factor(frequency, on)
        if factor is not None and self._monthly(held, on) == dollars(found * factor):
            for record in open_still:
                proof = VerifyIn(version=record.version, source=source, verified_on=self.today)
                self.answers.verify(record.id, proof)
        elif found and len(held) == 1 and open_still:
            said = IncomeAnswer(type=kind, amount=str(found), frequency=frequency)
            (record,) = open_still
            self.answers.income(
                record.id,
                ChangeIn[IncomeAnswer](
                    answers=said,
                    source=source,
                    reported_on=self.today,
                    verified=True,
                    version=record.version,
                ),
            )
        else:
            self._contradict(held, source)

    def _earned(self, person: uuid.UUID, found: Decimal, source: Proof, on: date) -> None:
        """Wages found, which have to be verified independently before they count against
        anyone."""
        held = self._held(person, EARNED, on)
        if not held:
            if found:
                self._add(
                    person, IncomeType.WAGES, found, source, Frequency.MONTHLY, verified=False
                )
            return
        reported = self._monthly(held, on)
        if reported is not None and dollars(found) > reported:
            # What is proved needs no other proof (273.2(f)(9)(iv)), and a lead is no report.
            said = [(r, row) for r, row in held if not r.accepted and row.source not in LEADS]
            self._contradict(said, source)

    # -- what is on record, and writing it ----------------------------------------------

    def _held(
        self, person: uuid.UUID, kinds: Collection[IncomeType], on: date
    ) -> list[tuple[Record, Income]]:
        return [
            (record, record.row)
            for record in self.answers.records.on(on)
            if isinstance(record.row, Income)
            and record.person_id == person
            and record.row.income_type in kinds
        ]

    def _monthly(self, held: list[tuple[Record, Income]], on: date) -> Decimal | None:
        """What is on record a month, in whole dollars, or None if it doesn't say."""
        total = Decimal(0)
        for _, row in held:
            amount = row.amount
            if row.frequency is Frequency.HOURLY:
                if row.hours_per_week is None:
                    return None
                amount *= row.hours_per_week
            factor = self._factor(row.frequency, on)
            if factor is None:
                return None
            total += amount * factor
        return dollars(total)

    def _factor(self, frequency: Frequency, on: date) -> Decimal | None:
        """How many payments make a month (``snap.income_conversion``). It only tells whether
        two sources agree, so a draft figure decides nothing here."""
        if frequency is Frequency.MONTHLY:
            return Decimal(1)
        key = Frequency.WEEKLY if frequency is Frequency.HOURLY else frequency
        parameters = parameter_set(self.answers.session, allow_drafts=True)
        factors = parameters.get("snap.income_conversion", on)
        known = isinstance(factors.value, dict) and key.value in factors.value
        return factors.number(key.value) if known else None

    def _contradict(self, held: list[tuple[Record, Income]], source: Proof) -> None:
        """``source`` says otherwise, so the household settles it (273.2(f)(4)(iv)). Once a
        worker has settled that, asking again doesn't open it again."""
        for record, _ in held:
            if record.discrepant or (record.accepted and self._settled(record, source)):
                continue
            said = ContradictIn(version=record.version, contradicted_by=source, found_on=self.today)
            self.answers.contradict(record.id, said)

    def _settled(self, record: Record, source: Proof) -> bool:
        """Whether an earlier version of the record was contradicted by this source."""
        noted = contradicted_by(EvidenceSource(source))
        earlier = select(Income.id).where(
            Income.fact_id == record.id, Income.change_reason.startswith(noted, autoescape=True)
        )
        return self.answers.session.scalar(earlier.limit(1)) is not None

    def _add(
        self,
        person: uuid.UUID,
        kind: IncomeType,
        amount: Decimal,
        source: Proof,
        frequency: Frequency,
        *,
        verified: bool,
    ) -> None:
        said = NewIncome(person_id=person, type=kind, amount=str(amount), frequency=frequency)
        self.answers.new_income(
            ChangeIn[NewIncome](
                answers=said, source=source, reported_on=self.today, verified=verified
            )
        )
