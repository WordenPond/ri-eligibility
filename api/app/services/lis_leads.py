"""Take in SSA's Extra Help leads as Medicare Savings Program applications (#215):
docs/architecture/lis-leads.md.

A lead is an application, filed on the Extra Help application's date, unless the person objected,
and then SSA sends nothing (Social Security Act 1935(a)(4); SSA-1020 question 15; 210-RICR-40-05-1
section 1.7.3(A)(2)). It is recorded as the MSP application form's facts are, with SSA as their
source, and decided the same way (``MspApplicationService``).

What SSA reports is used without asking for it again (CMS SMDL #10-003; CIB 2021-11-01; 42 CFR
435.952(c)). What it doesn't report stays open, so the decision asks for it: Part A, and when the
person stopped at question 3 or didn't give SSA what it asked for, the income and resources.

Callers own the transaction. Nothing about a person is logged.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import AuditAction, current_context
from app.core.logging import get_logger
from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.application import Application, ApplicationPerson, ApplicationStatus
from app.models.financial import Frequency, IncomeType, ResourceType
from app.models.household import RelationshipType
from app.models.person import IdentifierType, SexAtBirth
from app.rules import Program
from app.schemas.lis_lead import LeadPerson, LisLead
from app.services.audit import audit_rows
from app.services.evidence import Provenance
from app.services.identifiers import IdentifierValidationError, normalize
from app.services.msp_applications import MspApplicationService
from app.services.person import DemographicsIn, NameIn
from app.services.snap_applications import LANGUAGE_NOT_ASKED, SOLE_OWNER

log = get_logger(__name__)

# The submission key of a lead is derived from it, so that the same lead sent again is the same
# application (uuid5 in this namespace).
LEADS = uuid.UUID("5f0b6c55-2a4e-4f61-9d0e-215a1d5e1ead")

# Unearned income for a month, of both spouses, counted as the applicant's (CMS Pub. 100-24
# chapter 1 section 1.6.2.3). Railroad retirement is an annuity (20 CFR 416.1121(a)). Other
# income is asked about: whether it is based on need decides how it counts.
UNEARNED = {
    "social_security": IncomeType.SOCIAL_SECURITY,
    "railroad_retirement": IncomeType.PENSION,
    "veterans_benefits": IncomeType.VETERANS_BENEFITS,
    "pensions_and_annuities": IncomeType.PENSION,
    "other_unearned": IncomeType.OTHER,
}
RESOURCES = {
    "bank_accounts": ResourceType.CHECKING,
    "investments": ResourceType.STOCKS_BONDS,
    "cash": ResourceType.CASH,
    "real_estate": ResourceType.OTHER_REAL_PROPERTY,
}


class LeadError(Exception):
    """A lead that can't be taken in. ``code`` says why, never with a value."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class TakenIn:
    """``already``: the same lead was taken in before. ``numbers_on_record``: how many of its
    Social Security numbers already belong to someone, who may be the same person; the new
    records don't get them, and a worker settles it."""

    application_id: uuid.UUID
    already: bool
    numbers_on_record: int


