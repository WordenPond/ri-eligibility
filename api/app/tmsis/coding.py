"""How a Medicaid or MSP segment is coded in the T-MSIS Eligible file (#50).

One ``Coded`` per segment: the T-MSIS eligibility group and what goes with it. Nothing here
decides eligibility: it reads the decision that granted the segment (its trace, and for MAGI the
funding rule run on the decision's own input) and names its group in CMS's terms. A segment that
can't be reported is ``LeftOutError``, with a reason the run counts.

Sources, by group (docs/architecture/tmsis.md has the table):

- T-MSIS Data Guide v4.0.42, ELIGIBILITY-GROUP (ELG.005.087) and its coding requirements.
- RI SPA 13-0018 (MAGI groups: S25 parents and caretakers, S28 pregnant women, S30 infants and
  children, S32 the adult group); RI SPA 13-0029 (the adult group's FMAP methodology).
- Partial duals (QMB, SLMB, QI, QDWI): Social Security Act 1902(a)(10)(E); 42 CFR 435.123
  ff.; the Data Guide's DUAL-ELIGIBLE-CODE (ELG.005.085) and RESTRICTED-BENEFITS-CODE (ELG.005.097)
  requirements.
- EAD: Social Security Act 1902(a)(10)(A)(ii)(X), 1902(m); 210-RICR-40-05-1 section 1.6.2.
- LTSS: 42 CFR 435.236 (institutions, special income level), 435.217 and the 1115 waiver's
  217-like group (home and community, decision of 2026-12-23: group 39), 435.120 (SSI).
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import cached_property
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.determinations import Determination, EligibilitySegment, FtiNotVisibleError
from app.models.status import DisabilityFact
from app.params import ParameterSet
from app.rules import Criterion, EvaluationDates, Evaluator, Program
from app.rules.programs.magi.application import MagiApplicationFacts, coverage_facts
from app.rules.programs.magi.funding import CHIP, FundingFacts, magi_medicaid_or_chip
from app.services.parameters import parameter_set
from app.services.status import StatusEvidence

NOT_LTSS = "888"
# T-MSIS LEVEL-OF-CARE-STATUS by the level the State's assessment found (210-RICR-50-00-1).
LEVEL_OF_CARE = {"highest": "003", "high": "003", "icf_iid": "004", "long_term_hospital": "001"}
ADULT_GROUP = frozenset({"72", "73", "74", "75"})
# A partial dual's group and dual code, and the dual code of a full-benefit one (QMB Plus,
# SLMB Plus), reported in the same group with restricted benefits code 1.
MSP = {
    "qmb": ("23", "01", "02"),
    "slmb": ("25", "03", "04"),
    "qi": ("26", "06", None),
    "qdwi": ("24", "05", None),
}


class LeftOutError(Exception):
    """Not reported. ``reason`` is one of ``REASONS``."""

    def __init__(self, reason: str) -> None:
        assert reason in REASONS  # noqa: S101 (a closed list, counted by the run)
        super().__init__(reason)
        self.reason = reason


REASONS = {
    "pregnant_demonstration": "pregnant, above 190% FPL: a demonstration population only",
    "medically_needy": "LTSS through the medically needy income test: its benefits are unsourced",
    "covered_by_magi": "LTSS through the MAGI adult group, reported on the MAGI segment",
    "funding_undecided": "the MAGI funding rule placed the person in another group",
    "federal_tax_information": "decided on federal tax information, which isn't redisclosed",
    "household_size_unknown": "no household size in the decision",
    "msp_with_full_medicaid": "QI or QDWI beside full Medicaid, which the law doesn't allow",
    "no_case": "no case links the segment's application",
    "no_name_or_birth_date": "no legal name or birth date on record",
    "status_not_reportable": "no citizenship or immigration status T-MSIS can report",
    "veteran_unknown": "a noncitizen not known to be a veteran or not: a military connection, "
    "which may be the family of one, or no answer",
    "no_medicare_number": "on Medicare with no Medicare Beneficiary Identifier on record",
    "adult_group_with_medicare": "the adult group beside Medicare, which the law doesn't allow",
    # One record about the person (app/tmsis/participation.py), the rest of them still sent.
    "no_county": "an address without its county",
    "home_outside_state": "a home outside Rhode Island",
    "no_phone": "a home address without a telephone number",
    "no_facility_number": "a stay in a facility without its provider number",
}


@dataclass(frozen=True)
class Coded:
    """One segment in T-MSIS terms. ``msp``: the MSP group, for a partial dual."""

    segment: EligibilitySegment
    case_id: uuid.UUID
    group: str  # ELIGIBILITY-GROUP
    state_group: str  # STATE-SPEC-ELIG-GROUP, at most 6 characters
    restricted: str  # RESTRICTED-BENEFITS-CODE
    chip: str  # CHIP-CODE
    income_standard: str  # INCOME-STANDARD-CODE: 01 MAGI, 02 non-MAGI
    household_size: int
    percent_fpl: int | None = None
    level_of_care: str = NOT_LTSS
    ssi: bool = False
    pregnant: bool = False
    msp: str | None = None

    @property
    def start(self) -> date:
        return segment_start(self.segment)

    @property
    def end(self) -> date | None:
        return self.segment.period.upper


def segment_start(segment: EligibilitySegment) -> date:
    """A segment's first day (a granted segment always has one)."""
    start: date = segment.period.lower  # type: ignore[assignment]
    return start


