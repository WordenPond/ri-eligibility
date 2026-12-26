"""Whether the time limits in the law were kept (#333): docs/architecture/reports.md.

Every measure is a list of obligations: something that had to be done by a day, and the day it was
done, if it was. An obligation is counted in the period its last day falls in. The limits are the
dated, cited figures in ``api/params/`` that the rest of the system uses; none is set here.

These are the project's own measures, for supervisors. The federal forms count other things, in
their own modules.
"""

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.hearings import HearingOutcome
from app.notices.snap_expiration import window
from app.params import ParameterError, ParameterSet
from app.reports import limits
from app.reports.figures import header, share
from app.reports.records import KINDS, Decision, Delay, Due, Filed, Late, Records, day_of
from app.rules.programs.abd.ead import AGE
from app.schemas.notice import EXPIRATION, MISSED_INTERVIEW
from app.schemas.reports import ComplianceOut, MeasureOut, ReportedProgram
from app.services.parameters import parameter_set
from app.services.snap_clock import INTERVIEW
from app.services.ssi_applications import age_on

SNAP: tuple[ReportedProgram, ...] = ("snap",)
MEDICAID_KINDS = tuple(kind for kind in KINDS if kind != "snap")
# Those Rhode Island sets its own limits for: its table names no Medicare Savings Program.
STATE_KINDS: tuple[ReportedProgram, ...] = ("magi", "ead", "ltss")
# No limit here is longer, so one that isn't on record still can't end later than this.
LONGEST = timedelta(days=90)
ENGAGEMENT = "magi.community_engagement."  # figures only MAGI is measured against
RENEWAL_NOTICE: dict[ReportedProgram, str] = {
    "magi": "magi.renewal.notice_days",
    "ead": "abd.renewal_notice_days",
    "ltss": "ltss.renewal_notice_days",
    "msp": "msp.renewal_notice_days",
}

NO_LIMIT, OWN_DELAY, ENTITLED = "limit_not_known", "own_delay", "only_approved"
TO_NOTICE, GIVEN_ONLY, FORMS = "until_told", "only_given", "only_forms"
ONCE_COMPLETE = "once_complete"
OWN_INTERVIEW, NO_DAYS, SHORT = "own_interview_delay", "no_number_of_days", "short_periods"
SNAP_HEARING, MEDICAID_HEARING = "snap_hearing_delay", "medicaid_hearing_delay"
TEXTS = {
    NO_LIMIT: "The limit for something that could be due in the period is not on record for its "
    "day, nobody has reviewed it, or a birth date that decides which limit applies is missing.",
    OWN_DELAY: "A delay of the household's own is excused until 60 days from filing, or 30 days "
    "after the period it recertifies, and while what it was asked for had still not come by then. "
    "Whose delay it was is worked out at each decision, so an application not looked at again "
    "since its time was up counts as not done.",
    OWN_INTERVIEW: "Applications with an interview on record, held or missed. One with none is not "
    "known to have been scheduled. An interview the household missed, was told of and did not make "
    "up is its own delay, excused until 60 days from filing, and while it was still not held.",
    ENTITLED: "Applications approved with expedited service. One not decided yet, or denied, is "
    "not known to be entitled to it.",
    TO_NOTICE: "Each person applying, until their notice was given. 90 days for someone under 65 "
    "who applies for EAD or LTSS, 45 for anyone else. Extended by the days of each delay recorded "
    "for a reason in 42 CFR 435.912(e)(1) or (2), and by the days to answer a notice of "
    "noncompliance with community engagement ((e)(3)). An application with no decision counts "
    "once, for its applicant.",
    ONCE_COMPLETE: "Each person applying, from the day the application was complete until their "
    "notice was given. MAGI: complete when filed, whatever proof is still owed. EAD and LTSS: once "
    "everything recorded as asked for had come, or when filed if nothing was. One that still waits "
    "for something is in not_complete, never in time. asked_late counts those first asked for "
    "something when the time was up already. Delays are excused as for the federal limit, but for "
    "days before the application was complete. No limit of the State's names the Medicare Savings "
    "Programs.",
    GIVEN_ONLY: "Notices given of a reduction or an end, with every copy due to a representative "
    "that was given. A decision whose notice was not given yet changes nothing; it is on the task "
    "list.",
    FORMS: "Renewals that needed a form or were not decided by the day it was due. One decided on "
    "what was on record needs none.",
    NO_DAYS: "The rule requires this notice but sets no number of days for it.",
    SHORT: "A household certified for one or two months is told with its approval, so it is not "
    "counted.",
    SNAP_HEARING: "Withdrawn requests don't count. Extended by the days of a postponement the "
    "household asked for, 30 at most (7 CFR 273.15(c)(4)).",
    MEDICAID_HEARING: "Withdrawn requests don't count. 90 days, or 7 working days when expedited; "
    "federal holidays are not modeled. Extended by the days of each delay recorded for a reason in "
    "42 CFR 431.244(f)(4).",
}


