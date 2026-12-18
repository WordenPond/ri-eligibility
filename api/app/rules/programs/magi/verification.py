"""Reasonable compatibility of MAGI income (#43): 42 CFR 435.952(c); 210-RICR-30-00-5.9, 5.10.

``magi.income_compatibility`` compares a household's attested monthly income with what
electronic data sources found, against the income limit of the coverage group decided. When the
two are reasonably compatible, or a reasonable explanation is given for the difference, the
attestation is accepted and nothing more is asked. Otherwise the applicant is asked for proof of
current income (section 5.11).
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.db.temporal import EvidenceSource
from app.params import Citation
from app.rules import Criterion, Program, RelevantDate, RuleContext, rule

RICR = "https://rules.sos.ri.gov/regulations/part/210-30-00-5"
NOT_COMPATIBLE = "MAGI-INCOME-NOT-COMPATIBLE"
Money = Decimal
NONE_GIVEN = "none"


class Explanation(StrEnum):
    """The reasonable explanations Rhode Island accepts for a difference in income
    (210-RICR-30-00-5.10(B))."""

    LOST_JOB = "lost_job"
    DECREASE_IN_HOURS = "decrease_in_hours"
    MULTIPLE_EMPLOYERS = "multiple_employers"
    SELF_EMPLOYED = "self_employed"
    DO_NOT_FILE_TAXES = "do_not_file_taxes"
    HAVE_NOT_FILED_TAXES_YET = "have_not_filed_taxes_yet"
    HOMELESS = "homeless"
    DOMESTIC_VIOLENCE = "domestic_violence"
    NATURAL_DISASTER = "natural_disaster"
    FLUCTUATING_INCOME = "fluctuating_income"
    COMMISSIONS = "commissions"
    CAPITAL_GAINS = "capital_gains"
    DIVIDENDS = "dividends"
    ROYALTIES = "royalties"
    SEASONAL_WORKER = "seasonal_worker"
    DIVORCE_OR_MARRIAGE = "divorce_or_marriage"
    DEATH_IN_FAMILY = "death_in_family"
    IDENTITY_THEFT = "identity_theft"


class CompatibilityFacts(BaseModel):
    """``attested``: the household's monthly income as the application says; ``data``: the
    same household's monthly income as electronic sources found it (``data_source``);
    ``limit``: the monthly income limit of the coverage group decided; ``explanation``: a
    reasonable explanation given for a difference, if any."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attested: Money = Field(ge=0, max_digits=12, decimal_places=2)
    data: Money = Field(ge=0, max_digits=12, decimal_places=2)
    limit: Money = Field(ge=0, max_digits=12, decimal_places=2)
    data_source: EvidenceSource = EvidenceSource.SWICA
    explanation: Explanation | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


@rule(
    id="magi.income_compatibility",
    version=1,
    program=Program.MAGI_MEDICAID,
    citation=Citation(source="42 CFR 435.952(c); 210-RICR-30-00-5 sections 5.9, 5.10", url=RICR),
    effective=date(2019, 12, 1),  # as magi.verification.compatibility_pct
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={NOT_COMPATIBLE: "The income said and the income found differ too much"},
)
def income_compatibility(ctx: RuleContext, facts: CompatibilityFacts) -> Criterion:
    """Reasonable compatibility of income

    The income the application states is checked against electronic data. The two are
    reasonably compatible when both are at or below the income limit, or both above it. When the
    statement is at or below the limit and the data above it, they are still compatible if the
    data is no more than 10% higher. A larger difference is accepted when the person gives one of
    the reasonable explanations the State lists, such as a lost job or fewer hours; otherwise
    proof of current income is needed. When the statement is above the limit, it stands.
    """
    attested = ctx.input("attested_income", facts.attested, facts.source)
    data = ctx.input("income_data", facts.data, facts.data_source)
    limit = ctx.input("income_limit", facts.limit, "derived")
    if facts.attested > facts.limit or facts.data <= facts.limit:
        # Both on the same side of the limit, or the statement already over it: the
        # difference doesn't change what the statement decides (section 5.9(B)(1), (2)).
        same = ctx.derive(
            "same_side_of_the_limit", lambda a, d, m: a > m or d <= m, attested, data, limit
        )
        return ctx.is_true(same, label="The difference doesn't change eligibility")
    share = ctx.parameter("magi.verification.compatibility_pct").number()
    allowed = ctx.derive("difference_allowed", lambda d: d * share, data)
    difference = ctx.derive("income_difference", lambda a, d: d - a, attested, data)
    # None given is an answer, "none", not a missing fact: then proof is needed.
    said = facts.explanation.value if facts.explanation is not None else NONE_GIVEN
    explained = ctx.input("reasonable_explanation", said, facts.source)
    given = ctx.derive("explanation_given", lambda e: e != NONE_GIVEN, explained)
    return ctx.any_of(
        "Reasonably compatible",
        ctx.compare(difference, "<=", allowed, label="Within 10% of the data"),
        ctx.is_true(given, label="A reasonable explanation for the difference"),
        reason_fail=NOT_COMPATIBLE,
    )
