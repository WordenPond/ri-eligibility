"""Citizenship and immigration status for MAGI Medicaid (#43): 42 CFR 435.406; 8 U.S.C. 1613,
1641; Social Security Act 1903(v) as amended by P.L. 119-21 section 71109; 210-RICR-10-00-3
section 3.7.

The law is one for all of Medicaid, the Medicare Savings Programs included (CMS SHO #26-001,
footnote 14 and page 7; section 3.7(A)), so MSP, EAD and LTSS applications are decided by these
same rules (``medicaid.status.having_status``).

``magi.immigration_status`` decides whether a person's status lets them have full Medicaid in a
month. Children under 19 and pregnant people are covered whatever their status: lawfully
residing ones under CHIPRA 214, pregnant people otherwise through the baby they carry, and other
children by state-funded coverage (section 3.7(C), (D), (E)). For everyone else the status has to
be one that is eligible, and a lawful permanent resident has to have waited five years unless an
exception applies.

Which statuses are eligible changed on October 1, 2026 (section 71109): version 1 takes the
qualified non-citizens of 8 U.S.C. 1641(b) and (c), version 2 only lawful permanent residents,
Cuban and Haitian entrants and COFA migrants. Someone who isn't eligible may still have Emergency
Medicaid (section 3.7(F), 210-RICR-40-05-1), which these rules don't decide.

A status that would make someone eligible counts before it is verified: Rhode Island gives
temporary, provisional eligibility during the reasonable opportunity period to prove it (section
3.7.1(A)(2)(a)(1); 42 CFR 435.956(b), 435.911(c)). The decision shows it as
``reasonable_opportunity``. One that would make them ineligible is taken as said.
"""

import calendar
import uuid
from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource, VerificationStatus
from app.models.status import ImmigrationStatus as S
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, rule
from app.rules.programs.snap.person import months_between

RICR = "https://rules.sos.ri.gov/regulations/part/210-10-00-3"
NOT_ELIGIBLE_STATUS = "MAGI-IMMIGRATION-STATUS"
WAITING = "MAGI-FIVE-YEAR-WAIT"
PROVISIONAL = "reasonable_opportunity"
OPPORTUNITY_ENDS = "reasonable_opportunity_ends"
NOT_PROVED = "MAGI-STATUS-NOT-VERIFIED"
DOCUMENTS_WAIVED = "citizenship_documents_waived"
REASONS = {
    NOT_ELIGIBLE_STATUS: "Not a citizen, or a non-citizen whose status is eligible in the month",
    WAITING: "Not yet five years in a status that waits for full Medicaid",
}

CITIZENS = frozenset({S.US_CITIZEN, S.US_NATIONAL})
# Treated as refugees, never waiting (8 U.S.C. 1613(b)(1); P.L. 106-386, 111-118; section
# 3.7(B)(2)(a)). Afghan and Ukrainian parolees are recorded as parolees and are not told apart.
LIKE_REFUGEES = frozenset(
    {
        S.REFUGEE,
        S.ASYLEE,
        S.WITHHOLDING_OF_REMOVAL,
        S.TRAFFICKING_VICTIM,
        S.SPECIAL_IMMIGRANT_VISA,
    }
)
# Qualified non-citizens until September 30, 2026 (8 U.S.C. 1641(b), (c); COFA migrants from
# P.L. 116-260 section 208; Amerasians and American Indians born in Canada are admitted for
# permanent residence).
QUALIFIED = frozenset(
    {
        S.LAWFUL_PERMANENT_RESIDENT,
        S.CUBAN_HAITIAN_ENTRANT,
        S.COFA_MIGRANT,
        S.PAROLEE,
        S.CONDITIONAL_ENTRANT,
        S.BATTERED_NONCITIZEN,
        S.AMERASIAN,
        S.AMERICAN_INDIAN_BORN_ABROAD,
        *LIKE_REFUGEES,
    }
)
# From October 1, 2026 (Social Security Act 1903(v)(5); section 3.7(A)). Amerasians and
# American Indians born in Canada are lawful permanent residents.
ELIGIBLE_FROM_OCTOBER_2026 = frozenset(
    {
        S.LAWFUL_PERMANENT_RESIDENT,
        S.CUBAN_HAITIAN_ENTRANT,
        S.COFA_MIGRANT,
        S.AMERASIAN,
        S.AMERICAN_INDIAN_BORN_ABROAD,
    }
)
# Who waits five years unless an exception applies (8 U.S.C. 1613(a), (b)).
WAITS = frozenset(
    {S.LAWFUL_PERMANENT_RESIDENT, S.PAROLEE, S.CONDITIONAL_ENTRANT, S.BATTERED_NONCITIZEN}
)
# A status held before becoming a permanent resident that spares the wait (1613(b)(1)).
SPARED_BEFORE = LIKE_REFUGEES | {S.CUBAN_HAITIAN_ENTRANT, S.AMERASIAN}


