"""Write a SNAP approval or denial notice from a stored determination (#114):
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
from app.params import ParameterSet, Unit, format_value
from app.rules import Outcome
from app.rules.programs.snap.certification import add_months
from app.schemas.notice import (
    ContactOut,
    LineOut,
    NoticeOut,
    PassageOut,
    SectionOut,
    SourceOut,
)
from app.services.determinations import conclusions

RHODE_ISLAND = ZoneInfo("America/New_York")
# What each decision is told with. There is none for an application that is not decided yet.
KINDS: dict[Outcome, Literal["approval", "denial"]] = {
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
)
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


class SnapNotice:
    """One decided application while its notice is being written.

    ``names``: what to call each person on the application, by person id. ``params``: the policy
    figures as they were held when it was decided."""

    def __init__(
        self,
        row: Determination,
        names: Mapping[str, str],
        params: ParameterSet,
        wording: Wording,
        language: Language,
    ) -> None:
        self.names, self.params, self.wording, self.language = names, params, wording, language
        self.id, self.application_id = row.id, row.application_id
        self.kind = KINDS[row.outcome]
        self.approved = self.kind == "approval"
        self.decided_in_demo = row.demo
        self.reason_codes = row.reason_codes
        self.facts = row.input_snapshot
        self.applied = applied_on(row)
        self.decided = decided_on(row)
        # What was concluded, and how: each amount that was worked out and each policy figure
        # that was used, from the first step that has it. The decision rests on the first
        # assessment. One of what was reported but not proved can stand beside it.
        self.found = conclusions(row)
        self.amounts: dict[str, Any] = {}
        self.figures: dict[str, Any] = {}
        (eligibility,) = row.trace["children"]
        for step in _steps(eligibility["children"][0]):
            for used in step["inputs"]:
                if used["value"] is not None:
                    self.amounts.setdefault(used["name"], used["value"])
            for figure in step["parameters"]:
                self.figures.setdefault(figure["parameter_id"], figure["value"])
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
            language=self.language,
            wording_version=self.wording.version,
            draft=self.wording.draft,
            demo=demo,
            dated=self.decided,
            addressee=self.names[self.facts["applicant"]],
            title=self.say(f"title.{self.kind}"),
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
        if self.approved:
            return [
                self.approval(),
                self.benefits(),
                self.people(),
                self.proof(),
                self.calculation(),
                self.reporting(),
                self.applying_again(),
                self.hearing(),
                self.help(),
            ]
        return [
            self.section("decision", self.passage("decision.denial", applied=self.applied)),
            self.reasons(),
            self.people(),
            self.next_steps(),
            self.hearing(),
            self.help(),
        ]

    # -- words and figures ----------------------------------------------------------------

    def say(self, key: str, **details: str | date) -> str:
        return self._fill(self.wording.texts[key], details)

    def passage(
        self,
        key: str,
        *,
        items: Iterable[str] = (),
        lines: Iterable[LineOut] = (),
        **details: str | date,
    ) -> PassageOut:
        return self._passage(self.wording.texts[key], details, items=[*items], lines=[*lines])

    def reason(self, code: str, **details: str | date) -> PassageOut:
        return self._passage(self.wording.reasons[code], details, reason_code=code)

    def section(self, key: str, *passages: PassageOut) -> SectionOut:
        return SectionOut(id=key, heading=self.say(f"heading.{key}"), passages=[*passages])

    def line(self, key: str, value: str, **details: str | date) -> LineOut:
        return LineOut(label=self.say(key, **details), value=value)

    def _fill(self, text: Text, details: Mapping[str, str | date]) -> str:
        return text.say(
            self.language,
            **{
                name: self.wording.day(self.language, value) if isinstance(value, date) else value
                for name, value in details.items()
            },
        )

    def _passage(self, text: Text, details: Mapping[str, str | date], **more: Any) -> PassageOut:
        sources = [SourceOut(source=c.source, url=str(c.url)) for c in text.cite]
        return PassageOut(text=self._fill(text, details), sources=sources, **more)

    def month(self, month: date) -> str:
        return self.wording.month(self.language, month)

    def amount(self, name: str) -> Decimal:
        """An amount that was worked out for the decision."""
        return Decimal(self.amounts[name])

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
        return date.fromisoformat(self.found["certification_end"])

    def approval(self) -> SectionOut:
        return self.section(
            "decision",
            self.passage("decision.approval", applied=self.applied),
            self.passage(
                "decision.period",
                months=str(self.found["certification_months"]),
                start=self.start,
                end=self.end,
            ),
        )

    def benefits(self) -> SectionOut:
        first = Decimal(self.found["initial_month_allotment"])
        monthly = Decimal(self.found["monthly_allotment"])
        month, whole = self.month(self.start), self.applied == self.start
        lines = []
        if first != monthly:
            key = "benefits.one_month" if whole else "benefits.partial_month"
            lines.append(self.line(key, money(first), month=month))
        following = add_months(self.start, len(lines))
        lines.append(
            self.line(
                "benefits.each_month",
                money(monthly),
                first=self.month(following),
                last=self.month(self.end),
            )
        )
        passages = [self.passage("benefits.amounts", lines=lines)]
        if not first:
            minimum = money(self.figures["snap.allotment.minimum_initial_issuance"])
            passages.append(self.passage("benefits.too_small", month=month, minimum=minimum))
        elif not whole:
            passages.append(self.passage("benefits.prorated", month=month, applied=self.applied))
        return self.section(
            "benefits",
            *passages,
            *self._first_payment(first, monthly),
            self.passage("benefits.can_change"),
        )

    def _first_payment(self, first: Decimal, monthly: Decimal) -> Iterator[PassageOut]:
        """That the first payment is for several months: those up to the decision, and the
        second one if the household applied late in the first (273.10(g)(1)(i)(A))."""
        last = self.decided.replace(day=1)
        if self.found["issued_with_next_month"]:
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
        disqualification: the State has to verify that, and everyone in the household reads this."""
        listed = self.found["facts_to_verify"]
        waiting = [fact for fact in listed if fact["fact"] != "disqualifications"]
        if not waiting:
            return self.section("proof")
        things = self._things()
        items = dict.fromkeys(self._to_prove(fact, things) for fact in waiting)
        passages = [self.passage("proof.left_out", items=items), self.passage("proof.again")]
        monthly = self.amount("monthly_allotment")
        proved = Decimal(self.found.get("monthly_allotment_if_verified", monthly))
        if proved != monthly:
            passages.append(
                self.passage("proof.amount", amount=money(proved), monthly=money(monthly))
            )
        return self.section("proof", *passages)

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
        if self.found["reporting"] == "simplified":
            return self.section(
                "reporting",
                self.passage(
                    "reporting.income_over",
                    limit=money(self.found["report_income_over"]),
                    days=count(self.after("snap.reporting.days", "income_over_limit")),
                ),
                self.passage("reporting.winnings", amount=winnings),
                self._interim_report(),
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
        by = int(self.after("snap.certification.deadlines", "apply_again_by_day"))
        return self.section(
            "apply_again",
            self.passage("apply_again.by", end=self.end, date=self.end.replace(day=by)),
        )

    # -- denial ---------------------------------------------------------------------------

    def reasons(self) -> SectionOut:
        passages = [
            self.reason(code, **self._household_figures(code)) for code in self.reason_codes
        ]
        # A TANF-funded service lifts limits only for a household within this one. The trace also
        # has it when nobody has said whether there is such a service, to see if it would help.
        if (
            self.facts["circumstances"]["tanf_funded_service"]
            and "categorical_limit" in self.amounts
        ):
            limit, income = self.amount("categorical_limit"), self.amount("gross_income")
            if income > limit:
                passages.append(
                    self.passage("reasons.service_limit", limit=money(limit), income=money(income))
                )
        return self.section("reasons", *passages)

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
        for person in members:
            if person in until:
                last = date.fromisoformat(until[person])
                passages.append(self.passage("people.until", name=self.names[person], date=last))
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


__all__ = ["KINDS", "Contacts", "SnapNotice", "applied_on", "decided_on"]
