"""Coverage ends after a confirmed death (#52): docs/architecture/death.md.

A person is eligible through the month they died in and for no month after. Only a confirmed
death counts: one verified by a death certificate or SSA's data (the fact type ``death``,
recorded by a worker). An unconfirmed report decides nothing, the reading that favors the person,
since a report of death can be wrong. Ending coverage then needs no advance notice: the agency
may send the notice no later than the date of action (42 CFR 431.213(a)); see
``MedicaidChanges.change``.

Each Medicaid application rule (``msp.application``, ``abd.ead_application``,
``ltss.application``, ``magi.application``) ends with ``living``: it changes nothing, and adds
nothing to the trace, unless a confirmed death came before the month decided. So every decision
already stored replays as it was.
"""

import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, rule

DECEASED = "MEDICAID-DECEASED"
CITATION = Citation(
    source="42 CFR 431.213(a); Social Security Act 1902(ww)(1) (P.L. 119-21 section 71104); "
    "42 CFR 407.48(a), 406.26(c)(1); 42 CFR 435.915(b)",
    url="https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-C/part-431/subpart-E/section-431.213",
)


class DeathFacts(BaseModel):
    """A person's death, as on record: the day, and how it is known."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    died_on: date
    source: EvidenceSource
    verification: VerificationStatus
    fact_id: uuid.UUID | None = None


@rule(
    id="medicaid.alive",
    version=1,
    program=Program.COMMON,
    citation=CITATION,
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={DECEASED: "The person died before the month"},
)
def medicaid_alive(ctx: RuleContext, facts: DeathFacts) -> Criterion:
    """Alive in the month

    A person is eligible through the month they died in, and for no month after it. Only a death
    confirmed by a death certificate or SSA's data is read here: "factual information confirming
    the death" (42 CFR 431.213(a)), as SSA's Death Master File is from 2027 (Social Security Act
    1902(ww)(1)(B)(i)).

    Why the end of the month: Medicare premium buy-in, and so the Medicare Savings Programs, ends
    "on the last day of the month in which the individual dies" (42 CFR 407.48(a), 406.26(c)(1)).
    For full Medicaid no rule found says whether it ends on the day of death or with its month.
    Eligibility here is decided a month at a time, a month counts when someone was eligible on any
    day of it (42 CFR 435.915(b)), and nothing is paid for services after a death
    (1902(ww)(1)(B)(iii)): so the month of death stays covered, the reading that favors the person.
    """
    month = ctx.input("benefit_month", ctx.date(RelevantDate.BENEFIT_MONTH), "derived")
    died = ctx.input(
        "died_on",
        facts.died_on,
        facts.source,
        verification=facts.verification,
        fact_id=facts.fact_id,
    )
    return ctx.compare(month, "<=", died, label="alive_in_the_month", reason_fail=DECEASED)


def confirmed_before(death: DeathFacts | None, month: date) -> bool:
    """Whether ``death`` is confirmed and came before ``month``."""
    return (
        death is not None
        and death.verification is VerificationStatus.VERIFIED
        and death.died_on < month
    )


def living(ctx: RuleContext, label: str, result: Criterion, death: DeathFacts | None) -> Criterion:
    """``result``, the decision of a Medicaid application rule, unless a confirmed death came
    before the month decided: then the person is eligible for nothing, whatever else it found."""
    if not confirmed_before(death, ctx.date(RelevantDate.BENEFIT_MONTH)):
        return result
    assert death is not None  # noqa: S101 (confirmed_before checks it)
    return ctx.all_of(label, ctx.apply(medicaid_alive, death))


__all__ = ["DECEASED", "DeathFacts", "confirmed_before", "living", "medicaid_alive"]
