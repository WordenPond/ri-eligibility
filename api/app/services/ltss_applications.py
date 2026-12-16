"""Record an application for Medicaid long-term services and supports as self-attested evidence,
and decide it from the evidence on record (#231): docs/architecture/ltss-application.md. What all
applications decided by the SSI method share is in ``SsiApplicationService``; the applicant gets a
determination of ``ltss.application``.

The spouse on it is the community spouse, wherever they live, so no living group is formed. The
applicant's own income counts; the couple's resources count together. A transfer of assets is a
registered fact of the person who made it, valid from the day of the transfer.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.logging import get_logger
from app.models.facts import PersonFact
from app.models.financial import Expense, ExpenseType, Frequency
from app.models.status import MedicareEntitlement, MedicarePart
from app.rules import Program
from app.rules.programs.ltss.eligibility import LevelOfCare, LtssApplicationFacts, ltss_application
from app.rules.programs.ltss.transfers import CareSetting, Transfer, TransferExemption
from app.schemas.ltss_application import LtssApplicationIn
from app.schemas.msp_application import ApplyingPersonIn
from app.services.evidence import Provenance
from app.services.facts import current_attributes
from app.services.ssi_applications import Read, SsiApplicationService

log = get_logger(__name__)

LEVEL = "level_of_care"
TRANSFER = "asset_transfer"


def _start(row: PersonFact) -> date:
    """The first day a fact holds: every evidence period has one (valid_period_has_start)."""
    start = row.valid_period.lower
    assert start is not None  # noqa: S101 (a database constraint)
    return start


class LtssApplicationService(SsiApplicationService[LtssApplicationIn, LtssApplicationFacts]):
    PROGRAM = Program.NON_MAGI_MEDICAID
    ANSWERS = "ltss_answers"
    RULE = ltss_application
    TITLE = "long-term services and supports"
    SPOUSE_LIVES_WITH = False

    def logged_recorded(self, application_id: uuid.UUID) -> None:
        log.info("ltss_application_recorded", application_id=str(application_id))

    def logged_determined(self, application_id: uuid.UUID, determination_id: uuid.UUID) -> None:
        log.info(
            "ltss_determined",
            application_id=str(application_id),
            determination_id=str(determination_id),
        )

    def record_person(
        self, body: LtssApplicationIn, person: Any, who: uuid.UUID, said: Provenance
    ) -> dict[str, object]:
        assert isinstance(person, ApplyingPersonIn)  # noqa: S101 (typed by the schema)
        on = body.application_date
        for t in body.transfers:
            if t.by == person.ref:
                transfer = {
                    "equity_value": t.equity_value,
                    "received": t.received or "0",
                    "returned": t.returned or "0",
                    "exemption": t.exemption.value if t.exemption else None,
                }
                self.answers.record(
                    who,
                    TRANSFER,
                    {k: v for k, v in transfer.items() if v is not None},
                    said,
                    t.transferred_on,
                )
        if person.ref != body.applicant:
            return {}
        medicare = body.medicare
        if medicare.part_a in ("premium_free", "bought"):
            free = medicare.part_a == "premium_free"
            self.status.record_medicare(who, MedicarePart.A, said, on, premium_free=free)
        if medicare.part_b:
            self.status.record_medicare(who, MedicarePart.B, said, on)
        if Decimal(body.medical_expenses) > 0:
            self.finances.record_expense(
                who,
                ExpenseType.MEDICAL,
                Decimal(body.medical_expenses),
                Frequency.MONTHLY,
                said,
                on,
            )
        if (level := body.level_of_care) is not None:
            found: dict[str, object] = {
                "level": level.level.value,
                "assessed_by": level.assessed_by,
            }
            if level.assessed_on is not None:
                found["assessed_on"] = level.assessed_on.isoformat()
            self.answers.record(who, LEVEL, found, said, on)
        asked = body.retroactive_from
        return {
            "setting": body.setting.value,
            "retroactive_from": asked.isoformat() if asked else None,
            "without_medicare": True
            if medicare.part_a == "none" and medicare.part_b is False
            else None,
        }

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
        medical = sum(
            (
                row.amount
                for row in facts.of_people(self.finances.expenses, Expense.person_id)
                if row.person_id == applicant
                and row.expense_type is ExpenseType.MEDICAL
                and row.frequency is Frequency.MONTHLY
            ),
            Decimal(0),
        )
        asked = said.get("retroactive_from")
        born = read.born.get(applicant)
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
            transfers=transfers,
            retroactive_from=date.fromisoformat(asked) if asked else None,
        )
