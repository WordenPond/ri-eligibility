"""How long an eligibility period lasts, for the SSI-method programs decided from an application
(#231): MSP, Medicaid for elders and adults with disabilities, and long-term services and
supports.

A month before the month of application is a period of its own, one month long (42 CFR
435.915(a); 210-RICR-40-05-3). From the month of application on, a period lasts until its renewal
is due, counted from its first month, the month decided. The regulations say how often eligibility
is renewed but not from when (210-RICR-40-00-2 section 2.9.2(A)(1), 50-00-4 section 4.11(A)).
Counting from the first month of eligibility gives the person the whole period.
"""

from datetime import date

from app.rules import InputUse, RelevantDate, RuleContext
from app.rules.programs.snap.certification import add_months

PERIOD_END = "period_end"


def period_end(
    ctx: RuleContext, renewal: str, *, filed: date | None = None, until: date | None = None
) -> InputUse:
    """The first day after the eligibility period that a pass for the month would begin, from
    the parameter ``renewal``. ``filed``: when the application counts as filed, if not the
    application date. ``until``: a day the period can't run past, such as the end of QI's
    calendar year."""
    month = ctx.date(RelevantDate.BENEFIT_MONTH)
    if month < (filed or ctx.on).replace(day=1):
        return ctx.input(PERIOD_END, add_months(month, 1), "derived")
    months = int(ctx.parameter(renewal).number())
    end = add_months(month, months)
    if until is not None:
        end = min(end, until)
    return ctx.input(PERIOD_END, end, "derived")
