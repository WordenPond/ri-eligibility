"""Situational elements of the T-MSIS Eligible file (#50): docs/architecture/tmsis.md#situational.

CMS asks for these when the State has them. Each is filled only from what is on record, and left
blank otherwise: never guessed.
"""

import calendar
import uuid
from datetime import date
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.application import Application
from app.models.case import Case
from app.models.determinations import Determination
from app.models.financial import Income, IncomeType
from app.models.household import Relationship, RelationshipType
from app.models.status import ImmigrationStatusFact
from app.rules.programs.magi.immigration import SPARED_BEFORE, WAITS
from app.services.evidence import EvidenceRepository
from app.tmsis.coding import Coded, Coding
from app.tmsis.layout import FOREVER

# INCOME-CODE: the highest percentage of the poverty guideline in each of CMS's bands.
INCOME_BANDS = ((100, "01"), (133, "02"), (150, "03"), (200, "04"), (255, "05"), (300, "06"))
INCOME_BAND_400, INCOME_OVER_400 = (400, "07"), "08"
# MARITAL-STATUS: married, or partnered or in a civil union, as the relationship on record says;
# nothing is said of anyone without one, who may never have married or be widowed.
MARITAL = {RelationshipType.SPOUSE: "19", RelationshipType.DOMESTIC_PARTNER: "24"}
# CONTINUOUS-ELIGIBILITY-CODE 001: twelve months of continuous eligibility for children under
# 19, required of every State from January 1, 2024 (Social Security Act 1902(e)(12) as amended
# by the Consolidated Appropriations Act, 2023, section 5112; CMS SHO #23-004).
CHILDREN = frozenset({"07", "31"})
CONTINUOUS_FROM = date(2024, 1, 1)
CONTINUOUS_CHILDREN = "001"
# TANF-CASH-CODE 2: received TANF (RI Works) cash assistance, as income on record shows.
RECEIVED_TANF = "2"
# ELIGIBILITY-TERMINATION-REASON for the reason a decision ended a segment, the first of its
# reasons in this list; ``None`` text unless CMS's code is "Other" (22), which needs one.
TERMINATION: dict[str, tuple[str, str | None]] = {
    "ABD-INCOME-NOT-COMPATIBLE": ("32", None),
    "ABD-RES-OVER": ("02", None),
    "MEDICAID-DECEASED": ("06", None),  # #52: coverage ends with the month of death
    "ABD-RESOURCES-NOT-COMPATIBLE": ("36", None),
    "EAD-INCOME-OVER": ("01", None),
    "EAD-NOT-AGED-BLIND-DISABLED": ("26", None),
    "EAD-RECEIVES-SSI": ("26", None),
    "LTSS-IN-PENALTY": ("22", "Transfer of assets penalty period"),
    "LTSS-INCOME-OVER": ("01", None),
    "LTSS-NO-LEVEL-OF-CARE": ("09", None),
    "LTSS-TRANSFER-PENALTY": ("22", "Transfer of assets penalty period"),
    "MAGI-CE-NOT-ANSWERED": ("13", None),
    "MAGI-CE-NOT-MET": ("25", None),
    "MAGI-CE-NOT-SHOWN": ("25", None),
    "MAGI-FIVE-YEAR-WAIT": ("33", None),
    "MAGI-IMMIGRATION-STATUS": ("33", None),
    "MAGI-INCOME-NOT-COMPATIBLE": ("32", None),
    "MAGI-INCOME-NOT-VERIFIED": ("32", None),
    "MAGI-INCOME-OVER": ("01", None),
    "MAGI-NO-GROUP": ("26", None),
    "MAGI-STATUS-NOT-VERIFIED": ("33", None),
    "MEDICAID-RENEWAL-NOT-ANSWERED": ("13", None),
    "MN-FAMILY-NO-GROUP": ("26", None),
    "MN-FAMILY-SPENDDOWN-NOT-MET": ("01", None),
    "MN-SPENDDOWN-NOT-MET": ("01", None),
    "MSP-INCOME-OVER": ("01", None),
    "MSP-NO-MEDICARE": ("26", None),
    "MSP-OTHER-MEDICAID": ("26", None),
}
# Reasons that decide a month without ending coverage someone has: a month before the
# application, or enrollment closed to newcomers.
NOT_AN_END = frozenset(
    {
        "EAD-NOT-THIS-MONTH",
        "LTSS-NOT-THIS-MONTH",
        "MAGI-RETRO-NO-SERVICES",
        "MAGI-RETRO-NOT-AVAILABLE",
        "MAGI-RETRO-TOO-EARLY",
        "MSP-NOT-THIS-MONTH",
        "MSP-QI-CLOSED",
    }
)


