"""The day by which the law says something has to be done, from the dated figures in
``api/params/`` (#332, #333). Each raises ``ParameterError`` when its figure is not on record for
the day, or nobody has reviewed it.

A deadline the law excuses is extended by the days of the delay, one for each (#367). For a SNAP
hearing the law says so (7 CFR 273.15(c)(4)). For Medicaid it allows an exception "when the agency
cannot reach a decision because" of the delay (42 CFR 435.912(e)(1), 431.244(f)(4)(i)(A)), which is
read as no longer than it lasted. A delay the household caused in a SNAP application gives until
the end of the second 30 days (273.2(h)(2)(i))."""

from collections.abc import Iterable
from datetime import date, timedelta

from app.params import ParameterSet
from app.reports.records import Decision, Delay
from app.services.hearings import business_days_after


def excused(due: date, delays: Iterable[Delay]) -> date:
    """The last day in time once ``due`` is extended by the days of ``delays``, each day once.
    One that begins after the time is up excuses nothing; one that goes on has no end yet."""
    counted_to = date.min
    for delay in sorted(delays, key=lambda s: s.began):
        if delay.began > due:
            break
        if delay.ended is None:
            return date.max
        due += max(delay.ended - max(delay.began, counted_to), timedelta())
        counted_to = max(counted_to, delay.ended)
    return due


def snap_own_delay(params: ParameterSet, filed: date, renews: date | None) -> date:
    """The end of the time a household whose own delay it was has to do what it was asked: 60 days
    from filing (7 CFR 273.2(h)(2)(i)), or, when it recertifies a period that ended on
    ``renews``, 30 days after that (273.14(e)(2))."""
    if renews is not None:
        days = params.get("snap.certification.complete_within_days", renews).number()
        return renews + timedelta(days=int(days))
    days = params.get("snap.application.days", filed).number("deny_after")
    return filed + timedelta(days=int(days))


def snap_postponed(params: ParameterSet, requested: date, delays: Iterable[Delay]) -> date:
    """The time limit for a hearing, extended by as many days as the household had it postponed,
    and no more than the most it may (7 CFR 273.15(c)(4))."""
    due = snap_hearing(params, requested)
    found = list(delays)
    if not found:
        return due
    most = params.get("snap.hearing.postponement_days", requested).number()
    return min(excused(due, found), due + timedelta(days=int(most)))


def noncompliance(params: ParameterSet, given: date) -> Delay:
    """The days someone has to answer a notice of noncompliance with community engagement, from
    the day it was given, which excuse a decision on an application (42 CFR 435.912(e)(3))."""
    days = (
        params.get(f"magi.community_engagement.{figure}", given).number()
        for figure in ("notice_receipt_days", "noncompliance_days")
    )
    return Delay(None, given, given + timedelta(days=int(sum(days))))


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
