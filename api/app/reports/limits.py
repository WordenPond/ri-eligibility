"""The day by which the law says something has to be done, from the dated figures in
``api/params/`` (#332, #333). Each raises ``ParameterError`` when its figure is not on record for
the day, or nobody has reviewed it."""

from datetime import date, timedelta

from app.params import ParameterSet
from app.reports.records import Decision
from app.services.hearings import business_days_after


def snap_decision(params: ParameterSet, filed: date) -> date:
    """30 days from filing (7 CFR 273.2(g)(1), (3))."""
    days = params.get("snap.application.days", filed).number("decide_within")
    return filed + timedelta(days=int(days))


def snap_expedited(params: ParameterSet, filed: date) -> date:
    """The seventh calendar day after filing (7 CFR 273.2(i)(3)(i))."""
    return filed + timedelta(days=int(params.get("snap.expedited.days", filed).number()))


def snap_recertification(params: ParameterSet, filed: date, end: date) -> date:
    """The end of the certification period, for a household that applied by the 15th of its last
    month (7 CFR 273.14(c)(2), (d)(2)); 30 days from filing for one that applied later in it
    (273.14(e)(1))."""
    by = int(params.get("snap.certification.deadlines", filed).number("apply_again_by_day"))
    return end if filed <= end.replace(day=by) else snap_decision(params, filed)


def snap_hearing(params: ParameterSet, requested: date) -> date:
    """60 days from the request (7 CFR 273.15(c)(1))."""
    days = params.get("snap.hearing.days", requested).number("decision_within")
    return requested + timedelta(days=int(days))


def medicaid_hearing(params: ParameterSet, requested: date, expedited: bool) -> date:
    """90 days from the request, or 7 working days for an expedited one (42 CFR 431.244(f)(1)(ii),
    (f)(3)(i)). Federal holidays are not modeled, so an expedited one can look late too soon."""
    limits = params.get("medicaid.hearing_decision_days", requested)
    if expedited:
        return business_days_after(requested, int(limits.number("expedited")))
    return requested + timedelta(days=int(limits.number("ordinary")))


def medicaid_application(params: ParameterSet, filed: date, disability: bool) -> date:
    """45 days from filing, or 90 on the basis of disability (42 CFR 435.912(c)(3))."""
    limits = params.get("medicaid.application_days", filed)
    return filed + timedelta(days=int(limits.number("disability" if disability else "other")))


def adverse_notice(params: ParameterSet, decision: Decision, effective: date) -> date:
    """The last day to give the notice of a decision that takes benefits away on ``effective``
    (7 CFR 273.13(a)(1); 42 CFR 431.211)."""
    if decision.application.kind == "snap":
        days = params.get("snap.adverse_action.days", decision.decided_on).number("notice")
    else:
        days = params.get("medicaid.adverse_action_days", decision.decided_on).number()
    return effective - timedelta(days=int(days))