def income_code(percent: int | None) -> str | None:
    """INCOME-CODE for a percentage of the poverty guideline, whole as the file writes it."""
    if percent is None:
        return None
    for highest, code in (*INCOME_BANDS, INCOME_BAND_400):
        if percent <= highest:
            return code
    return INCOME_OVER_400


def add_months(day: date, months: int) -> date:
    """The same day ``months`` later, or that month's last day if it is shorter."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return day.replace(
        year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1])
    )


class Situational:
    def __init__(self, session: Session, coding: Coding) -> None:
        self.session = session
        self.coding = coding
        self.relationships = EvidenceRepository(session, Relationship)
        self.income = EvidenceRepository(session, Income)
        self.disclosed: list[Base] = []

    def variable(
        self,
        primary: Coded,
        start: date,
        end: date | None,
        people: set[uuid.UUID],
        status: ImmigrationStatusFact,
    ) -> dict[str, Any]:
        """ELG00003's situational elements for a stretch from ``start`` to ``end``. What is
        recorded from the filing day is read over the stretch, as Medicare and disability are."""
        decision = self.session.get(Determination, primary.segment.determination_id)
        applied = (
            self.session.get(Application, decision.application_id)
            if decision is not None and decision.application_id is not None
            else None
        )
        if applied is not None:
            self.disclosed.append(applied)
        partners = self.relationships.during(
            start,
            end or FOREVER,
            where=(
                or_(Relationship.from_person_id.in_(people), Relationship.to_person_id.in_(people)),
                Relationship.rel_type.in_(tuple(MARITAL)),
            ),
        )
        self.disclosed += partners
        return {
            "APPLICATION-SIGNATURE-DATE": applied.application_date if applied else None,
            "INCOME-CODE": income_code(primary.percent_fpl),
            "MARITAL-STATUS": MARITAL[partners[0].rel_type] if partners else None,
            "IMMIGRATION-STATUS-FIVE-YEAR-BAR-END-DATE": self._bar_ends(status, start),
        }

    def _bar_ends(self, status: ImmigrationStatusFact, start: date) -> date | None:
        """When the five years a status waits for full Medicaid end (8 U.S.C. 1613(a)), for a
        status that waits and isn't spared (1613(b)), from the day it was granted."""
        spared = status.military_connection or status.prior_status in SPARED_BEFORE
        if status.status not in WAITS or spared or status.status_granted_on is None:
            return None
        months = int(self.coding.figures.get("magi.immigration.waiting_months", start).number())
        return add_months(status.status_granted_on, months)

    def determinant(
        self, c: Coded, start: date, end: date | None, people: set[uuid.UUID]
    ) -> dict[str, Any]:
        """ELG00005's situational elements for one segment over a stretch from ``start`` to
        ``end``."""
        case = self.session.get(Case, c.case_id)
        due = case.renewal_due_date if case is not None else None
        tanf = self.income.during(
            start,
            end or FOREVER,
            where=(Income.person_id.in_(people),),
            income_type=IncomeType.TANF,
        )
        self.disclosed += tanf
        continuous = c.group in CHILDREN and c.start >= CONTINUOUS_FROM
        return {
            # Requirement 3: after the record's first day.
            "ELIGIBILITY-REDETERMINATION-DATE": due if due is not None and due > start else None,
            "CONTINUOUS-ELIGIBILITY-CODE": CONTINUOUS_CHILDREN if continuous else None,
            "TANF-CASH-CODE": RECEIVED_TANF if tanf else None,
        }

    def termination(self, c: Coded) -> dict[str, Any]:
        """Why a decision ended the segment, if one did and its reason maps to CMS's list."""
        ended_by = c.segment.ended_by_determination_id
        decision = self.session.get(Determination, ended_by) if ended_by is not None else None
        for reason in decision.reason_codes if decision is not None else ():
            if reason in TERMINATION:
                code, text = TERMINATION[reason]
                return {
                    "ELIGIBILITY-TERMINATION-REASON": code,
                    "ELIGIBILITY-TERMINATION-REASON-OTHER-TYPE-TEXT": text,
                }
        return {}
