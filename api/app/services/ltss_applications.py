"""Record an application for Medicaid long-term services and supports as self-attested evidence,
and decide it from the evidence on record (#231): docs/architecture/ltss-application.md. What all
applications decided by the SSI method share is in ``SsiApplicationService``; the applicant gets a
determination of ``ltss.application``.

The spouse on it is the community spouse, wherever they live, so no living group is formed. The
applicant's own income counts; the couple's resources count together. A transfer of assets is a
registered fact of the person who made it, valid from the day of the transfer.

A spouse who seeks long-term care too is no community spouse (210-RICR-50-00-8 section
8.4(A)(13)): each is decided on their own application, on what is theirs.

Filed with other programs' applications (#42, one-application.md), the costs a month are kept with
this one's answers (``own_costs``): the costs on record are then those the other programs asked
for, counted their way. What the person couldn't say yet stays open until someone answers it
(``ltss_answers.py``).

An applicant under 65 without Medicare is considered for the MAGI adult group first: the latest
decision on their MAGI application for each month, made by then, is part of the input.
"""

import uuid
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.temporal import EvidenceBase
from app.models.application import Application
from app.models.determinations import Determination
from app.models.facts import PersonFact
from app.models.financial import SHELTER_EXPENSE_TYPES, Expense, ExpenseType, Frequency
from app.models.status import InstitutionalStay, MedicareEntitlement, MedicarePart
from app.rules import EvaluationDates, Outcome, Program
from app.rules.programs.ltss.eligibility import (
    MAGI_RULE,
    LevelOfCare,
    LtssApplicationFacts,
    MagiDecided,
    ltss_application,
)
from app.rules.programs.ltss.patient_share import HcbsHousehold, SpecialNeeds
from app.rules.programs.ltss.share_facts import HomeKept, ShareFacts
from app.rules.programs.ltss.transfers import CareSetting, Transfer, TransferExemption
from app.rules.programs.magi.application import ADULT
from app.schemas.ltss_application import (
    INSTITUTION_FACILITY,
    SHELTER_ONLY,
    UTILITIES,
    LevelOfCareIn,
    LtssApplicationIn,
    ShareIn,
    TransferIn,
)
from app.schemas.msp_application import ApplyingPersonIn
from app.services.determinations import conclusions
from app.services.evidence import Provenance
from app.services.facts import current_attributes
from app.services.snap_determinations import CannotDecideError
from app.services.ssi_applications import Read, SsiApplicationService

log = get_logger(__name__)

LEVEL = "level_of_care"
HEALTH = frozenset({ExpenseType.HEALTH_INSURANCE_PREMIUM})
# An answer whose name differs from the field of SpecialNeeds it fills.
SPECIAL_ANSWERS = {"ordered": "ordered_payments"}
TRANSFER = "asset_transfer"
# The amounts kept with the answers of an application filed with other programs'.
OWN_COSTS = ("health_coverage_costs", "spouse_shelter_costs", "home_costs")
OTHERWISE_ELIGIBLE = "ltss.otherwise_eligible"
ELIGIBLE = (Outcome.PASS.value, Outcome.PENDING_VERIFICATION.value)
DECIDED = (Outcome.PASS, Outcome.PENDING_VERIFICATION, Outcome.FAIL)


def eligible_months(node: dict[str, Any]) -> set[date]:
    """The months a stored trace found someone eligible in, but for a penalty."""
    found = {m for child in node["children"] for m in eligible_months(child)}
    rule = node.get("rule")
    if rule and rule["id"] == OTHERWISE_ELIGIBLE and node["outcome"] in ELIGIBLE:
        found.add(date.fromisoformat(rule["on"]).replace(day=1))
    return found


def _start(row: EvidenceBase) -> date:
    """The first day a fact holds: every evidence period has one (valid_period_has_start)."""
    start = row.valid_period.lower
    assert start is not None  # noqa: S101 (a database constraint)
    return start


def level_found(level: LevelOfCareIn) -> dict[str, object]:
    """The attributes of the fact ``level_of_care``."""
    found: dict[str, object] = {"level": level.level.value, "assessed_by": level.assessed_by}
    if level.assessed_on is not None:
        found["assessed_on"] = level.assessed_on.isoformat()
    return found


def share_costs(share: ShareIn | None, applicant: str) -> dict[str, object]:
    """The monthly costs the patient share's answers list, added up as the share reads them."""
    if share is None:
        return {}

    def paid(own: bool, kinds: frozenset[ExpenseType]) -> Decimal:
        rows = [e for e in share.expenses if (e.person == applicant) == own and e.type in kinds]
        return sum((Decimal(e.amount) for e in rows), Decimal(0))

    return {
        "health_coverage_costs": paid(True, HEALTH),
        "spouse_shelter_costs": paid(False, SHELTER_ONLY),
        "spouse_pays_utilities": paid(False, UTILITIES) > 0,
        "home_costs": paid(True, SHELTER_EXPENSE_TYPES),
    }


