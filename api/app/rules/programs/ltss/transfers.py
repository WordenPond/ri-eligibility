"""Transfers of assets for less than fair market value (Social Security Act 1917(c);
210-RICR-50-00-6 sections 6.6 to 6.6.2, 6.12).

Assets given away or sold for less than they were worth within the look-back period (60 months
before the application date) or after it cause a penalty: no payment for
long-term services and supports, at home or in an institution, for as many months as the
uncompensated value divided by the average monthly private-pay cost of care. The values of all
transfers are added together (6.6.1(E)(3)(b)) and a fraction of a month is not dropped
(6.6.1(E)(4)): what is left after whole months is divided by the daily cost.

The penalty starts on the later of the day the person is otherwise eligible and receiving an
institutional level of care, and the first day of the month of the first transfer (6.6.1(B)(2),
(E)(3)(b); 1917(c)(1)(D)(ii)). A penalty still running from an earlier transfer that day comes
first; this one follows it (6.6.1(E)(4)). What is left over, less than the daily cost, is not
counted as a day: the regulation doesn't say how to treat it (#222), and dropping it favors the
person. So a value less than a day's cost causes no penalty.

The look-back runs from the application date (6.5(B)); 6.6(B) counts it from the first day of
the month of application, which reaches further back, so 6.5(B)'s is used (#222).

When the spouse comes to need care too and becomes eligible after the penalty was set, the
period is divided in half between them (6.6.1(E)(2)). The regulation doesn't say whether the
whole period or what is left of it is halved (#222): half of the whole, from the start, is used
because it ends sooner, but never before the day the spouse became eligible. What happens to a
spouse's half when they die (the remainder goes to the survivor) is left to the worker.

A penalty is waived for undue hardship as the State decides it under 6.12(B)(3), which is
recorded here as a fact.
"""

import calendar
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.temporal import EvidenceSource, VerificationStatus
from app.params import Citation
from app.rules import ACCEPTED, Criterion, Program, RelevantDate, RuleContext, rule
from app.rules.programs.snap.certification import add_months

PENALTY = "LTSS-TRANSFER-PENALTY"
ZERO = Decimal(0)


class CareSetting(StrEnum):
    """Where long-term services and supports are given (210-RICR-50-00-2 section 2.7)."""

    NURSING_FACILITY = "nursing_facility"
    ICF_IDD = "icf_idd"  # intermediate care facility for people with intellectual disabilities
    LONG_TERM_HOSPITAL = "long_term_hospital"
    HOME_AND_COMMUNITY = "home_and_community"  # HCBS


INSTITUTIONS = frozenset(CareSetting) - {CareSetting.HOME_AND_COMMUNITY}


def cost_key(setting: CareSetting) -> str:
    """The private-pay cost that applies to a setting: home care is compared with a nursing
    facility, the level of care it takes the place of."""
    return (setting if setting in INSTITUTIONS else CareSetting.NURSING_FACILITY).value


class TransferExemption(StrEnum):
    """Why a transfer for less than its value causes no penalty (1917(c)(2); 6.6(B)(1))."""

    HOME_TO_SPOUSE = "home_to_spouse"  # (A)(i)
    HOME_TO_CHILD_UNDER_21 = "home_to_child_under_21"  # (A)(ii)
    HOME_TO_BLIND_OR_DISABLED_CHILD = "home_to_blind_or_disabled_child"  # (A)(ii)
    HOME_TO_SIBLING_WITH_EQUITY = "home_to_sibling_with_equity"  # (A)(iii), lived there a year
    HOME_TO_CAREGIVER_CHILD = "home_to_caregiver_child"  # (A)(iv), lived there and cared 2 years
    TO_SPOUSE = "to_spouse"  # (B)(i), or to another for the spouse's sole benefit
    TO_BLIND_OR_DISABLED_CHILD = "to_blind_or_disabled_child"  # (B)(iii), or a trust for them
    TRUST_FOR_DISABLED_UNDER_65 = "trust_for_disabled_under_65"  # (B)(iv)
    INTENDED_FAIR_VALUE = "intended_fair_value"  # (C)(i)
    NOT_TO_QUALIFY = "not_to_qualify"  # (C)(ii); 6.6(B)(1)(e), 6.6.2


class Transfer(BaseModel):
    """An asset the applicant or their spouse gave away or sold.

    ``equity_value`` is its fair market value less what was owed on it (6.3(A)(6), (7));
    ``received`` what was given for it; ``returned`` the value given back since
    (6.6.1(F)). ``exemption_verification``: whether the reason it causes no penalty is proved.
    Unproved, it waits for proof (6.6.2: the burden of proof is the applicant's), and is never
    counted against them meanwhile. ``None``: as decided before that was asked."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transferred_on: date
    equity_value: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    received: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    returned: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    exemption: TransferExemption | None = None
    exemption_verification: VerificationStatus | None = None
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED


class TransferFacts(BaseModel):
    """The transfers to review for one applicant for long-term services and supports.

    ``otherwise_eligible_from`` is the day they are eligible but for the penalty and receiving
    an institutional level of care (at home too); needed only when there is a penalty.
    ``earlier_penalty_end`` is the first day after a penalty already set from earlier transfers;
    ``spouse_eligible_from`` the day the spouse, also penalized, became eligible for long-term
    services and supports. ``undue_hardship`` is the State's finding under 6.12(B)(3)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    setting: CareSetting
    transfers: list[Transfer] = Field(default_factory=list)
    otherwise_eligible_from: date | None = None
    earlier_penalty_end: date | None = None
    spouse_eligible_from: date | None = None
    undue_hardship: bool = False
    source: EvidenceSource = EvidenceSource.SELF_ATTESTED

    @model_validator(mode="after")
    def _returned_at_most_given(self) -> "TransferFacts":
        if any(t.returned > max(t.equity_value - t.received, ZERO) for t in self.transfers):
            raise ValueError("more given back than was given for less than its value")
        return self


