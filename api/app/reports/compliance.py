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
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.hearings import HearingOutcome
from app.notices.snap_expiration import window
from app.params import ParameterError, ParameterSet
from app.reports import limits
from app.reports.figures import header, share
from app.reports.records import KINDS, Decision, Due, Filed, Records, day_of
from app.rules.programs.abd.ead import AGE
from app.schemas.notice import EXPIRATION, MISSED_INTERVIEW
from app.schemas.reports import ComplianceOut, MeasureOut, ReportedProgram
from app.services.parameters import parameter_set
from app.services.ssi_applications import age_on

SNAP: tuple[ReportedProgram, ...] = ("snap",)
MEDICAID_KINDS = tuple(kind for kind in KINDS if kind != "snap")
# No limit here is longer, so one that isn't on record still can't end later than this.
LONGEST = timedelta(days=90)
RENEWAL_NOTICE: dict[ReportedProgram, str] = {
    "magi": "magi.renewal.notice_days",
    "ead": "abd.renewal_notice_days",
    "ltss": "ltss.renewal_notice_days",
    "msp": "msp.renewal_notice_days",
}

NO_LIMIT, OWN_DELAY, ENTITLED = "limit_not_known", "own_delay", "only_approved"
TO_NOTICE, GIVEN_ONLY, FORMS = "until_told", "only_given", "only_forms"
RECORDED, NO_DAYS, SHORT = "only_recorded", "no_number_of_days", "short_periods"
SNAP_HEARING, MEDICAID_HEARING = "snap_hearing_delay", "medicaid_hearing_delay"
TEXTS = {
    NO_LIMIT: "The limit for something that could be due in the period is not on record for its "
    "day, nobody has reviewed it, or a birth date that decides which limit applies is missing.",
    OWN_DELAY: "A delay of the household's own counts as late too.",
    ENTITLED: "Applications approved with expedited service. One not decided yet, or denied, is "
    "not known to be entitled to it.",
    TO_NOTICE: "Each person applying, until their notice was given. 90 days for someone under 65 "
    "who applies for EAD or LTSS, 45 for anyone else. The exceptions of 42 CFR 435.912(e), such as "
    "a delay of the person's own, are not recorded, so those count as late. An application with no "
    "decision counts once, for its applicant.",
    GIVEN_ONLY: "Notices given of a reduction or an end, with every copy due to a representative "
    "that was given. A decision whose notice was not given yet changes nothing; it is on the task "
    "list.",
    FORMS: "Renewals that needed a form or were not decided by the day it was due. One decided on "
    "what was on record needs none.",
    RECORDED: "Applications with an interview on record, held or missed. One with none is not "
    "known to have been scheduled.",
    NO_DAYS: "The rule requires this notice but sets no number of days for it.",
    SHORT: "A household certified for one or two months is told with its approval, so it is not "
    "counted.",
    SNAP_HEARING: "Withdrawn requests don't count. A postponement the household asked for extends "
    "the limit (7 CFR 273.15(c)(4)), but who asked is not recorded, so it counts as late.",
    MEDICAID_HEARING: "Withdrawn requests don't count. 90 days, or 7 working days when expedited; "
    "federal holidays are not modeled. A delay the person asked for (42 CFR 431.244(f)(4)) is not "
    "recorded, so it counts as late.",
}


@dataclass(frozen=True)
class Obligation:
    """``due_on``: the last day in time; None when its limit isn't known, and then it could be any
    day in ``between``."""

    kind: ReportedProgram
    due_on: date | None
    done_on: date | None
    between: tuple[date, date]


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
            if p not in RENEWAL_NOTICE.values() or p == RENEWAL_NOTICE.get(kind)
        ],
        "note": measure.note,
    }
    unknown = dict.fromkeys(
        ("due", "in_time", "late", "not_done", "in_time_rate", "longest_late_days")
    )
    if any(o.due_on is None and o.between[0] <= until and o.between[1] >= since for o in found):
        return MeasureOut(**said, **unknown, blank=NO_LIMIT)
    due = [
        (o.due_on, o.done_on)
        for o in found
        if o.due_on is not None
        and since <= o.due_on <= until
        # Something still open on its last day can yet be done in time.
        and (o.done_on is not None or o.due_on < today)
    ]
    done = [(by, on) for by, on in due if on is not None]
    if not measure.limited:
        return MeasureOut(**said, **unknown | {"due": len(due), "not_done": len(due) - len(done)})
    late = [(on - by).days for by, on in done if on > by]
    return MeasureOut(
        **said,
        due=len(due),
        in_time=len(done) - len(late),
        late=len(late),
        not_done=len(due) - len(done),
        in_time_rate=share(len(done) - len(late), len(due)),
        longest_late_days=max(late, default=None),
    )


def _by[**P](limit: Callable[P, date], *args: P.args, **kwargs: P.kwargs) -> date | None:
    try:
        return limit(*args, **kwargs)
    except ParameterError:
        return None


def _after(
    kind: ReportedProgram, start: date, due_on: date | None, done_on: date | None
) -> Obligation:
    """Something to be done within a number of days after ``start``."""
    return Obligation(kind, due_on, done_on, (start, start + LONGEST))


def _before(
    kind: ReportedProgram, event: date, due_on: date | None, done_on: date | None
) -> Obligation:
    """Something to be done a number of days before ``event``."""
    return Obligation(kind, due_on, done_on, (event - LONGEST, event))


# -- SNAP applications ----------------------------------------------------------------------------


def _snap(records: Records) -> list[tuple[Filed, date | None, date | None]]:
    """Each SNAP application, the day it was first approved or denied, and the last day of the
    period it recertifies, if any decision on it, final or not, says that it does."""
    decided = {d.application.id: d.decided_on for d in records.at_application}
    renews = {d.application.id: d.recertifies for d in records.decisions if d.recertifies}
    return [
        (a, decided.get(a.id), renews.get(a.id))
        for a in records.applications.values()
        if a.kind == "snap"
    ]


def _initial(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    for a, decided, renews in _snap(records):
        if renews is None:
            by = _by(limits.snap_decision, params, a.filed_on)
            yield _after("snap", a.filed_on, by, decided)


def _recertified(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    for a, decided, renews in _snap(records):
        if renews is not None:
            by = _by(limits.snap_recertification, params, a.filed_on, renews)
            yield _after("snap", a.filed_on, by, decided)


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
    for application, said in records.interviews.items():
        a = records.applications[application]
        held = [on for on, outcome in said if outcome == "held"]
        by = _by(limits.snap_decision, params, a.filed_on)
        yield _after("snap", a.filed_on, by, min(held, default=None))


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


def _medicaid_told(records: Records, params: ParameterSet) -> Iterable[Obligation]:
    """42 CFR 435.912(c)(1): from the application to the day the applicant is notified."""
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
            by_age = a.kind in ("ead", "ltss")
            if by_age and person not in born:
                yield Obligation(a.kind, None, told, (a.filed_on, a.filed_on + LONGEST))
                continue
            # Someone under 65 can only be in these groups for a disability or blindness.
            disability = by_age and age_on(born[person], a.filed_on) < AGE
            by = _by(limits.medicaid_application, params, a.filed_on, disability)
            yield _after(a.kind, a.filed_on, by, told)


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
        else:
            by = _by(limits.medicaid_hearing, params, h.requested_on, h.expedited)
        yield _after(h.kind, h.requested_on, by, h.decided_on)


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
        ("snap.certification.deadlines", "snap.application.days"),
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
        RECORDED,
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
        ("medicaid.application_days",),
        _medicaid_told,
        TO_NOTICE,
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
        ("snap.hearing.days",),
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