class LisLeadService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.msp = MspApplicationService(session)

    def take_in(self, lead: LisLead, received_on: date) -> TakenIn:
        """Record the lead as an MSP application the State received on ``received_on``, or
        return the one already recorded. Raises ``LeadError``."""
        if received_on < lead.application_date:
            raise LeadError("received_before_filed", "Received before the application date")
        index = self._index(lead.applicant)
        key = uuid.uuid5(LEADS, f"{index}|{lead.application_date}|{lead.decided_on}")
        digest = self._digest(lead)
        existing = self.msp._by_key(key)
        if existing is not None:
            return self._already(existing, digest)
        try:
            with self.session.begin_nested():
                return self._record(lead, received_on, key, digest)
        except IntegrityError:
            # Taken in at the same moment by another run.
            existing = self.msp._by_key(key)
            if existing is None:
                raise
            return self._already(existing, digest)

    def _index(self, person: LeadPerson) -> str:
        try:
            canonical = normalize(
                IdentifierType.SSN,
                person.ssn.get_secret_value(),
                allow_synthetic=self.msp.people.allow_synthetic,
            )
        except IdentifierValidationError:
            raise LeadError("ssn_invalid", "Not a Social Security number") from None
        return self.msp.people.cipher.blind_index(canonical, IdentifierType.SSN.value)

    def _digest(self, lead: LisLead) -> str:
        """A hash of the lead with its numbers replaced by their blind indexes."""
        said = lead.model_dump(mode="json")
        said["applicant"]["ssn"] = self._index(lead.applicant)
        if lead.spouse is not None:
            said["spouse"]["ssn"] = self._index(lead.spouse)
        return hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def _already(existing: Application, digest: str) -> TakenIn:
        if existing.content_hash != digest:
            raise LeadError("lead_changed", "Taken in before with other figures")
        return TakenIn(existing.id, already=True, numbers_on_record=0)

    def _record(self, lead: LisLead, received_on: date, key: uuid.UUID, digest: str) -> TakenIn:
        msp = self.msp
        on = lead.application_date
        said = Provenance(
            source=EvidenceSource.SSA_LIS_LEAD,
            verification_status=VerificationStatus.VERIFIED,
            reported_on=received_on,
        )
        on_record = 0
        ids: dict[str, uuid.UUID] = {}
        people = [("applicant", lead.applicant)]
        if lead.spouse is not None:
            people.append(("spouse", lead.spouse))
        for ref, person in people:
            row = msp.people.create_person(
                said,
                on,
                NameIn(person.given_name, person.family_name, person.middle_name, person.suffix),
                DemographicsIn(
                    person.birth_date, SexAtBirth.UNKNOWN, preferred_language=LANGUAGE_NOT_ASKED
                ),
            )
            ids[ref] = row.id
            number = person.ssn.get_secret_value()
            if msp.people.find_people_by_identifier(IdentifierType.SSN, number, on=received_on):
                on_record += 1
            else:
                msp.people.add_identifier(row.id, IdentifierType.SSN, number, said, on)
        applicant = ids["applicant"]
        answers: dict[str, object] = {
            "applying": True,
            "extra_help_filed_on": on.isoformat(),
            # SSA sends nothing for someone who objected.
            "objected_to_msp_application": False,
        }
        if lead.without_medicare:
            answers["without_part_a"] = True
        if not lead.figures_reported:
            answers["figures_not_reported"] = True
        msp.answers.record(applicant, msp.ANSWERS, answers, said, on)
        if "spouse" in ids:
            spouse = ids["spouse"]
            msp.answers.record(spouse, msp.ANSWERS, {"applying": False}, said, on)
            msp.graph.relate(applicant, spouse, RelationshipType.SPOUSE, said, on)
            msp.graph.form_living_group([applicant, spouse], said, on)
        if lead.figures_reported:
            self._figures(lead, ids, said, on)
        application = Application(
            program=Program.MSP,
            application_date=received_on,
            applicant_person_id=applicant,
            status=ApplicationStatus.SUBMITTED,
            created_by=current_context().actor_id,
            submission_key=key,
            content_hash=digest,
        )
        self.session.add(application)
        self.session.flush()
        listed = [
            ApplicationPerson(application_id=application.id, person_id=who, ref=ref, position=n)
            for n, (ref, who) in enumerate(ids.items())
        ]
        self.session.add_all(listed)
        self.session.flush()
        audit_rows(self.session, AuditAction.CREATE, [application, *listed])
        log.info("lis_lead_recorded", application_id=str(application.id))
        return TakenIn(application.id, already=False, numbers_on_record=on_record)

    def _figures(
        self, lead: LisLead, ids: dict[str, uuid.UUID], said: Provenance, on: date
    ) -> None:
        """Income and resources as SSA reports them; nothing for an amount of zero."""
        finances = self.msp.finances
        applicant = ids["applicant"]
        streams: list[tuple[uuid.UUID, IncomeType, str, Frequency]] = [
            (applicant, kind, getattr(lead, name), Frequency.MONTHLY)
            for name, kind in UNEARNED.items()
        ]
        streams += [
            (applicant, IncomeType.WAGES, lead.wages, Frequency.ANNUALLY),
            (applicant, IncomeType.SELF_EMPLOYMENT, lead.self_employment, Frequency.ANNUALLY),
        ]
        if "spouse" in ids:
            spouse = ids["spouse"]
            streams += [
                (spouse, IncomeType.WAGES, lead.spouse_wages, Frequency.ANNUALLY),
                (
                    spouse,
                    IncomeType.SELF_EMPLOYMENT,
                    lead.spouse_self_employment,
                    Frequency.ANNUALLY,
                ),
            ]
        for who, kind, amount, how_often in streams:
            if Decimal(amount):
                finances.record_income(who, kind, Decimal(amount), how_often, said, on)
        for name, resource in RESOURCES.items():
            value = Decimal(getattr(lead, name))
            if value:
                finances.create_resource(resource, value, {applicant: SOLE_OWNER}, said, on)