class StatusFacts(BaseModel):
    """One person's status as recorded. ``status_granted_on``: when they got it, from which the
    five years are counted; ``prior_status``: what they held before becoming a permanent
    resident; ``military_connection``: an honorably discharged veteran or on active duty, or the
    spouse or unmarried dependent child of one (8 U.S.C. 1613(b)(2))."""

    model_config = ConfigDict(extra="forbid")

    status: S | None = None
    verification: VerificationStatus = VerificationStatus.UNVERIFIED
    fact_id: uuid.UUID | None = None
    status_granted_on: date | None = None
    prior_status: S | None = None
    military_connection: bool = False
    age: int | None = None
    pregnant: bool = False
    # The day the electronic sources were asked and didn't confirm the status: the reasonable
    # opportunity period to prove it is counted from then.
    checked_on: date | None = None
    # On Medicare, SSI or Social Security disability benefits: a citizen or national then never
    # has to document it (42 CFR 435.406(a)(1)(iii); Social Security Act 1903(x)(2)). Left out of
    # the stored input when false, as in every decision made before it was read.
    documents_waived: bool = Field(default=False, exclude_if=lambda waived: not waived)
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class OpportunityFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_on: date
    source: EvidenceSource = EvidenceSource.FDSH_VLP


@rule(
    id="magi.reasonable_opportunity",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(source="42 CFR 435.956(b); 210-RICR-10-00-3 section 3.7.1(A)(2)", url=RICR),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.DECISION_DATE,
    reasons={NOT_PROVED: "The status was not proved within the reasonable opportunity period"},
)
def reasonable_opportunity(ctx: RuleContext, facts: OpportunityFacts) -> Criterion:
    """Time to prove a status

    When the electronic sources don't confirm a citizenship or immigration status that would make
    someone eligible, they have a reasonable opportunity to prove it, and are covered meanwhile:
    90 days from the day the notice asking for proof is received, five days after the day on it.
    Decided after that, with the status still unproved, they are not eligible on it.
    """
    days = ctx.parameter("magi.immigration.reasonable_opportunity_days")
    received, period = int(days.number("notice_received")), int(days.number("period"))
    checked = ctx.input("status_checked_on", facts.checked_on, facts.source)
    ends = ctx.derive(OPPORTUNITY_ENDS, lambda c: c + timedelta(days=received + period), checked)
    decided = ctx.input("decision_date", ctx.date(RelevantDate.DECISION_DATE), "derived")
    return ctx.compare(
        decided,
        "<=",
        ends,
        label="Within the reasonable opportunity period",
        reason_fail=NOT_PROVED,
    )