def _monthly_costs(rows: list[Expense]) -> dict[tuple[uuid.UUID, ExpenseType], Decimal]:
    """Each person's costs a month, by type. The application records them monthly; a cost
    recorded otherwise is refused rather than turned into a month by a guess."""
    costs: dict[tuple[uuid.UUID, ExpenseType], Decimal] = {}
    for row in rows:
        if row.frequency is not Frequency.MONTHLY:
            raise CannotDecideError(
                "expense_not_monthly", "A cost on record isn't a monthly amount"
            )
        key = (row.person_id, row.expense_type)
        costs[key] = costs.get(key, Decimal(0)) + row.amount
    return costs


class LtssApplicationService(SsiApplicationService[LtssApplicationIn, LtssApplicationFacts]):
    PROGRAM = Program.NON_MAGI_MEDICAID
    ANSWERS = "ltss_answers"
    KIND = "ltss"
    RULE = ltss_application
    TITLE = "long-term services and supports"
    SPOUSE_LIVES_WITH = False

    def group(self, row: Determination) -> str:
        """Medicaid with long-term services and supports."""
        return "ltss"

    def logged_recorded(self, application_id: uuid.UUID) -> None:
        log.info("ltss_application_recorded", application_id=str(application_id))

    def logged_determined(self, application_id: uuid.UUID, determination_id: uuid.UUID) -> None:
        log.info(
            "ltss_determined",
            application_id=str(application_id),
            determination_id=str(determination_id),
        )

    def dates(self, applied: date, month: date, known_at: datetime) -> EvaluationDates:
        """The month decided is also the month of service of the patient share."""
        return replace(super().dates(applied, month, known_at), service_month=month)

    def record_person(
        self, body: LtssApplicationIn, person: Any, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        assert isinstance(person, ApplyingPersonIn)  # noqa: S101 (typed by the schema)
        on = body.application_date
        for t in body.transfers or []:
            if t.by == person.ref:
                self.record_transfer(who, t, said)
        for e in body.share.expenses if body.share else []:
            if e.person == person.ref:
                self.finances.record_expense(
                    who, e.type, Decimal(e.amount), Frequency.MONTHLY, said, on
                )
        if person.ref != body.applicant:
            return {}
        medicare = body.medicare
        if medicare.part_a in ("premium_free", "bought"):
            free = medicare.part_a == "premium_free"
            self.status.record_medicare(who, MedicarePart.A, said, on, premium_free=free)
        if medicare.part_b:
            self.status.record_medicare(who, MedicarePart.B, said, on)
        if Decimal(body.medical_expenses or 0) > 0:
            self.finances.record_expense(
                who,
                ExpenseType.MEDICAL,
                Decimal(body.medical_expenses or 0),
                Frequency.MONTHLY,
                said,
                on,
            )
        return self._own_answers(body, who, said)

    def record_filed(
        self, body: LtssApplicationIn, ids: dict[str, uuid.UUID], said: Provenance
    ) -> None:
        """Record what only this application says, when it was filed with other programs' for
        people already on record (#42). A spouse who applies too has answers of their own."""
        who = ids[body.applicant]
        for t in body.transfers or []:
            self.record_transfer(ids[t.by], t, said)
        answers = {
            "applying": True,
            **self._own_answers(body, who, said),
            "own_costs": True,
            "medical_expenses": body.medical_expenses,
            **share_costs(body.share, body.applicant),
        }
        on = body.application_date
        clean = {k: v for k, v in answers.items() if v is not None}
        self.answers.record(who, self.ANSWERS, clean, said, on)
        if body.spouse is not None and not body.spouse_applying:
            self.answers.record(ids[body.spouse], self.ANSWERS, {"applying": False}, said, on)

    def record_transfer(self, who: uuid.UUID, t: TransferIn, said: Provenance) -> None:
        transfer = {
            "equity_value": t.equity_value,
            "received": t.received or "0",
            "returned": t.returned or "0",
            "exemption": t.exemption.value if t.exemption else None,
        }
        clean = {k: v for k, v in transfer.items() if v is not None}
        self.answers.record(who, TRANSFER, clean, said, t.transferred_on)

    def _own_answers(
        self, body: LtssApplicationIn, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        """Record the applicant's level of care and stay, and return the rest of the answers."""
        if (level := body.level_of_care) is not None:
            self.answers.record(who, LEVEL, level_found(level), said, body.application_date)
        asked, medicare = body.retroactive_from, body.medicare
        return {
            **self.record_share(body.share, body.setting, who, said),
            "setting": body.setting.value,
            "retroactive_from": asked.isoformat() if asked else None,
            "without_medicare": True
            if medicare.part_a == "none" and medicare.part_b is False
            else None,
            "medical_open": True if body.medical_expenses is None else None,
            "transfers_open": True if body.transfers is None else None,
        }

    def record_share(
        self, share: ShareIn | None, setting: CareSetting, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        """Record what the patient share needs, and return the answers about it."""
        if share is None:
            return {}
        if share.facility is not None:
            self.status.admit(
                who,
                INSTITUTION_FACILITY[setting],
                share.facility.name,
                said,
                share.facility.admitted_on,
                facility_npi=share.facility.npi,
            )
        special = share.special.model_dump() if share.special else {}
        return {
            "share_answered": True if share.complete else None,
            "hcbs_household": share.living,
            "double_room": share.double_room,
            "ssi_1619b": share.ssi_1619b,
            "dependent_family": share.dependent_family,
            "ordered_spousal_allowance": share.spousal_allowance_ordered,
            **{SPECIAL_ANSWERS.get(k, k): v for k, v in special.items()},
            "home_return_certified": share.home.return_certified if share.home else None,
            "someone_at_home": share.home.someone_at_home if share.home else None,
        }

    def read(
        self, application: Application, people: list[uuid.UUID], known_at: datetime, on: date
    ) -> Read:
        """Only the applicant is decided: a spouse who applies too has their own application."""
        read = super().read(application, people, known_at, on)
        spouse = next((p for p in read.applying if p != read.applicant), None)
        if spouse is None:
            return read
        mine = str(read.applicant)
        return replace(
            read,
            applying=[read.applicant],
            also_applying=spouse,
            income=[i for i in read.income if i.person == mine],
        )

    def _spouse_eligible_from(self, spouse: uuid.UUID, known_at: datetime) -> date | None:
        """The first month the latest decisions on the spouse's own application found them
        eligible for long-term care but for a penalty, which they then share."""
        demo = get_settings().demo_mode
        latest: dict[str, Determination] = {}
        for row in self.session.scalars(
            select(Determination)
            .where(
                Determination.person_id.in_(self.people.records_of(spouse)),
                Determination.rule_id == self.RULE.id,
                Determination.fti.is_(False),
                Determination.created_at <= known_at,
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        ):
            if demo or not row.demo:
                latest.setdefault(row.dates["benefit_month"], row)
        return min((m for row in latest.values() for m in eligible_months(row.trace)), default=None)

    def rule_input(self, read: Read, month: date) -> LtssApplicationFacts:
        facts = read.reader
        applicant = read.applicant
        said = read.answers.get(applicant, {})
        rows = facts.of_people(
            self.answers.facts,
            PersonFact.person_id,
            PersonFact.fact_type_code.in_((LEVEL, TRANSFER)),
        )
        levels = [r for r in rows if r.fact_type_code == LEVEL and r.person_id == applicant]
        level = max(levels, key=_start, default=None)
        transfers = [
            Transfer(
                transferred_on=_start(r),
                equity_value=(a := current_attributes(r))["equity_value"],
                received=a.get("received", 0),
                returned=a.get("returned", 0),
                exemption=TransferExemption(a["exemption"]) if a.get("exemption") else None,
                exemption_verification=r.verification_status if a.get("exemption") else None,
                source=r.source,
            )
            for r in rows
            if r.fact_type_code == TRANSFER and r.person_id in read.refs
        ]
        parts = {
            row.part
            for row in facts.of_people(self.status.medicare, MedicareEntitlement.person_id)
            if row.person_id == applicant
        }
        costs: dict[tuple[uuid.UUID, ExpenseType], Decimal] = {}
        medical: Decimal | None
        if said.get("own_costs"):
            amount = said.get("medical_expenses")
            medical = None if amount is None else Decimal(amount)
        else:
            costs = _monthly_costs(facts.of_people(self.finances.expenses, Expense.person_id))
            medical = costs.get((applicant, ExpenseType.MEDICAL), Decimal(0))
        if said.get("medical_open"):
            medical = None
        other = read.also_applying
        # What either gave away counts for both, so what either can't say yet is open for both.
        unsaid = [read.answers.get(p, {}).get("transfers_open") for p in read.refs]
        asked = said.get("retroactive_from")
        born = read.born.get(applicant)
        spouse = read.at_home
        return LtssApplicationFacts(
            applicant=str(applicant),
            community_spouse=str(read.at_home) if read.at_home else None,
            setting=CareSetting(said["setting"]),
            level_of_care=LevelOfCare(current_attributes(level)["level"]) if level else None,
            level_verification=level.verification_status if level else None,
            born=born.date_of_birth if born else None,
            medicare=True if parts else (False if said.get("without_medicare") else None),
            income=[i for i in read.income if i.person == str(applicant)],
            medical_expenses=medical,
            resources=read.resources,
            asset_data=read.assets,
            income_data=read.income_found,
            transfers=None if any(unsaid) else transfers,
            spouse_applying=str(other) if other else None,
            spouse_eligible_from=self._spouse_eligible_from(other, facts.known_at)
            if other and transfers
            else None,
            retroactive_from=date.fromisoformat(asked) if asked else None,
            share=self._share(read, said, costs) if said.get("share_answered") else None,
            spouse_income=[i for i in read.income if spouse and i.person == str(spouse)],
            magi=self._magi(applicant, facts.known_at),
        )

    def _magi(self, applicant: uuid.UUID, known_at: datetime) -> list[MagiDecided]:
        """The latest MAGI decision on the applicant, or a record merged into theirs, for each
        month, made by ``known_at``: whether it placed them in the adult group. One pending
        verification counts only if it placed them there, and then as not proved yet; one still
        unknown decides nothing, so it is left out. So is a demo one outside DEMO MODE, and one
        that used federal tax information, which a decision on long-term care may not carry."""
        rows = self.session.scalars(
            select(Determination)
            .where(
                Determination.person_id.in_(self.people.records_of(applicant)),
                Determination.rule_id == MAGI_RULE,
                Determination.fti.is_(False),
                Determination.created_at <= known_at,
                Determination.outcome.in_(DECIDED),
            )
            .order_by(Determination.created_at.desc(), Determination.id)
        )
        demo = get_settings().demo_mode
        found: dict[date, MagiDecided] = {}
        for row in rows:
            month = date.fromisoformat(row.dates["benefit_month"])
            if month in found or (row.demo and not demo):
                continue
            adult = row.outcome is not Outcome.FAIL and ADULT in conclusions(row)["eligible_groups"]
            pending = row.outcome is Outcome.PENDING_VERIFICATION
            if pending and not adult:
                continue
            found[month] = MagiDecided(
                month=month, adult_group=adult, proved=not pending, determination_id=row.id
            )
        return sorted(found.values(), key=lambda m: m.month)

    def _share(
        self, read: Read, said: dict[str, Any], costs: dict[tuple[uuid.UUID, ExpenseType], Decimal]
    ) -> ShareFacts:
        """What the patient share needs, from the answers, the costs and the stay on record."""
        facts = read.reader
        applicant, spouse = read.applicant, read.at_home

        def paid(who: uuid.UUID | None, kinds: frozenset[ExpenseType]) -> Decimal:
            return sum((v for (p, t), v in costs.items() if p == who and t in kinds), Decimal(0))

        stays = {
            s.person_id: s for s in facts.of_people(self.status.stays, InstitutionalStay.person_id)
        }
        stay, other = stays.get(applicant), read.also_applying
        # A couple who are both in an institution keep a home only if admitted the same day
        # (section 8.8(A)(1)(d)): otherwise one of them still lived there.
        left_behind = other is not None and not (
            stay is not None and other in stays and _start(stays[other]) == _start(stay)
        )
        own = {k: Decimal(said[k]) for k in OWN_COSTS if said.get(k) is not None}
        special = {k: said.get(SPECIAL_ANSWERS.get(k, k)) for k in SpecialNeeds.model_fields}
        special.pop("source")
        home = said.get("home_return_certified")
        return ShareFacts(
            hcbs_household=HcbsHousehold(said.get("hcbs_household") or "own"),
            double_room=bool(said.get("double_room")),
            ssi_1619b=said["ssi_1619b"],
            dependent_family=said["dependent_family"],
            spouse_shelter_costs=own.get("spouse_shelter_costs", paid(spouse, SHELTER_ONLY)),
            spouse_pays_utilities=said.get("spouse_pays_utilities") or paid(spouse, UTILITIES) > 0,
            ordered_allowance=said.get("ordered_spousal_allowance"),
            health_coverage_costs=own.get("health_coverage_costs", paid(applicant, HEALTH)),
            special=SpecialNeeds(**{k: v for k, v in special.items() if v is not None})
            if any(v is not None for v in special.values())
            else None,
            home=None
            if home is None
            else HomeKept(
                monthly_costs=own.get("home_costs", paid(applicant, SHELTER_EXPENSE_TYPES)),
                return_certified=home,
                someone_at_home=said["someone_at_home"] or left_behind,
            ),
            admitted_on=_start(stay) if stay else None,
            determined_on=facts.known_at.date(),
        )
