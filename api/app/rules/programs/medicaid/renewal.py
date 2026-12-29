"""A renewal that can't be decided from what is on record (#45): docs/architecture/renewal.md.

A renewal is a decision on the month a period ends (42 CFR 435.916). When what is on record
doesn't decide it (ex parte, 435.916(a)(2)), the person is sent a renewal form with what the agency
has, and at least 30 days from its date to answer it (435.916(a)(3)(i)). Decided after them with
what is needed still missing, the renewal fails: the coverage ends with advance notice, and the
person can still send the form within 90 days after it ends, without a new application
(435.916(a)(3)(iii)). Non-MAGI groups may follow the same procedure (435.916(b)); Rhode Island
does (210-RICR-40-00-2 section 2.9).

Each Medicaid application rule (``msp.application``, ``abd.ead_application``,
``ltss.application``, ``magi.application``) ends with ``renewing``: it changes nothing unless the
month decided is a renewal that is undecided.
"""

from collections.abc import Callable
from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Outcome, Program, RelevantDate, RuleContext, RuleDef, rule

IFR = "https://www.govinfo.gov/content/pkg/FR-2026-06-03/html/2026-11094.htm"
NOT_ANSWERED = "MEDICAID-RENEWAL-NOT-ANSWERED"
# Conclusions a decision shows at the top: the renewal form is its notice, and by when to send it.
ASKED = "renewal_form_asked"
RESPOND_BY = "renewal_respond_by"
CONCLUSIONS = (ASKED, RESPOND_BY)


class RenewalFacts(BaseModel):
    """The month decided renews a period that ends as it begins (``period_end``). ``forms``:
    the days a renewal form for this month was given, read from the notices recorded as given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    period_end: date
    forms: list[date] = Field(default_factory=list, max_length=50)
    source: EvidenceSource = EvidenceSource.CASEWORKER


@rule(
    id="medicaid.renewal_response",
    version=1,
    program=Program.COMMON,
    citation=Citation(
        source="42 CFR 435.916(a)(3), (b); 210-RICR-30-00-3 section 3.2; 210-RICR-40-00-2 "
        "section 2.9",
        url=IFR,
    ),
    effective=date(2014, 1, 1),
    relevant_date=RelevantDate.BENEFIT_MONTH,
    reasons={NOT_ANSWERED: "The renewal form or what it asked for was not sent in time"},
)
def renewal_response(ctx: RuleContext, facts: RenewalFacts) -> Criterion:
    """Renewal form

    A renewal that can't be decided from what is on record asks for a renewal form, which this
    decision's notice is. The person has at least 30 days from the date of the form to send it,
    with what it asks for, counted from the latest form given. Until then nothing is decided
    against them, and their coverage goes on. Decided after the 30 days with what is needed still
    missing, the renewal fails, and the coverage ends with advance notice.
    """
    decided = ctx.date(RelevantDate.DECISION_DATE)
    # From the date of the renewal form: of the latest, if one was given again (the reading that
    # favors the person; 435.916(a)(3)(i)(B) doesn't say).
    latest = ctx.input("renewal_form_given_on", max(facts.forms, default=None), facts.source)
    if latest.missing:
        asked = ctx.input(ASKED, True, "derived")
        return ctx.establish("A renewal form, with this decision", asked, latest)
    days = int(ctx.parameter("medicaid.renewal_response_days").number())
    due = ctx.derive(RESPOND_BY, lambda d: d + timedelta(days=days), latest)
    on = ctx.input("decision_date", decided, "derived")
    within = ctx.compare(on, "<=", due, label="within_days_to_respond", reason_fail=NOT_ANSWERED)
    if within.outcome is not Outcome.PASS:
        return ctx.all_of("Renewal form", within)
    asked = ctx.input(ASKED, True, "derived")
    answer = ctx.input("renewal_form_answer", None, facts.source)
    return ctx.all_of(
        "Renewal form", within, ctx.establish("Waiting for the renewal form", asked, due, answer)
    )


def renewing(
    ctx: RuleContext, label: str, result: Criterion, renewal: RenewalFacts | None
) -> Criterion:
    """``result``, the decision of a Medicaid application rule, unless the month is a renewal
    that ``result`` leaves undecided: then a renewal form is asked for, waited on, or, once its
    days are over, the renewal fails. What it concluded is shown at the top."""
    if renewal is None or result.outcome not in (Outcome.UNKNOWN, Outcome.PENDING_VERIFICATION):
        return result
    response = ctx.apply(renewal_response, renewal)
    for name in CONCLUSIONS:
        if (found := response.find(name)) is not None:
            ctx.derive(name, lambda v=found.value: v)
    if response.outcome is Outcome.FAIL:
        return ctx.all_of(label, result, response)
    return ctx.all_of(label, result, ctx.alongside("Renewal form", response))


def without_renewal[F: BaseModel](
    ctx: RuleContext, rule_def: RuleDef[[F]]
) -> Callable[[F], Criterion]:
    """Apply ``rule_def`` to other facts, such as income as data sources found it, deciding only
    eligibility: the renewal is asked for, and a death and a status read, once, around the whole
    decision."""
    once = {"renewal": None, "death": None}

    def apply(facts: F) -> Criterion:
        read = {**once, "immigration": None} if "immigration" in type(facts).model_fields else once
        return ctx.apply(rule_def, facts.model_copy(update=read))

    return apply


__all__ = [
    "ASKED",
    "CONCLUSIONS",
    "NOT_ANSWERED",
    "RESPOND_BY",
    "RenewalFacts",
    "renewal_response",
    "renewing",
    "without_renewal",
]
