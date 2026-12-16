"""Income as an application reports it, made a month's income by the SSI method (#231).

The SSI method counts income in the month it is received (20 CFR 416.1111(a), 416.1123(a)).
Evidence keeps an amount and how often it comes, not the pay dates, so a month is taken to have
the fewest payments it can (``abd.income.paydays``): four weekly, two biweekly. That favors the
applicant (#233). Payments that come less often than monthly are spread over the months between
them. Cents are rounded down. Business expenses are taken off self-employment income.

Income that can't be turned into a month's income this way is refused, not guessed at: pay by
the day, a one-time payment, a lump sum, rent received (its expenses aren't on record) and foster
care payments (#231).
"""

from decimal import ROUND_FLOOR, Decimal

from app.models.financial import Frequency, IncomeType
from app.params import ParameterValue
from app.rules import InputUse, RuleContext
from app.rules.programs.abd.income import SsiIncomeItem
from app.rules.programs.magi.household import Ref
from app.rules.programs.magi.income import IncomeKind
from app.rules.programs.snap.reported import ReportedIncome

CENT = Decimal("0.01")
KINDS = {
    IncomeType.WAGES: IncomeKind.WAGES,
    IncomeType.TIPS: IncomeKind.TIPS,
    IncomeType.SELF_EMPLOYMENT: IncomeKind.SELF_EMPLOYMENT_NET,
    IncomeType.SOCIAL_SECURITY: IncomeKind.SOCIAL_SECURITY,
    IncomeType.SSI: IncomeKind.SSI,
    IncomeType.UNEMPLOYMENT: IncomeKind.UNEMPLOYMENT,
    IncomeType.WORKERS_COMPENSATION: IncomeKind.WORKERS_COMPENSATION,
    IncomeType.PENSION: IncomeKind.PENSION_TAXABLE,
    IncomeType.RETIREMENT_DISTRIBUTION: IncomeKind.RETIREMENT_DISTRIBUTION_TAXABLE,
    IncomeType.VETERANS_BENEFITS: IncomeKind.VETERANS_BENEFITS,
    IncomeType.CHILD_SUPPORT_RECEIVED: IncomeKind.CHILD_SUPPORT_RECEIVED,
    # The SSI method counts alimony the same whenever the divorce was (416.1121(b)).
    IncomeType.ALIMONY_RECEIVED: IncomeKind.ALIMONY_POST_2018,
    IncomeType.INTEREST: IncomeKind.INTEREST,
    IncomeType.DIVIDENDS: IncomeKind.DIVIDENDS,
    IncomeType.CAPITAL_GAINS: IncomeKind.CAPITAL_GAINS,
    IncomeType.TANF: IncomeKind.TANF,
    IncomeType.IN_KIND: IncomeKind.IN_KIND,
    # Whether it is based on need decides how it counts, so the decision asks.
    IncomeType.OTHER: IncomeKind.OTHER_UNTAXED,
}
NOT_TAKEN = {
    IncomeType.RENTAL: "rent received, whose expenses aren't on record",
    IncomeType.LUMP_SUM: "a lump sum, which counts in the month it is received",
    IncomeType.FOSTER_CARE: "a foster care payment",
}
SPREAD = (Frequency.QUARTERLY, Frequency.SEMIANNUALLY, Frequency.ANNUALLY)


def monthly(item: ReportedIncome, paydays: ParameterValue) -> Decimal:
    """A month's income from one reported stream (``abd.income.paydays``), cents rounded down."""
    amount = item.amount - (item.business_expenses or Decimal(0))
    if item.frequency is Frequency.HOURLY:
        assert item.hours_per_week is not None  # noqa: S101 (validated)
        month = amount * item.hours_per_week * paydays.number("weekly")
    elif item.frequency in SPREAD:
        month = amount / paydays.number(item.frequency.value)
    else:
        month = amount * paydays.number(item.frequency.value)
    return max(month, Decimal(0)).quantize(CENT, rounding=ROUND_FLOOR)


def income_problem(income: list[ReportedIncome], everyone: set[Ref]) -> str | None:
    """Why this income can't be made a month's income, if it can't."""
    for item in income:
        if item.person not in everyone:
            return "income of someone neither applying nor the spouse at home"
        if item.type in NOT_TAKEN:
            return f"not taken yet: {NOT_TAKEN[item.type]}"
        if item.frequency in (Frequency.DAILY, Frequency.ONE_TIME):
            return "pay by the day or once can't be made a month's income yet"
        if (item.frequency is Frequency.HOURLY) != (item.hours_per_week is not None):
            return "hourly pay, and only that, has hours a week"
    return None


def month_income(
    ctx: RuleContext, income: list[ReportedIncome], prefix: str = "income"
) -> tuple[list[InputUse], list[SsiIncomeItem]]:
    """Each income as reported and as a month's income, in the trace (named from ``prefix``),
    and the month's income as the SSI income rules take it."""
    paydays = ctx.parameter("abd.income.paydays")
    used: list[InputUse] = []
    items = []
    for n, item in enumerate(income, 1):
        reported = ctx.input(
            f"{prefix}_{n}_{item.type.value}",
            item.amount,
            item.source,
            verification=item.verification,
            fact_id=item.fact_id,
        )
        month = ctx.derive(f"{prefix}_{n}_monthly", lambda _, i=item: monthly(i, paydays), reported)
        used.append(month)
        items.append(
            SsiIncomeItem(
                person=item.person,
                kind=KINDS[item.type],
                monthly_amount=month.value,
                source=item.source,
                verification=item.verification,
            )
        )
    return used, items


def receives_ssi(income: list[ReportedIncome], person: Ref) -> bool:
    """Whether SSI is reported for the person."""
    return any(i.person == person and i.type is IncomeType.SSI and i.amount for i in income)


def application_problem(
    applicant: Ref,
    applying: list[Ref],
    spouse_at_home: Ref | None,
    people: list[Ref],
    income: list[ReportedIncome],
) -> str | None:
    """Why the people of an application as reported don't fit together, if they don't: the
    applicant applies, a spouse whose income is deemed doesn't, and ``people`` are exactly those
    applying and that spouse."""
    if applicant not in applying:
        return "the applicant must be applying"
    if spouse_at_home is not None and (len(applying) > 1 or spouse_at_home in applying):
        return "a spouse whose income is deemed isn't applying"
    everyone = {*applying, *([spouse_at_home] if spouse_at_home else [])}
    if set(people) != everyone or len(people) != len(everyone):
        return "people are exactly those applying and the spouse at home"
    return income_problem(income, everyone)