@dataclass(frozen=True)
class Obligation:
    """``due_on``: the last day in time; None when its limit isn't known, and then it could be any
    day in ``between``. ``excused_to``: the last day the law allows for a delay it excuses.
    ``complete``: False while the time to do it hasn't begun, and then ``due_on`` is when it would
    end otherwise. ``asked_late``: it began again after it was up."""

    kind: ReportedProgram
    due_on: date | None
    done_on: date | None
    between: tuple[date, date]
    excused_to: date | None = None
    complete: bool = True
    asked_late: bool = False


@dataclass(frozen=True)
class Measure:
    id: str
    title: str
    kinds: tuple[ReportedProgram, ...]
    source: str
    parameters: tuple[str, ...]
    find: Callable[[Records, ParameterSet], Iterable[Obligation]]
    note: str
    limited: bool = True  # False: the rule sets no number of days
    from_complete: bool = False  # True: the time runs from a complete application


def compliance(session: Session, since: date, until: date, as_of: datetime) -> ComplianceOut:
    records = Records(session, as_of)
    params = parameter_set(session, allow_drafts=get_settings().demo_mode)
    out = []
    for measure in MEASURES:
        found = list(measure.find(records, params))
        for kind in measure.kinds:
            ours = [o for o in found if o.kind == kind]
            out.append(_measured(measure, kind, ours, since, until, day_of(as_of)))
    used = {key for m in out for key in (m.blank, m.note) if key is not None}
    return ComplianceOut(
        **header("compliance", records, since, until),
        measures=out,
        explanations={key: TEXTS[key] for key in sorted(used)},
    )


def _measured(
    measure: Measure,
    kind: ReportedProgram,
    found: list[Obligation],
    since: date,
    until: date,
    today: date,
) -> MeasureOut:
    said = {
        "measure": measure.id,
        "title": measure.title,
        "program": kind,
        "source": measure.source,
        "parameters": [
            p
            for p in measure.parameters
            if (p not in RENEWAL_NOTICE.values() or p == RENEWAL_NOTICE.get(kind))
            and (kind == "magi" or not p.startswith(ENGAGEMENT))
        ],
        "note": measure.note,
    }
    unknown = dict.fromkeys(
        ("due", "in_time", "excused", "late", "not_done", "in_time_rate", "longest_late_days")
    )
    if any(o.due_on is None and o.between[0] <= until and o.between[1] >= since for o in found):
        return MeasureOut(**said, **unknown, blank=NO_LIMIT)
    ours = [
        (o, o.due_on)
        for o in found
        if o.due_on is not None
        and since <= o.due_on <= until
        # Something still open on its last day can yet be done in time.
        and (o.done_on is not None or o.due_on < today)
    ]
    due = [(by, o.done_on, max(by, o.excused_to or by)) for o, by in ours if o.complete]
    open_still = sum(on is None for _, on, _ in due)
    if not measure.limited:
        return MeasureOut(**said, **unknown | {"due": len(due), "not_done": open_still})
    in_time = sum(on is not None and on <= by for by, on, _ in due)
    # Past its last day, done or not, and still within what the law allows for the delay.
    excused = sum((on is None or on > by) and (on or today) <= last for by, on, last in due)
    late = [(on - last).days for _, on, last in due if on is not None and on > last]
    return MeasureOut(
        **said,
        due=len(due),
        in_time=in_time,
        excused=excused,
        late=len(late),
        not_done=len(due) - in_time - excused - len(late),
        in_time_rate=share(in_time, len(due) - excused),
        longest_late_days=max(late, default=None),
        not_complete=sum(not o.complete for o, _ in ours) if measure.from_complete else None,
        asked_late=sum(o.asked_late for o, _ in ours) if measure.from_complete else None,
    )