def _exempt_unproved(transfers: list[Transfer], since: date) -> list[Transfer]:
    """Transfers within the look-back that a reason nobody has proved yet keeps out."""
    return [
        t
        for t in sorted(transfers, key=lambda t: t.transferred_on)
        if t.transferred_on >= since
        and t.exemption is not None
        and t.exemption_verification not in (None, *ACCEPTED)
        and uncompensated(t) > 0
    ]


def plus_months(day: date, months: int) -> date:
    """The same day ``months`` later, or the last day of that month if it is shorter."""
    first = add_months(day.replace(day=1), months)
    last = calendar.monthrange(first.year, first.month)[1]
    return first.replace(day=min(day.day, last))


def uncompensated(transfer: Transfer) -> Decimal:
    """What was not given back for an asset (6.3(A)(16)), after any return (6.6.1(F))."""
    return max(transfer.equity_value - transfer.received - transfer.returned, ZERO)


@rule(
    id="ltss.transfer_penalty",
    version=1,
    program=Program.NON_MAGI_MEDICAID,
    citation=Citation(
        source="Social Security Act 1917(c); 210-RICR-50-00-6 sections 6.6, 6.6.1, 6.6.2, 6.12",
        url="https://rules.sos.ri.gov/regulations/part/210-50-00-6",
    ),
    effective=date(2023, 12, 28),
    relevant_date=RelevantDate.APPLICATION_DATE,
    reasons={PENALTY: "Assets were transferred for less than their value: a penalty period"},
)
def transfer_penalty(ctx: RuleContext, facts: TransferFacts) -> Criterion:
    """No penalty for transfers of assets

    Long-term services and supports are not paid for a time when the applicant or their spouse
    gave away assets, or sold them for less than they were worth, in the five years before they
    applied or since. Transfers to a spouse, to a blind or disabled child, of the
    home to certain relatives, into certain trusts, for another purpose, or that were given back
    cause no penalty. The penalty is the value given away divided by the average cost of a
    nursing facility, in months and days, from the day the person would otherwise be eligible.
    """
    application = ctx.date(RelevantDate.APPLICATION_DATE)
    months = int(ctx.parameter("ltss.look_back_months").number())
    since = plus_months(application, -months)  # 6.5(B); see #222
    divisor = ctx.parameter("ltss.transfer_penalty_divisor")
    key = cost_key(facts.setting)
    monthly, daily = divisor.number(f"{key}_monthly"), divisor.number(f"{key}_daily")
    counted = [t for t in facts.transfers if t.transferred_on >= since and t.exemption is None]
    values = [
        ctx.input(f"transfer_{n}_uncompensated", uncompensated(t), t.source)
        for n, t in enumerate(sorted(counted, key=lambda t: t.transferred_on), 1)
    ]
    said = [
        ctx.is_true(
            ctx.input(
                f"transfer_{n}_exempt",
                True,
                t.source,
                verification=t.exemption_verification,
                verify=True,
            ),
            label="A reason why a transfer causes no penalty",
        )
        for n, t in enumerate(_exempt_unproved(facts.transfers, since), 1)
    ]
    total = ctx.derive("uncompensated_value", lambda *v: sum(v, ZERO), *values)
    hardship = ctx.input("undue_hardship", facts.undue_hardship, facts.source)
    penalty_value = ctx.derive(
        "penalty_value", lambda v, waived: ZERO if waived else v, total, hardship
    )
    none = ctx.compare(
        penalty_value,
        "<",
        daily,
        label="Uncompensated value less than a day's cost of care",
        reason_fail=PENALTY,
    )
    if penalty_value.value < daily:
        return ctx.all_of("Transfers of assets", none, *said)
    whole = ctx.derive(
        "penalty_months", lambda v: int((v / monthly).to_integral_value(ROUND_FLOOR)), penalty_value
    )
    days = ctx.derive(
        "penalty_days",
        lambda v, m: int(((v - m * monthly) / daily).to_integral_value(ROUND_FLOOR)),
        penalty_value,
        whole,
    )
    first_month = min(t.transferred_on for t in counted).replace(day=1)
    eligible = ctx.input("otherwise_eligible_from", facts.otherwise_eligible_from, facts.source)
    earlier = facts.earlier_penalty_end
    start = ctx.derive(
        "penalty_start", lambda d: max(d, first_month, earlier or first_month), eligible
    )
    full_end = ctx.derive(
        "full_penalty_end",
        lambda s, m, d: plus_months(s, m) + timedelta(days=d),
        start,
        whole,
        days,
    )
    period = [whole, days, start]
    if facts.spouse_eligible_from is None:
        end = ctx.derive("penalty_end", lambda e: e, full_end)
    else:
        spouse = ctx.input("spouse_eligible_from", facts.spouse_eligible_from, facts.source)
        end = ctx.derive(
            "penalty_end",
            lambda s, e, shared: min(e, max(s + timedelta(days=(e - s).days // 2), shared)),
            start,
            full_end,
            spouse,
        )
        period.append(full_end)
    penalty = ctx.establish("Penalty period", *period, end)
    return ctx.all_of("Transfers of assets", none, penalty, *said)