def nodes(trace: dict[str, Any]) -> list[dict[str, Any]]:
    """Every step of a stored trace, depth first."""
    found = [trace]
    for child in trace["children"]:
        found += nodes(child)
    return found


def value(trace: dict[str, Any], name: str) -> Any:
    """The first value named ``name`` that a step read or worked out, or None."""
    for node in nodes(trace):
        for used in node["inputs"]:
            if used["name"] == name:
                return used["value"]
    return None


def passed(trace: dict[str, Any], name: str) -> bool:
    """Whether a test on ``name`` passed: a last step (one with none under it, since a step
    also lists what the steps under it read) that read it."""
    return any(
        n["outcome"] == "pass" and not n["children"] and any(i["name"] == name for i in n["inputs"])
        for n in nodes(trace)
    )


def _size(trace: dict[str, Any]) -> int:
    size = value(trace, "family_size")
    if size is None:
        raise LeftOutError("household_size_unknown")
    return int(Decimal(str(size)))


class Coding:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.status = StatusEvidence(session)

    @cached_property
    def figures(self) -> ParameterSet:
        """Figures for reporting, as they stand now; drafts only where a decision could use them."""
        return parameter_set(self.session, allow_drafts=get_settings().demo_mode)

    def coded(self, segment: EligibilitySegment, row: Determination, case_id: uuid.UUID) -> Coded:
        """Raises ``LeftOutError``."""
        try:
            trace = row.trace
        except FtiNotVisibleError:
            raise LeftOutError("federal_tax_information") from None
        if segment.program is Program.MSP:
            return self._msp(segment, trace, case_id)
        if segment.program is Program.MAGI_MEDICAID:
            return self._magi(segment, row, trace, case_id)
        if segment.eligibility_group == "ead":
            return Coded(segment, case_id, "46", "EAD", "1", "1", "02", _size(trace))
        return self._ltss(segment, row, trace, case_id)

    def _msp(self, segment: EligibilitySegment, trace: dict[str, Any], case: uuid.UUID) -> Coded:
        group = str(segment.eligibility_group)
        code, _, _ = MSP[group]
        size = _size(trace)
        return Coded(segment, case, code, group.upper(), "3", "1", "02", size, msp=group)

    def _ltss(
        self,
        segment: EligibilitySegment,
        row: Determination,
        trace: dict[str, Any],
        case: uuid.UUID,
    ) -> Coded:
        level = LEVEL_OF_CARE[str(row.input_snapshot["level_of_care"])]
        home = row.input_snapshot["setting"] == "home_and_community"
        if passed(trace, "receives_ssi"):
            # On SSI, the household is the person: SSI counts no one else here.
            return Coded(
                segment, case, "11", "LTSSSI", "1", "1", "02", 1, level_of_care=level, ssi=True
            )
        if passed(trace, "special_income_limit") and self._by_ssi_method(trace):
            group, state = ("39", "LTSSHC") if home else ("42", "LTSSIN")
            return Coded(
                segment, case, group, state, "1", "1", "02", _size(trace), level_of_care=level
            )
        if passed(trace, "spend_down") and self._by_ssi_method(trace):
            raise LeftOutError("medically_needy")
        raise LeftOutError("covered_by_magi")

    @staticmethod
    def _by_ssi_method(trace: dict[str, Any]) -> bool:
        return any(
            n["label"] == "Income and resources by the SSI method" and n["outcome"] == "pass"
            for n in nodes(trace)
        )

    def _magi(
        self,
        segment: EligibilitySegment,
        row: Determination,
        trace: dict[str, Any],
        case: uuid.UUID,
    ) -> Coded:
        group = str(segment.eligibility_group)
        size = _size(trace)
        percent = Decimal(str(value(trace, "percent_fpl")))
        shown = int(percent) if percent <= 400 else None
        base: dict[str, Any] = {"household_size": size, "percent_fpl": shown}
        if group == "parent_caretaker_1931":
            return Coded(segment, case, "01", "MPAR", "1", "1", "01", **base)
        if group in ("child", "pregnant"):
            funded = self._funding(row, segment)
            within = next(n for n in funded.walk() if n.label == "Funding test").children[0]
            if group == "pregnant":
                if within.outcome.value != "pass":
                    raise LeftOutError("pregnant_demonstration")
                return Coded(segment, case, "05", "MPREG", "1", "1", "01", pregnant=True, **base)
            poverty = funded.find("poverty_level_child")
            title = funded.find("funding")
            assert poverty is not None and title is not None  # noqa: S101 (the rule records them)
            chip = "2" if title.value == CHIP else "1"
            code = "07" if poverty.value else "31"
            return Coded(segment, case, code, "MCHILD", "1", chip, "01", **base)
        # The adult group (42 CFR 435.119): not newly eligible at or below the converted
        # standard of December 1, 2009 for their population, newly eligible above it.
        standards = self.figures.get("tmsis.not_newly_eligible_fpl_ratio", segment_start(segment))
        if group == "other_parent_caretaker":
            limit: Decimal | None = standards.number("parent_caretaker")
        elif self._disabled(segment):
            limit = standards.number("disabled")
        else:
            limit = None
        code = "73" if limit is not None and percent <= limit * 100 else "72"
        return Coded(segment, case, code, "MADULT", "7", "1", "01", **base)

    def _disabled(self, segment: EligibilitySegment) -> bool:
        """A disability on record in the segment's first month: an application records one
        from the day it is filed, within the month it decides."""
        start = segment_start(segment)
        following = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return bool(
            self.status.disability.during(
                start, following, where=(DisabilityFact.person_id == segment.person_id,)
            )
        )

    def _params(self, row: Determination) -> ParameterSet:
        return parameter_set(self.session, as_of=row.params_as_of, allow_drafts=row.demo)

    def _funding(self, row: Determination, segment: EligibilitySegment) -> Criterion:
        """Funding, run on the decision's own input, as of its own figures and dates. Other
        coverage is read for the segment's first day."""
        facts = MagiApplicationFacts.model_validate(row.input_snapshot)
        insured = bool(self.status.coverage_of(segment.person_id, segment_start(segment)))
        dates = EvaluationDates(
            **{k: (date.fromisoformat(v) if v else None) for k, v in row.dates.items()}
        )
        found = Evaluator(self._params(row), dates).evaluate(
            magi_medicaid_or_chip,
            FundingFacts(
                coverage=coverage_facts(facts), other_coverage=insured, source=facts.source
            ),
        )
        placed = found.find("coverage_group")
        if placed is None or placed.value != segment.eligibility_group:
            raise LeftOutError("funding_undecided")
        return found