def _by[**P](limit: Callable[P, date], *args: P.args, **kwargs: P.kwargs) -> date | None:
    try:
        return limit(*args, **kwargs)
    except ParameterError:
        return None


def _after(
    kind: ReportedProgram,
    start: date,
    due_on: date | None,
    done_on: date | None,
    extend: Callable[[date], date] | None = None,
) -> Obligation:
    """Something to be done within a number of days after ``start``, or by the day ``extend``
    makes of the last one, when a delay is excused. If that isn't known, neither is the limit."""
    between = (start, start + LONGEST)
    if due_on is None or extend is None:
        return Obligation(kind, due_on, done_on, between)
    last = _by(extend, due_on)
    return Obligation(kind, due_on if last else None, done_on, between, last)


def _before(
    kind: ReportedProgram, event: date, due_on: date | None, done_on: date | None
) -> Obligation:
    """Something to be done a number of days before ``event``."""
    return Obligation(kind, due_on, done_on, (event - LONGEST, event))


# -- SNAP applications ----------------------------------------------------------------------------


def _snap(records: Records) -> list[tuple[Filed, date | None, date | None, tuple[Late, ...]]]:
    """Each SNAP application, the day it was first approved or denied, the last day of the
    period it recertifies, if any decision on it, final or not, says that it does, and what the
    household was late with."""
    decided = {d.application.id: d.decided_on for d in records.at_application}
    renews = {d.application.id: d.recertifies for d in records.decisions if d.recertifies}
    late = _late(records)
    return [
        (a, decided.get(a.id), renews.get(a.id), late.get(a.id, ()))
        for a in records.applications.values()
        if a.kind == "snap"
    ]


def _late(records: Records) -> dict[uuid.UUID, tuple[Late, ...]]:
    """What each SNAP household was late with, by application, as the decision on it found, or
    the latest one while there is none (docs/architecture/snap-clock.md)."""
    said = {d.application.id: d.late for d in records.decisions if d.application.kind == "snap"}
    return said | {
        d.application.id: d.late for d in records.at_application if d.application.kind == "snap"
    }


def _own(
    params: ParameterSet, filed: date, renews: date | None, late: Iterable[Late]
) -> Callable[[date], date]:
    """The last day once the household's own delay is excused: the end of the time it has to do
    what it was asked, or no day yet for what had not come by then (7 CFR 273.2(h)(2)(i),
    (h)(4)(iii); 273.14(e)(2)). What came by the last day in time delayed nothing."""

    def extend(due: date) -> date:
        came = [n.given_on for n in late if n.given_on is None or n.given_on > due]
        if not came:
            return due
        last = limits.snap_own_delay(params, filed, renews)
        return date.max if any(on is None or on > last for on in came) else last

    return extend


