"""Write the notice of a SNAP decision from a stored determination (#114, #131):
docs/architecture/snap-notice.md.

What the notice says about the decision is read from the determination: what it concluded, the
amounts and policy figures in its explanation trace, and the facts it was made from. What comes
after the decision (deadlines, changes to report) takes the policy figures as they were held
then. So a determination always gives the same notice. The words are in ``api/notices/snap/``.

A notice with a figure that nobody had reviewed says first that it was made in DEMO MODE.
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from app.models.determinations import Determination
from app.notices import Language, Text, Wording
from app.notices.writing import Writer
from app.params import ParameterSet, Unit, format_value
from app.rules import Outcome
from app.rules.programs.snap.certification import add_months
from app.rules.programs.snap.eligibility import INTERVIEW_MISSED, PROOF_NOT_GIVEN
from app.rules.programs.snap.work import SHOWN_UNFIT, STATUTORY, UNFIT
from app.schemas.notice import (
    ContactOut,
    LineOut,
    NoticeKind,
    NoticeOut,
    PassageOut,
    SectionOut,
)
from app.services.determinations import conclusions

RHODE_ISLAND = ZoneInfo("America/New_York")
# What each decision is told with. There is none for an application that is not decided yet.
KINDS: dict[Outcome, NoticeKind] = {
    Outcome.PASS: "approval",
    Outcome.FAIL: "denial",
}
# How the income and resources of someone who cannot take part count, by their part in it.
INCOME = {
    "excluded_full": "people.income_in_full",
    "excluded_prorate": "people.income_in_part",
    "nonmember": "people.income_left_out",
}
DEDUCTIONS = (
    "earned_income_deduction",
    "standard_deduction",
    "medical_deduction",
    "dependent_care_deduction",
    "excess_shelter_deduction",
    "homeless_shelter_deduction",
)
# Deductions that decisions made before them don't hold.
LATER = frozenset({"homeless_shelter_deduction"})
# The limits that a household does not have when everyone receives RI Works, SSI or GPA.
LIMITS = frozenset({"SNAP-GROSS-OVER", "SNAP-NET-OVER", "SNAP-RESOURCES-OVER"})
# The policy figures that a reason about a person gives: parameter and key, by detail.
REASON_FIGURES = {
    "SNAP-LPR-NO-CONDITION": {
        "quarters": ("snap.noncitizen.lpr_thresholds", "work_quarters"),
        "age": ("snap.noncitizen.lpr_thresholds", "child_under"),
    },
    "SNAP-ABAWD-TIME-LIMIT": {
        "months": ("snap.abawd.limits", "countable_months"),
        "period": ("snap.abawd.limits", "period_months"),
        "hours": ("snap.abawd.limits", "weekly_hours"),
        "regain_hours": ("snap.abawd.limits", "regain_hours"),
        "regain_days": ("snap.abawd.limits", "regain_days"),
        "child": ("snap.abawd.limits", "child_under"),
    },
    "SNAP-STUDENT-INELIGIBLE": {
        "hours": ("snap.student.limits", "weekly_hours"),
        "child": ("snap.student.limits", "dependent_under"),
    },
}


def applied_on(row: Determination) -> date:
    return date.fromisoformat(row.dates["application_date"])


def renews(row: Determination) -> date | None:
    """The last day of the certification period that a decision on a recertification renews
    (#45), or None for an application of its own."""
    found = row.input_snapshot.get("recertifies")
    return date.fromisoformat(found) if found else None


def starts_on(row: Determination) -> date:
    """The first day that a decision on its application can give benefits: the application date,
    or for a recertification the first day of the new certification period (RICR 1.7(B))."""
    end = renews(row)
    return end + timedelta(days=1) if end else applied_on(row)


def decided_on(row: Determination) -> date:
    """The day of the decision, which is the date of its notice."""
    return row.created_at.astimezone(RHODE_ISLAND).date()


def money(amount: Any) -> str:
    return format_value(Unit.USD, Decimal(amount))


def count(number: Decimal) -> str:
    return format_value(Unit.COUNT, number)


def _steps(step: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield step
    for child in step["children"]:
        yield from _steps(child)


@dataclass(frozen=True)
class Contacts:
    """Whom to call. Not part of what was decided, so always as it is today."""

    office_phone: str
    legal_aid_name: str
    legal_aid_phone: str
    # Where the SNAP office takes applications: said in the notice of expiration (#45).
    office_address: str = ""


@dataclass(frozen=True)
class Change:
    """What a later decision changes for a household that was approved before (#131)."""

    kind: Literal["reduction", "termination", "change"]
    before: Determination  # the decision that stood until then
    effective: date  # the first day of the first month with other benefits
    end: date  # the last day of the certification period, now and before
    end_before: date
    waits: bool = False  # it takes something away, so only once the household was told


def postponed(row: Determination) -> bool:
    """Whether it was an approval before everything is verified (7 CFR 273.2(i)(4))."""
    return "postponed_proof_due_by" in conclusions(row)


def time_limited(row: Determination) -> list[str]:
    """Who takes part and is not excepted from the time limit for adults without dependents, by
    person id: they have to report work hours falling below 20 a week (7 CFR
    273.12(a)(5)(iii)(G)(2), (a)(1)(vii); 273.24(b)(7)). Someone whose exception is not known is
    among them: being told does them no harm."""
    (eligibility,) = row.trace["children"]
    members = {
        p for p, role in conclusions(row).get("member_roles", {}).items() if role == "member"
    }
    found: list[str] = []
    for step in _steps(eligibility["children"][1 if postponed(row) else 0]):
        if (step.get("rule") or {}).get("id") != "snap.abawd_time_limit":
            continue
        person = next((str(i["value"]) for i in step["inputs"] if i["name"] == "person"), None)
        # The time limit, then "may take part this month", then "excepted from the time limit".
        excepted = step["children"][0]["children"][0]["children"][0]
        if person is not None and person in members and excepted["outcome"] != "pass":
            found.append(person)
    return list(dict.fromkeys(found))


def subject_to_work(
    row: Determination, params: ParameterSet, on: date
) -> tuple[list[str], dict[str, Decimal]]:
    """Who takes part and is subject to the work requirements of 7 CFR 273.7(a), by person id:
    not exempt from work registration (273.7(b)). Read from each member's time limit step, which
    shows their age, whether they are unfit and their exemptions under 7 U.S.C. 2015(d)(2). The
    trace does not show whether someone 16 or 17 is in school otherwise than through those, nor
    whether someone applies for SSI and SNAP together, so such a person counts as subject: this
    errs toward telling a household of the employment and training services there are, which
    harms nobody, and never away from it. ``params`` as held when it was decided, on ``on``.
    With it, the age of each member whose step shows one."""
    ages = params.get("snap.work.registration", on)
    exempt_under, conditional_under, exempt_from = (
        ages.number(k) for k in ("exempt_under", "conditional_under", "exempt_from")
    )
    (eligibility,) = row.trace["children"]
    members = {
        p for p, role in conclusions(row).get("member_roles", {}).items() if role == "member"
    }
    applicant = str(row.input_snapshot["applicant"])
    found: list[str] = []
    member_ages: dict[str, Decimal] = {}
    for step in _steps(eligibility["children"][1 if postponed(row) else 0]):
        if (step.get("rule") or {}).get("id") != "snap.abawd_time_limit":
            continue
        said = {i["name"]: i["value"] for i in step["inputs"]}
        person = str(said["person"]) if said.get("person") is not None else None
        if person is None or person not in members or said.get("age") is None:
            continue
        age = member_ages[person] = Decimal(said["age"])
        if age < exempt_under or age >= exempt_from:
            continue
        if age < conditional_under and person != applicant:
            continue  # 16 or 17 and not the head; one in school is exempt below as well
        exempt = {s["label"] for s in _steps(step) if s["outcome"] == "pass" and s.get("label")}
        if exempt & {STATUTORY, UNFIT, SHOWN_UNFIT}:
            continue
        found.append(person)
    return list(dict.fromkeys(found)), member_ages


def worked_out(row: Determination) -> tuple[dict[str, Any], dict[str, Any]]:
    """Each amount that was worked out and each policy figure that was used, from the first step
    that has it. The decision rests on the first assessment, or on the second if it
    was made before everything is verified, because the identity was looked at first. One of what
    was reported but not proved can stand beside it."""
    amounts: dict[str, Any] = {}
    figures: dict[str, Any] = {}
    (eligibility,) = row.trace["children"]
    for step in _steps(eligibility["children"][1 if postponed(row) else 0]):
        for used in step["inputs"]:
            if used["value"] is not None:
                amounts.setdefault(used["name"], used["value"])
        for figure in step["parameters"]:
            figures.setdefault(figure["parameter_id"], figure["value"])
    return amounts, figures


class SnapNotice(Writer):
    """One decided application while its notice is being written.

    ``names``: what to call each person on the application, by person id. ``params``: the policy
    figures as they were held when it was decided. ``change``: what it changes, when the
    application was approved before."""

    def __init__(
        self,
        row: Determination,
        names: Mapping[str, str],
        params: ParameterSet,
        wording: Wording,
        language: Language,
        change: Change | None = None,
    ) -> None:
        self.names, self.params, self.wording, self.language = names, params, wording, language
        self.id, self.application_id = row.id, row.application_id
        self._row = row
        self.change = change
        self.kind: NoticeKind = change.kind if change else KINDS.get(row.outcome, "pending")
        self.title_key: str | None = None  # another title than the kind's
        self.approved = row.outcome is Outcome.PASS
        self.decided_in_demo = row.demo
        self.reason_codes = row.reason_codes
        self.facts = row.input_snapshot
        self.applied = applied_on(row)
        self.renews = renews(row)  # the period a recertification renews (#45)
        self.first_day = starts_on(row)
        self.decided = decided_on(row)
        self.found = conclusions(row)
        self.amounts, self.figures = worked_out(row)
        self.postponed = postponed(row)
        self.time_limited = time_limited(row)
        self.roles: dict[str, str] = self.found.get("member_roles", {})
        self.listed = [p["id"] for p in self.facts["people"]]

    def out(self, contacts: Contacts) -> NoticeOut:
        """The whole notice. Raises ``ParameterError`` if a policy figure for what comes after
        the decision was not on record."""
        sections = [section for section in self._sections() if section.passages]
        # Known only now that the notice has read its own figures.
        demo = self.decided_in_demo or bool(self.params.drafts_used)
        return NoticeOut(
            determination_id=self.id,
            application_id=self.application_id,
            kind=self.kind,
            effective_on=self.change.effective if self.change else None,
            waits=self.change is not None and self.change.waits,
            language=self.language,
            wording_version=self.wording.version,
            draft=self.wording.draft,
            demo=demo,
            dated=self.decided,
            addressee=self.names[self.facts["applicant"]],
            title=self.say(self.title_key or f"title.{self.kind}"),
            disclaimers=[
                *([self.say("demo")] if demo else []),
                self.say("disclaimer"),
                *([self.say("draft")] if self.wording.draft else []),
            ],
            sections=sections,
            contacts=[
                ContactOut(label=self.say("contact.office"), phone=contacts.office_phone),
                ContactOut(
                    label=self.say("contact.legal_aid"),
                    name=contacts.legal_aid_name,
                    phone=contacts.legal_aid_phone,
                ),
            ],
        )

    def _sections(self) -> list[SectionOut]:
        change = self.change
        if self.kind == "pending":
            return self.pending()
        if self.approved:
            return [
                *(
                    [self.changed(change), self.new_benefits(change), self.why(change)]
                    if change
                    else [self.approval(), self.benefits()]
                ),
                self.people(),
                self.proof(),
                self.calculation(),
                self.reporting(),
                *self.employment_training(),
                self.applying_again(),
                self.hearing(),
                self.help(),
            ]
        return [
            *(
                [self.changed(change), self.new_benefits(change)]
                if change
                else [
                    self.section("decision", self.passage("decision.denial", applied=self.applied))
                ]
            ),
            self.reasons("change.reasons" if change else "reasons"),
            self.people(),
            self.proof(),
            self.next_steps(),
            self.hearing(),
            self.help(),
        ]

    # -- words and figures ----------------------------------------------------------------

    def amount(self, name: str) -> Decimal:
        """An amount that was worked out for the decision. A deduction that a decision made
        before it existed did not work out is none: the homeless shelter deduction (#152)."""
        return Decimal(self.amounts[name] if name not in LATER else self.amounts.get(name, 0))

    def figure(self, parameter: str, key: str) -> Decimal:
        """A policy figure that was used for the decision."""
        return Decimal(self.figures[parameter][key])

    def after(self, parameter: str, key: str | None = None) -> Decimal:
        """A policy figure for what comes after the decision, in force on the day of it."""
        return self.params.get(parameter, self.decided).number(key)

    @property
    def household_of(self) -> str:
        """``4 people``, those who take part or would have."""
        size = self.found["snap_household_size"]
        return self.say("size.one") if size == 1 else self.say("size.several", size=str(size))

    @property
    def share(self) -> str:
        """The part of net income that a household is expected to spend on food."""
        return format_value(Unit.RATIO, self.figure("snap.allotment.shares", "net_income"))

    @property
    def resource_limit(self) -> str:
        """Which of the two resource limits is the household's."""
        special = self.amounts["elderly_or_disabled_household"]
        return "elderly_or_disabled" if special else "general"

    # -- approval -------------------------------------------------------------------------

    @property
    def start(self) -> date:
        return date.fromisoformat(self.found["certification_start"])

    @property
    def end(self) -> date:
        if self.change:  # the period may have been longer already, and never gets shorter
            return self.change.end
        return date.fromisoformat(self.found["certification_end"])

    @property
    def proof_due(self) -> date | None:
        """By when the postponed proof is due. None if that was before this decision."""
        due = date.fromisoformat(self.found["postponed_proof_due_by"])
        return due if due >= self.decided else None

    def approval(self) -> SectionOut:
        months = self.found["certification_months"]
        return self.section(
            "decision",
            self._recertified()
            if self.renews
            else self.passage("decision.approval", applied=self.applied),
            self.passage("decision.one_month", start=self.start, end=self.end)
            if months == 1
            else self.passage(
                "decision.period", months=str(months), start=self.start, end=self.end
            ),
            *([self.passage("decision.before_proof")] if self.postponed else []),
        )

    def benefits(self) -> SectionOut:
        monthly = Decimal(self.found["monthly_allotment"])
        # A recertification's first month is no initial month: paid like any other (#45).
        first = Decimal(self.found.get("initial_month_allotment", monthly))
        # Whole unless it starts after the first day: a recertification's always does (#45).
        month, whole = self.month(self.start), self.first_day == self.start
        late = self.facts.get("late_on_day_30", [])
        if late:  # the period starts with the next month, in full (#132)
            first, whole = monthly, True
        # A recertification whose first month is paid from the day the household did what it
        # was asked to do (273.14(e)(2); #45).
        after = self._done_after_period()
        done, ended = after if after else (None, None)
        lines = []
        if done and first and first != monthly:
            lines.append(self.line("benefits.partial_from", money(first), month=month, day=done))
        elif first != monthly:
            key = "benefits.one_month" if whole else "benefits.partial_month"
            lines.append(self.line(key, money(first), month=month))
        following = add_months(self.start, len(lines))
        left = self.found["certification_months"] - len(lines)
        if left == 1:
            lines.append(
                self.line("benefits.one_month", money(monthly), month=self.month(following))
            )
        elif left:
            lines.append(
                self.line(
                    "benefits.each_month",
                    money(monthly),
                    first=self.month(following),
                    last=self.month(self.end),
                )
            )
        passages = [self.passage("benefits.amounts", lines=lines)]
        if late:
            passages += self._not_paid(late)
        elif done and ended and first != monthly:
            key = "benefits.after_period" if first else "benefits.after_period_none"
            passages.append(self.passage(key, month=month, done=done, ended=ended))
        elif not first:
            minimum = money(self.figures["snap.allotment.minimum_initial_issuance"])
            passages.append(self.passage("benefits.too_small", month=month, minimum=minimum))
        elif restored := self.facts.get("restored_from"):
            # Filed after its period ended, delayed by the agency's fault (273.14(e)(3); #45).
            begun = date.fromisoformat(restored)
            ended = begun - timedelta(days=1)
            passages.append(
                self.passage("benefits.restored", month=month, applied=self.applied, ended=ended)
            )
            # Within the 30 days, at most the month before the month of application (#45).
            if begun < self.applied.replace(day=1):
                passages.append(
                    self.passage("benefits.restored_earlier", earlier=self.month(begun))
                )
        elif not whole:
            passages.append(self.passage("benefits.prorated", month=month, applied=self.applied))
        return self.section(
            "benefits",
            *passages,
            *self._first_payment(first, monthly),
            *([] if self.postponed else [self.passage("benefits.can_change")]),
        )

    def employment_training(self) -> list[SectionOut]:
        """At recertification, the household's members subject to the work requirements are told
        of the employment and training services there are, with a list of them (7 CFR
        273.14(b)(5)(i); 218-RICR-20-00-1 section 1.11.3). Only for a household that, as it last
        reported, has such a member and an adult, no elderly or disabled member and no earned
        income (273.14(b)(5)(ii)). Not when the approval changes an earlier one: that is no
        recertification."""
        if self.renews is None or self.change is not None:
            return []
        adult = self.after("snap.certification.periods", "adult_from")
        subject, ages = subject_to_work(self._row, self.params, self.decided)
        if (
            not subject
            or not any(age >= adult for age in ages.values())
            or self.amounts.get("elderly_or_disabled_household") is not False
            or Decimal(self.amounts.get("earned_income", 0)) != 0
        ):
            return []
        activities = [
            self.say(f"employment_training.activity.{a}")
            for a in (
                "case_management",
                "job_search",
                "skills",
                "work_experience",
                "retention",
                "education",
            )
        ]
        return [
            self.section(
                "employment_training",
                self.passage("employment_training.who", items=[self.names[p] for p in subject]),
                self.passage("employment_training.offer", items=activities),
                self.passage("employment_training.join"),
            )
        ]

    def _recertified(self) -> PassageOut:
        """A recertification: its benefits go on without a break, unless the household did what
        it was asked only after its period ended (273.14(e)(2); #45)."""
        after = self._done_after_period()
        if after:
            done, ended = after
            return self.passage(
                "decision.recertified_late", applied=self.applied, ended=ended, done=done
            )
        assert self.renews is not None  # noqa: S101 (only called for a recertification)
        return self.passage("decision.recertified", applied=self.applied, ended=self.renews)

    def _done_after_period(self) -> tuple[date, date] | None:
        """The day the household did the last of what it had not done by the end of the period
        it renews, and that end, if that is why its new period's first month is paid from then
        (#45)."""
        days = [n["given_on"] for n in self.facts.get("late_after_period", []) if n["given_on"]]
        if not days or self.renews is None:
            return None
        return max(date.fromisoformat(d) for d in days), self.renews

    def _not_paid(self, late: list[dict[str, Any]]) -> list[PassageOut]:
        """Why the month of application is not paid: the interview the household missed and did
        not make up by day 30 (#45), and what it was asked for and did not give by then (#132)."""
        within = int(self.after("snap.application.days", "decide_within"))
        month, day_30 = (
            self.month(self.applied.replace(day=1)),
            self.applied + timedelta(days=within),
        )
        passages = []
        for missed in (n for n in late if n.get("missed_on")):
            details: dict[str, str | date] = {
                "month": month,
                "missed": date.fromisoformat(missed["missed_on"]),
                "told": date.fromisoformat(missed["asked_on"]),
                "day_30": day_30,
            }
            passages.append(
                self._passage(self.wording.texts["benefits.not_paid_interview"], details)
            )
        asked_for = [n for n in late if not n.get("missed_on")]
        if asked_for:
            things = self._things()
            items = dict.fromkeys(self._to_prove(fact, things) for fact in asked_for)
            details = {
                "month": month,
                "asked": min(date.fromisoformat(n["asked_on"]) for n in asked_for),
                "due": max(date.fromisoformat(n["due_on"]) for n in asked_for),
                "day_30": day_30,
            }
            text = self.wording.texts["benefits.not_paid"]
            passages.append(self._passage(text, details, items=list(items)))
        return passages

    def _first_payment(self, first: Decimal, monthly: Decimal) -> Iterator[PassageOut]:
        """That the first payment is for several months: those up to the decision, and the
        second one if the household applied late in the first (273.10(g)(1)(i)(A))."""
        last = self.decided.replace(day=1)
        if self.found.get("issued_with_next_month"):  # an initial month's only (#45)
            last = max(last, add_months(self.start, 1))
        period = (add_months(self.start, n) for n in range(self.found["certification_months"]))
        months = [month for month in period if month <= last]
        paid = months if first else months[1:]
        if len(paid) > 1:
            yield self.passage(
                "benefits.first_payment",
                first=self.month(paid[0]),
                last=self.month(paid[-1]),
                total=money(first + monthly * (len(months) - 1)),
            )

    def proof(self) -> SectionOut:
        """What the household reported that was left out until it is verified. Not a possible
        disqualification: the State has to verify that, and everyone in the household reads this.
        Nothing when it was denied for what it did not give, since the reason lists that, nor
        for the interview it missed: then it has to apply again."""
        if {PROOF_NOT_GIVEN, INTERVIEW_MISSED} & set(self.reason_codes):
            return self.section("proof")
        if self.postponed:
            return self._postponed_proof()
        listed = self.found["facts_to_verify"]
        waiting = [fact for fact in listed if fact["fact"] != "disqualifications"]
        things = self._things()

        def named(facts: list[dict[str, Any]]) -> Iterable[str]:
            return dict.fromkeys(self._to_prove(fact, things) for fact in facts)

        if not waiting:
            no_effect = self.found.get("facts_without_effect", [])
            if not no_effect:
                return self.section("proof")
            return self.section(
                "proof",
                self.passage("proof.no_effect", items=named(no_effect)),
                self.passage("proof.no_effect_now"),
                heading="proof.no_effect",
            )
        passages = [
            self.passage("proof.left_out", items=named(waiting)),
            self.passage("proof.again"),
        ]
        monthly = self.amount("monthly_allotment")
        proved = Decimal(self.found.get("monthly_allotment_if_verified", monthly))
        if proved != monthly:
            passages.append(
                self.passage("proof.amount", amount=money(proved), monthly=money(monthly))
            )
        return self.section("proof", *passages)

    def _postponed_proof(self) -> SectionOut:
        """What the household still owes, now that it got its first benefits without it. A Social
        Security number that nobody gave yet is owed as well."""
        later = self.found.get("members_until", {})  # their number has its own date (people)
        listed = [
            fact
            for fact in [*self.found["facts_needed"], *self.found["facts_to_verify"]]
            if fact["fact"] != "ssn" or fact.get("person") not in later
        ]
        waiting = [fact for fact in listed if fact["fact"] != "disqualifications"]
        passages = []
        if waiting:
            things = self._things()
            items = dict.fromkeys(self._to_prove(fact, things) for fact in waiting)
            passages += [
                self.passage("proof.postponed", items=items, due=self.proof_due)
                if self.proof_due
                else self.passage("proof.postponed_soon", items=items),
                self.passage("proof.assistance"),
            ]
        if len(waiting) < len(listed):
            passages.append(self.passage("proof.checking"))
        warning = self.passage("proof.without_warning", end=self.end)
        return self.section("proof", *passages, warning)

    def _things(self) -> dict[str | None, str]:
        """Each bill and resource on record with its amount, by the ids of the facts about it."""
        things: dict[str | None, str] = {}
        for bill in self.facts["expenses"]:
            kind = self.wording.bills[bill["type"]]
            things[bill["fact_id"]] = self._thing(kind, bill["amount"])
        for owned in self.facts["resources"]:
            kind = self.wording.resources[owned["type"]]
            for fact in (owned, *owned["owners"]):
                things[fact["fact_id"]] = self._thing(kind, owned["value"])
        things.pop(None, None)
        return things

    def _thing(self, kind: Text, amount: str) -> str:
        return self.say("proof.with_amount", thing=kind.say(self.language), amount=money(amount))

    def _to_prove(self, fact: dict[str, Any], things: Mapping[str | None, str]) -> str:
        """The bill or resource that the fact is about, or else what kind of fact it is."""
        what = things.get(fact["fact_id"]) or self.wording.facts[fact["fact"]].say(self.language)
        if fact["person"] is None:
            return what
        return self.say("proof.about_someone", name=self.names[fact["person"]], fact=what)

    def calculation(self) -> SectionOut:
        maximum, expected = self.amount("maximum_allotment"), self.amount("expected_contribution")
        monthly = self.amount("monthly_allotment")

        def line(name: str, value: str, **details: str) -> LineOut:
            return self.line(f"calculation.{name}", value, **details)

        def taken_off(name: str, **details: str) -> LineOut:
            amount = money(self.amounts[name])
            if self.amount(name):
                amount = self.say("calculation.taken_off", amount=amount)
            return line(name, amount, **details)

        lines = [
            line("snap_household_size", str(self.found["snap_household_size"])),
            line("gross_income", money(self.amounts["gross_income"])),
            *(taken_off(name) for name in DEDUCTIONS if self.amount(name)),
            line("net_income", money(self.amounts["net_income"])),
            line("maximum_allotment", money(maximum), people=self.household_of),
            taken_off("expected_contribution", share=self.share),
            line("monthly_allotment", money(monthly)),
        ]
        passages = [self.passage("calculation.explained", lines=lines, share=self.share)]
        paid = Decimal(self.amounts["deductible_expenses"]["child_support_paid"])
        if paid:
            passages.append(self.passage("calculation.child_support", amount=money(paid)))
        if monthly > maximum - expected:
            up_to = count(self.figure("snap.allotment.counts", "minimum_benefit_up_to_size"))
            passages.append(self.passage("calculation.minimum", minimum=money(monthly), size=up_to))
        return self.section("calculation", *passages)

    def reporting(self) -> SectionOut:
        winnings = money(self.after("snap.resource_limit", "elderly_or_disabled"))
        hours = count(self.after("snap.abawd.limits", "weekly_hours"))
        limited = [self.names[p] for p in self.time_limited]
        if self.found["reporting"] == "simplified":
            return self.section(
                "reporting",
                self.passage(
                    "reporting.income_over",
                    limit=money(self.found["report_income_over"]),
                    days=count(self.after("snap.reporting.days", "income_over_limit")),
                ),
                self.passage("reporting.winnings", amount=winnings),
                *(self.passage("reporting.time_limit", person=p, hours=hours) for p in limited),
                *([] if self.postponed else [self._interim_report()]),
                self.passage("reporting.may_increase"),
                self.passage("reporting.how"),
            )
        unearned = money(self.after("snap.reporting.unearned_income_change"))
        resources = money(self.after("snap.resource_limit", self.resource_limit))
        changes = [
            self.say("reporting.change.source"),
            self.say("reporting.change.pay"),
            self.say("reporting.change.unearned", amount=unearned),
            self.say("reporting.change.people"),
            self.say("reporting.change.address"),
            self.say("reporting.change.vehicle"),
            self.say("reporting.change.resources", limit=resources),
            self.say("reporting.change.support"),
            self.say("reporting.change.winnings", amount=winnings),
            *(self.say("reporting.change.time_limit", person=p, hours=hours) for p in limited),
        ]
        days = count(self.after("snap.reporting.days", "change"))
        return self.section(
            "reporting",
            self.passage("reporting.changes", items=changes, days=days),
            self.passage("reporting.how"),
        )

    def _interim_report(self) -> PassageOut:
        month = date.fromisoformat(self.found["interim_report_month"])
        sent = int(self.after("snap.certification.deadlines", "interim_form_month"))
        by = int(self.after("snap.certification.deadlines", "interim_report_by_day"))
        return self.passage(
            "reporting.interim",
            form_month=self.month(add_months(self.start, sent - 1)),
            due=month.replace(day=by),
            last=add_months(month, 1) - timedelta(days=1),
        )

    def applying_again(self) -> SectionOut:
        if self.postponed:
            return self.section(
                "apply_again",
                self.passage("apply_again.after_proof", end=self.end, due=self.proof_due)
                if self.proof_due
                else self.passage("apply_again.after_proof_late", end=self.end),
            )
        by = int(self.after("snap.certification.deadlines", "apply_again_by_day"))
        return self.section(
            "apply_again",
            self.passage("apply_again.by", end=self.end, date=self.end.replace(day=by)),
        )

    # -- a change of what was approved ------------------------------------------------------

    def changed(self, change: Change) -> SectionOut:
        return self.section(
            "decision", self.passage(f"decision.{change.kind}", date=change.effective)
        )

    def new_benefits(self, change: Change) -> SectionOut:
        """What the household got and what it gets, and from when."""
        before = self._monthly(change.before)
        lines = [self.line("change.before", money(before))]
        passages = []
        if self.approved:
            first, last = change.effective, self.end.replace(day=1)
            one = first == last
            key = "benefits.one_month" if one else "benefits.each_month"
            covers = (
                {"month": self.month(first)}
                if one
                else {"first": self.month(first), "last": self.month(last)}
            )
            now = Decimal(self.found["monthly_allotment"])
            lines.append(self.line(key, money(now), **covers))
            passages.append(self.passage("change.amounts", lines=lines))
            if now > before:
                lookback = count(self.after("snap.restoration.lookback_months"))
                passages.append(self.passage("change.earlier_months", months=lookback))
            passages.append(self.passage("benefits.can_change"))
        else:
            passages.append(self.passage("change.amounts", lines=lines))
            passages.append(self.passage("change.no_more", date=change.effective))
        return self.section("benefits", *passages)

    def _monthly(self, row: Determination) -> Decimal:
        """What a decision gives a month. Nothing after a denial."""
        approved = row.outcome is Outcome.PASS
        return Decimal(conclusions(row)["monthly_allotment"]) if approved else Decimal(0)

    def why(self, change: Change) -> SectionOut:
        """Each part of the calculation that is not what it was, and a certification period that
        is longer now. Who can no longer take part, and why, stands with the people."""
        passages = []
        if change.before.outcome is Outcome.PASS:
            found, (amounts, _) = conclusions(change.before), worked_out(change.before)
            size = "snap_household_size"
            lines = []
            if found[size] != self.found[size]:
                lines.append(self._was(size, str(found[size]), str(self.found[size])))
            for name in ("gross_income", *DEDUCTIONS, "maximum_allotment"):
                before, now = money(amounts.get(name, 0)), money(self.amounts.get(name, 0))
                if before != now:
                    details = {"people": self.household_of} if name == "maximum_allotment" else {}
                    lines.append(self._was(name, before, now, **details))
            if lines:
                passages.append(self.passage("change.why", lines=lines))
        if change.end != change.end_before:
            passages.append(self.passage("change.period", end=change.end, before=change.end_before))
        return self.section("reasons", *passages, heading="change.reasons")

    def _was(self, name: str, before: str, now: str, **details: str) -> LineOut:
        value = self.say("change.was", before=before, now=now)
        return self.line(f"calculation.{name}", value, **details)

    def continuing(self, change: Change, last: date) -> list[PassageOut]:
        """That benefits stay as they are if the household asks for a hearing before they are
        reduced or ended (273.13(a)(2), 273.15(k)(1)), and by ``last``, the last day to ask."""
        if not change.waits:
            return []
        return [
            self.passage(
                "hearing.continue",
                date=min(change.effective - timedelta(days=1), last),
                amount=money(self._monthly(change.before)),
            ),
            self.passage("hearing.repay"),
            self.passage("hearing.late"),
        ]

    # -- denial ---------------------------------------------------------------------------

    def reasons(self, heading: str) -> SectionOut:
        passages = [
            self._not_given()
            if code == PROOF_NOT_GIVEN
            else self._interview_missed()
            if code == INTERVIEW_MISSED
            else self.reason(code, **self._household_figures(code))
            for code in self.reason_codes
        ]
        # The TANF-funded service every household has (C19) lifts limits only for a household
        # within this one.
        if "categorical_limit" in self.amounts:
            limit, income = self.amount("categorical_limit"), self.amount("gross_income")
            if income > limit:
                passages.append(
                    self.passage("reasons.service_limit", limit=money(limit), income=money(income))
                )
        return self.section("reasons", *passages, heading=heading)

    def _not_given(self) -> PassageOut:
        """What the household was asked for in writing and did not give, and when (#159)."""
        listed = self.facts.get("not_given", [])
        things = self._things()
        items = dict.fromkeys(self._to_prove(fact, things) for fact in listed)
        asked = max(date.fromisoformat(n["asked_on"]) for n in listed)
        due = max(date.fromisoformat(n["due_on"]) for n in listed)
        after = int(self.after("snap.application.days", "deny_after"))
        deny_on = max(self.applied + timedelta(days=after), due)
        details = {"asked": asked, "due": due, "deny_on": deny_on}
        return self._passage(
            self.wording.reasons[PROOF_NOT_GIVEN],
            details,
            items=list(items),
            reason_code=PROOF_NOT_GIVEN,
        )

    def _interview_missed(self) -> PassageOut:
        """The interview the household missed, and when it was told to set a new time (#45)."""
        said = self.facts["interview_missed"]
        details = {
            "missed": date.fromisoformat(said["missed_on"]),
            "told": date.fromisoformat(said["notice_given_on"]),
        }
        return self._passage(
            self.wording.reasons[INTERVIEW_MISSED], details, reason_code=INTERVIEW_MISSED
        )

    def _household_figures(self, code: str) -> dict[str, str]:
        match code:
            case "SNAP-GROSS-OVER" | "SNAP-NET-OVER":
                kind = "gross" if code == "SNAP-GROSS-OVER" else "net"
                return {
                    "income": money(self.amounts[f"{kind}_income"]),
                    "limit": money(self.amounts[f"{kind}_limit"]),
                    "people": self.household_of,
                }
            case "SNAP-RESOURCES-OVER":
                return {
                    "amount": money(self.amounts["countable_resources"]),
                    "limit": money(self.figure("snap.resource_limit", self.resource_limit)),
                }
            case "SNAP-NO-BENEFIT":
                return {
                    "maximum": money(self.amounts["maximum_allotment"]),
                    "contribution": money(self.amounts["expected_contribution"]),
                    "share": self.share,
                    "people": self.household_of,
                }
        return {}

    def next_steps(self) -> SectionOut:
        passages = [self.passage("next.apply_again")]
        if PROOF_NOT_GIVEN in self.reason_codes:
            passages.append(self.passage("next.bring_it"))
        if LIMITS.intersection(self.reason_codes):
            passages.append(self.passage("next.assistance"))
        return self.section("next", *passages)

    # -- both -----------------------------------------------------------------------------

    def people(self) -> SectionOut:
        """Who takes part, who does not and why, and who is not in the household."""
        members = [p for p in self.listed if self.roles.get(p) == "member"]
        until = self.found.get("members_until", {})
        why = self.found.get("ineligible_members", {})
        household = self.found.get("household", self.listed)
        passages = []
        if members:
            key = "people.members" if self.approved else "people.counted"
            passages.append(self.passage(key, items=[self.names[p] for p in members]))
        good_cause = {p["id"] for p in self.facts["people"] if p.get("ssn") == "good_cause"}
        for person in members:
            if person in until:
                last = date.fromisoformat(until[person])
                # Otherwise the number can come later: after expedited service, or for a baby.
                key = "people.until" if person in good_cause else "people.number_until"
                passages.append(self.passage(key, name=self.names[person], date=last))
        for person in self.listed:
            passages += [self._reason_about(person, code) for code in why.get(person, [])]
            if members and person in why:
                key = INCOME[self.roles[person]]
                passages.append(self.passage(key, name=self.names[person]))
        apart = [self.names[p] for p in self.listed if p not in household]
        if apart:
            passages.append(self.passage("people.apart", items=apart))
        return self.section("people", *passages)

    def _reason_about(self, person: str, code: str) -> PassageOut:
        figures = {
            detail: count(self.figure(*where))
            for detail, where in REASON_FIGURES.get(code, {}).items()
        }
        if code == "SNAP-LPR-NO-CONDITION":
            months = Decimal(self.figures["snap.noncitizen.qualified_months"])
            figures["years"] = count(months / 12)
        return self.reason(code, name=self.names[person], **figures)

    def hearing(self) -> SectionOut:
        within = self.after("snap.hearing.days", "request_within")
        passages = [
            self.passage(
                "hearing.right",
                date=self.decided + timedelta(days=int(within)),
                days=count(within),
            )
        ]
        if self.change:
            passages += self.continuing(self.change, self.decided + timedelta(days=int(within)))
        if self.approved:
            passages.append(self.passage("hearing.benefit_level"))
        return self.section(
            "hearing",
            *passages,
            self.passage(
                "hearing.how", days=count(self.after("snap.hearing.days", "decision_within"))
            ),
            self.passage("hearing.representative"),
            self.passage("hearing.case_file"),
            self.passage("hearing.legal_help"),
        )

    def help(self) -> SectionOut:
        return self.section("help", self.passage("help.call"))

    # -- an application that is not decided yet (#159) -----------------------------------

    @property
    def due(self) -> date:
        """By when the household is asked to give what is missing."""
        return self.decided + timedelta(days=int(self.respond_within))

    @property
    def respond_within(self) -> Decimal:
        return self.after("snap.application.days", "respond_within")

    @property
    def deny_on(self) -> date:
        """From when the application can be denied if it is still missing something the
        household has to give: 60 days after it applied, and never before the day it is due."""
        after = int(self.after("snap.application.days", "deny_after"))
        return max(self.applied + timedelta(days=after), self.due)

    def pending(self) -> list[SectionOut]:
        """What the household has to give, by when, and that we help. Nothing it would have to
        prove about a disqualification: the State verifies that."""
        found = self.found
        things = self._things()

        def named(facts: list[dict[str, Any]]) -> list[str]:
            kept = (f for f in facts if f["fact"] != "disqualifications")
            return list(dict.fromkeys(self._to_prove(fact, things) for fact in kept))

        answers, proof = named(found["facts_needed"]), named(found["facts_to_verify"])
        decision = self.section(
            "decision", self.passage("pending.not_decided", applied=self.applied), heading="pending"
        )
        if answers or proof:
            asked = [
                *([self.passage("pending.answers", items=answers)] if answers else []),
                *(
                    [self.passage("pending.proof", items=proof), self.passage("pending.examples")]
                    if proof
                    else []
                ),
            ]
            missing = self.section(
                "missing",
                *asked,
                self.passage("pending.due", due=self.due, days=count(self.respond_within)),
                self.passage("proof.assistance"),
                self.passage("pending.denial", deny_on=self.deny_on),
            )
        else:
            within = self.after("snap.application.days", "decide_within")
            missing = self.section(
                "missing",
                self.passage("pending.on_us"),
                self.passage("pending.from_the_start", days=count(within)),
            )
        hearing = self.section("hearing", self.passage("pending.hearing"))
        return [decision, missing, hearing, self.help()]


__all__ = [
    "KINDS",
    "Change",
    "Contacts",
    "SnapNotice",
    "applied_on",
    "decided_on",
    "postponed",
    "renews",
    "starts_on",
]