def _decide(ctx: RuleContext, facts: StatusFacts, eligible: frozenset[S]) -> Criterion:
    """The steps both versions share; ``eligible`` is the statuses of the version, other than
    citizens and nationals."""
    ages = ctx.parameter("magi.coverage.ages")
    age = ctx.input("age", facts.age, facts.source)
    pregnant = ctx.input("pregnant", facts.pregnant, facts.source)
    child = ctx.compare(age, "<", ages.number("child_under"), label="Under 19")
    expecting = ctx.is_true(pregnant, label="Pregnant")
    if Outcome.PASS in (child.outcome, expecting.outcome):
        # Covered whatever the status (section 3.7(C)-(E)): nothing about it to prove.
        return ctx.any_of("A child or a pregnant person, whatever their status", child, expecting)
    allowed = {s.value for s in CITIZENS | eligible}
    said = facts.status.value if facts.status is not None else None
    # A citizen on Medicare, SSI or disability benefits is taken at their word.
    waived = facts.documents_waived and facts.status in CITIZENS
    if waived:
        ctx.input(DOCUMENTS_WAIVED, True, "derived")
    status = ctx.input(
        "immigration_status",
        said,
        facts.source,
        verification=facts.verification,
        # Only a status that would make them eligible waits for proof; another is taken as said.
        verify=said in allowed and not waived,
        fact_id=facts.fact_id,
    )
    has = ctx.derive("eligible_status", lambda s: s in allowed, status)
    steps = [
        ctx.is_true(
            has,
            label="A citizen, or a non-citizen status that is eligible",
            reason_fail=NOT_ELIGIBLE_STATUS,
        )
    ]
    spared = (
        facts.military_connection
        or facts.prior_status in SPARED_BEFORE
        or facts.status not in WAITS
    )
    if not spared:
        month = ctx.date(RelevantDate.BENEFIT_MONTH)
        last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        needed = ctx.parameter("magi.immigration.waiting_months").number()
        since = ctx.input("status_granted_on", facts.status_granted_on, facts.source)
        # By the month's last day: the month the five years end is covered.
        waited = ctx.derive("months_in_status", lambda s: months_between(s, last), since)
        steps.append(
            ctx.compare(
                waited,
                ">=",
                needed,
                label="Five years since the status was granted",
                reason_fail=WAITING,
            )
        )
    decided = ctx.all_of("Citizenship or immigration status", *steps)
    if decided.outcome is Outcome.PENDING_VERIFICATION:
        opportunity = None
        if facts.checked_on is not None:
            opportunity = ctx.apply(
                reasonable_opportunity, OpportunityFacts(checked_on=facts.checked_on)
            )
            if (ends := opportunity.find(OPPORTUNITY_ENDS)) is not None:
                ctx.derive(OPPORTUNITY_ENDS, lambda v=ends.value: v)
        if opportunity is not None and opportunity.outcome is Outcome.FAIL:
            decided = ctx.all_of("Not proved in time", decided, opportunity)
        else:
            ctx.derive(PROVISIONAL, lambda: True)
            decided = ctx.before_verified("Eligible while the status is being verified", decided)
    if child.outcome is Outcome.UNKNOWN:  # a child, whatever the status, if young enough
        return ctx.any_of("A child, or a status that is eligible", child, decided)
    return decided


@rule(
    id="magi.immigration_status",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="42 CFR 435.406, 435.956(b); 8 U.S.C. 1613, 1641; Social Security Act 1903(v)(4)",
        url="https://www.ecfr.gov/current/title-42/section-435.406",
    ),
    effective=date(2014, 1, 1),
    until=date(2026, 10, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons=REASONS,
)
def immigration_status_v1(ctx: RuleContext, facts: StatusFacts) -> Criterion:
    """Citizenship and immigration status

    Children under 19 and pregnant people are covered whatever their status. Anyone else has to
    be a citizen, a national or a qualified non-citizen, such as a lawful permanent resident, a
    refugee, an asylee or a COFA migrant. A permanent resident, a parolee or a battered
    non-citizen waits five years from getting the status, unless they were a refugee or an
    asylee before, or are a veteran or on active duty, or the family of one. A status that would
    make someone eligible counts while it is being verified.
    """
    return _decide(ctx, facts, QUALIFIED)


@rule(
    id="magi.immigration_status",
    version=2,
    program=Program.MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1903(v)(5) (P.L. 119-21 section 71109); 42 CFR 435.956(b); "
        "8 U.S.C. 1613; 210-RICR-10-00-3 sections 3.7, 3.7.1",
        url=RICR,
    ),
    effective=date(2026, 10, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons=REASONS,
)
def immigration_status_v2(ctx: RuleContext, facts: StatusFacts) -> Criterion:
    """Citizenship and immigration status

    Children under 19 and pregnant people are covered whatever their status. From October 1,
    2026, anyone else has to be a citizen, a national, a lawful permanent resident, a Cuban or
    Haitian entrant or a COFA migrant. Refugees, asylees and parolees who are not permanent
    residents are no longer eligible. A permanent resident waits five years from getting the
    status, unless they were a refugee or an asylee before, or are a veteran or on active duty,
    or the family of one. A status that would make someone eligible counts while it is being
    verified.
    """
    return _decide(ctx, facts, ELIGIBLE_FROM_OCTOBER_2026)