def _initial(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    for a, decided, renews, late in _snap(records):
        if renews is None:
            by = _by(limits.snap_decision, params, a.filed_on)
            yield _after("snap", a.filed_on, by, decided, _own(params, a.filed_on, None, late))


def _recertified(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    for a, decided, renews, late in _snap(records):
        if renews is not None:
            by = _by(limits.snap_recertification, params, a.filed_on, renews)
            yield _after("snap", a.filed_on, by, decided, _own(params, a.filed_on, renews, late))


def _expedited(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    approved = [
        d
        for d in records.at_application
        if d.application.kind == "snap" and d.passed and d.recertifies is None
    ]
    found = records.concluded(approved)
    for d in approved:
        if found[d.id].get("expedited") is True:
            by = _by(limits.snap_expedited, params, d.application.filed_on)
            yield _after("snap", d.application.filed_on, by, d.decided_on)


def _interviewed(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    late = _late(records)
    for application, said in records.interviews.items():
        a = records.applications[application]
        held = [on for on, outcome in said if outcome == "held"]
        by = _by(limits.snap_decision, params, a.filed_on)
        missed = [n for n in late.get(application, ()) if n.fact == INTERVIEW]
        extend = _own(params, a.filed_on, None, missed)
        yield _after("snap", a.filed_on, by, min(held, default=None), extend)


def _told_of_missing(records: Records, _: ParameterSet) -> Iterable[Obligation]:
    """Counted on the day of the interview missed, which is no limit."""
    given = _given(records, MISSED_INTERVIEW)
    for application, said in records.interviews.items():
        for missed in (on for on, outcome in said if outcome == "missed"):
            told = [on for on in given[application] if on >= missed]
            yield Obligation("snap", missed, min(told, default=None), (missed, missed))


def _told_of_expiration(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    """7 CFR 273.14(b)(1)(i): in its window. One given before the window is not in time, and
    doesn't count as given."""
    periods = [d for d in records.dues if d.kind == "snap"]
    real = {d.id: d for d in records.decisions}
    found = records.concluded(real[d.granted] for d in periods)
    given = _given(records, EXPIRATION)
    for due in periods:
        said = found[due.granted]
        if int(said.get("certification_months") or 0) in (1, 2):
            continue
        esap = said.get("certification_type") == "esap"
        try:
            first, last = window(params, due.last_day, due.last_day, esap=esap)
        except ParameterError:
            yield Obligation("snap", None, None, (due.last_day - LONGEST, due.last_day))
            continue
        told = [on for on in given[real[due.granted].application.id] if first <= on <= due.last_day]
        yield Obligation("snap", last, min(told, default=None), (first, last))


def _given(records: Records, kind: str) -> dict[uuid.UUID, list[date]]:
    """The days a notice of ``kind`` was given, by application."""
    found: dict[uuid.UUID, list[date]] = defaultdict(list)
    for n in records.deliveries:
        if n.kind == kind:
            found[n.decision.application.id].append(n.given_on)
    return found


# -- Medicaid -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Applicant:
    """Someone who applied for Medicaid. ``told``: the day they were given the notice of the
    decision. ``disability``: whether they apply on that basis; None when their age isn't known."""

    application: Filed
    person: uuid.UUID
    told: date | None
    disability: bool | None


def _applicants(records: Records) -> Iterable[Applicant]:
    first = {(d.application.id, d.person): d for d in records.at_application}
    people: dict[Filed, set[uuid.UUID]] = {}
    for d in records.decisions:
        people.setdefault(d.application, set()).add(d.person)
    applications = [a for a in records.applications.values() if a.kind != "snap"]
    born = records.born({p for a in applications for p in people.get(a, {a.applicant})})
    for a in applications:
        for person in people.get(a, {a.applicant}):  # nobody decided yet: whoever applied
            decision = first.get((a.id, person))
            told = records.notices.get(decision.id) if decision else None
            disability: bool | None = False
            if a.kind in ("ead", "ltss"):
                # Someone under 65 can only be in these groups for a disability or blindness.
                disability = age_on(born[person], a.filed_on) < AGE if person in born else None
            yield Applicant(a, person, told, disability)


def _excuses(records: Records, params: ParameterSet, who: Applicant) -> list[Delay]:
    """The delays 42 CFR 435.912(e) excuses. It excuses them from the standards the State sets
    under (b) too, not only from the federal most."""
    delays = records.delays(who.application.id, who.person)
    given = records.noncompliance.get((who.application.id, who.person))
    if given is not None:
        delays.append(limits.noncompliance(params, given))
    return delays


def _medicaid_told(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    """42 CFR 435.912(c)(1): from the application to the day the applicant is notified."""
    for who in _applicants(records):
        a = who.application
        if who.disability is None:
            yield Obligation(a.kind, None, who.told, (a.filed_on, a.filed_on + LONGEST))
            continue
        by = _by(limits.medicaid_application, params, a.filed_on, who.disability)

        def extend(due: date, who: Applicant = who) -> date:
            return limits.excused(due, _excuses(records, params, who))

        yield _after(a.kind, a.filed_on, by, who.told, extend)


def _told_once_complete(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    """Rhode Island's own limits, from the day the application was complete (#366)."""
    for who in _applicants(records):
        a = who.application
        if a.kind not in STATE_KINDS:
            continue
        group: str | None = a.kind
        if a.kind == "ead":
            group = {True: "disability", False: "elder", None: None}[who.disability]
        days = _days(params, a.filed_on, group) if group else None
        asked = records.asked(a.id, who.person)
        found = limits.completed(a.filed_on, asked, days or LONGEST.days, who.told)
        if days is None:
            yield Obligation(a.kind, None, who.told, (a.filed_on, found.since + LONGEST))
            continue

        def extend(due: date, who: Applicant = who, since: date = found.since) -> date:
            left = limits.since_complete(_excuses(records, params, who), since)
            return limits.excused(due, left)

        said = _after(a.kind, found.since, found.since + timedelta(days=days), who.told, extend)
        yield replace(said, complete=not found.open, asked_late=found.asked_late)


def _days(params: ParameterSet, filed: date, group: str) -> int | None:
    try:
        return limits.state_application_days(params, filed, group)
    except ParameterError:
        return None


def _forms(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    for due in records.dues:
        if due.kind == "snap":
            continue
        given = min(records.forms(due), default=None)
        if given is None and due.decision is not None:
            continue  # decided on what was on record
        yield _before(due.kind, due.month, _by(_form_by, params, due), given)


def _form_by(params: ParameterSet, due: Due) -> date:
    return due.month - timedelta(
        days=int(params.get(RENEWAL_NOTICE[due.kind], due.last_day).number())
    )


# -- every program --------------------------------------------------------------------------------


def _warned(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    """The notice of a reduction or an end, given to the household and each representative it was
    copied to: the last of them to get it (42 CFR 435.923(b)(3))."""
    told: dict[uuid.UUID, dict[uuid.UUID | None, date]] = {}
    about: dict[uuid.UUID, tuple[Decision, date]] = {}
    for n in records.deliveries:
        if n.kind in ("reduction", "termination") and n.effective_on is not None:
            told.setdefault(n.decision.id, {}).setdefault(n.representative, n.given_on)
            about[n.decision.id] = (n.decision, n.effective_on)
    for key, (decision, effective) in about.items():
        by = _by(limits.adverse_notice, params, decision, effective)
        yield _before(decision.application.kind, effective, by, max(told[key].values()))


def _heard(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    for h in records.hearings:
        if h.outcome is HearingOutcome.WITHDRAWN:
            continue
        if h.kind == "snap":
            by = _by(limits.snap_hearing, params, h.requested_on)
            extended = _by(limits.snap_postponed, params, h.requested_on, h.delays)
        else:
            by = _by(limits.medicaid_hearing, params, h.requested_on, h.expedited)
            extended = limits.excused(by, h.delays) if by else None
        between = (h.requested_on, h.requested_on + LONGEST)
        yield Obligation(h.kind, by if extended else None, h.decided_on, between, extended)


MEASURES = (
    Measure(
        "snap_application",
        "Initial applications decided within 30 days",
        SNAP,
        "7 CFR 273.2(g)(1), (3); 218-RICR-20-00-1 section 1.3.1(C)",
        ("snap.application.days",),
        _initial,
        OWN_DELAY,
    ),
    Measure(
        "snap_expedited",
        "Expedited applications approved within 7 days",
        SNAP,
        "7 CFR 273.2(i)(3)(i); 218-RICR-20-00-1 section 1.3.9(B)(2)",
        ("snap.expedited.days",),
        _expedited,
        ENTITLED,
    ),
    Measure(
        "snap_recertification",
        "Recertifications decided before the period ends, or within 30 days",
        SNAP,
        "7 CFR 273.14(c)(2), (d)(2), (e)(1); 218-RICR-20-00-1 section 1.7(A)(3)(c)",
        (
            "snap.certification.deadlines",
            "snap.application.days",
            "snap.certification.complete_within_days",
        ),
        _recertified,
        OWN_DELAY,
    ),
    Measure(
        "snap_interview",
        "Interviews held in time to decide within 30 days",
        SNAP,
        "7 CFR 273.2(e)(3)",
        ("snap.application.days",),
        _interviewed,
        OWN_INTERVIEW,
    ),
    Measure(
        "snap_missed_interview_notice",
        "Notices of a missed interview given",
        SNAP,
        "7 CFR 273.2(e)(3); 218-RICR-20-00-1 section 1.3.4(A)(1)",
        (),
        _told_of_missing,
        NO_DAYS,
        limited=False,
    ),
    Measure(
        "snap_expiration_notice",
        "Notices of expiration given before the last month of the period",
        SNAP,
        "7 CFR 273.14(b)(1)(i); 218-RICR-20-00-1 sections 1.7(C), 1.24.9(A)",
        ("snap.certification.expiration_notice", "snap.certification.esap_expiration_notice"),
        _told_of_expiration,
        SHORT,
    ),
    Measure(
        "medicaid_application",
        "Applicants told of the decision within 45 or 90 days",
        MEDICAID_KINDS,
        "42 CFR 435.912(c)(1), (c)(3)",
        (
            "medicaid.application_days",
            "magi.community_engagement.notice_receipt_days",
            "magi.community_engagement.noncompliance_days",
        ),
        _medicaid_told,
        TO_NOTICE,
    ),
    Measure(
        "medicaid_complete_application",
        "Applicants told of the decision within the State's 30 or 90 days of a complete "
        "application",
        STATE_KINDS,
        "210-RICR-30-00-3 sections 3.1.5(A)(2)(b), 3.1.8(B) (MAGI); 210-RICR-40-00-2 section "
        "2.6(A)(5), (9)",
        (
            "medicaid.state_application_days",
            "magi.community_engagement.notice_receipt_days",
            "magi.community_engagement.noncompliance_days",
        ),
        _told_once_complete,
        ONCE_COMPLETE,
        from_complete=True,
    ),
    Measure(
        "medicaid_renewal_form",
        "Renewal forms given in time before the renewal",
        MEDICAID_KINDS,
        "210-RICR-30-00-3 section 3.2 (MAGI); 210-RICR-40-00-2 sections 2.8.2.3, 2.9",
        tuple(RENEWAL_NOTICE.values()),
        _forms,
        FORMS,
    ),
    Measure(
        "snap_adverse_action",
        "Notices of a reduction or an end given in advance",
        SNAP,
        "7 CFR 273.13(a)(1); 218-RICR-20-00-1 section 1.14(B)(3)",
        ("snap.adverse_action.days",),
        _warned,
        GIVEN_ONLY,
    ),
    Measure(
        "medicaid_adverse_action",
        "Notices of a reduction or an end given in advance",
        MEDICAID_KINDS,
        "42 CFR 431.211; 210-RICR-10-05-2 section 2.2.2(C)",
        ("medicaid.adverse_action_days",),
        _warned,
        GIVEN_ONLY,
    ),
    Measure(
        "snap_hearing",
        "Fair hearings decided within 60 days",
        SNAP,
        "7 CFR 273.15(c)(1); 218-RICR-20-00-1 section 1.23(D)(3)",
        ("snap.hearing.days", "snap.hearing.postponement_days"),
        _heard,
        SNAP_HEARING,
    ),
    Measure(
        "medicaid_hearing",
        "Fair hearings decided within 90 days, or 7 working days",
        MEDICAID_KINDS,
        "42 CFR 431.244(f)(1)(ii), (f)(3)(i)",
        ("medicaid.hearing_decision_days",),
        _heard,
        MEDICAID_HEARING,
    ),
)
