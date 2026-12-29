"""Write the notice of a decision on an MSP, EAD, LTSS or MAGI application from a stored
determination (#44): docs/architecture/medicaid-notice.md.

An approval says what the person qualifies for, from when and until when, what it pays for, and
for long-term care what they pay toward it (42 CFR 435.917(b)(1)). A denial says why, with the
rules it rests on (42 CFR 431.210). Both say how to ask for a fair hearing (42 CFR 431.206;
210-RICR-10-05-2). Everything comes from the determination and the figures held when it was
made, so a determination always gives the same notice. The words are in
``api/notices/medicaid/``.

A decision that reduces or ends coverage a person already has on the same application (a
``reduction`` or a ``termination``, from ``app.services.medicaid_changes``) adds the notice of
adverse action: the day the change takes effect, named outright so nobody has to count days, and
that coverage continues unchanged if a hearing is asked for before then (42 CFR 431.206(b)(4),
431.210(e), 431.211, 431.230; 210-RICR-10-05-2 sections 2.1.4(29), 2.2.2). Rhode Island's own
advance-notice period, read from 210-RICR-10-05-2 section 2.2.2(C) table row (f), is longer than
the federal floor: ``medicaid.adverse_action_days`` and its own notes say why. Of the exceptions to
advance notice (42 CFR 431.213) and the fraud-shortened notice (431.214), only a confirmed death
(431.213(a), #52) is detected: its notice says neither when the change could start nor that
coverage goes on during a hearing (431.230(a) applies only after an advance notice). Every other
notice of this kind states the general rule.

A MAGI notice also says what other bases of eligibility there are and how to ask for a decision
on them (42 CFR 435.917(c)), and a MAGI denial or termination where else to look for coverage
(210-RICR-30-00-3 section 3.1.8(A)). Its figures are the household income and size the coverage
group was tested on, read from the stored trace.
"""

from collections.abc import Iterator, Mapping
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.models.determinations import Determination
from app.notices import Language, Wording
from app.notices.snap import Change, Contacts, applied_on, count, decided_on, money
from app.notices.writing import Writer
from app.params import ParameterSet, Unit, format_value
from app.rules import ACCEPTED, Outcome
from app.rules.programs.abd.ead_application import ead_application
from app.rules.programs.ltss.eligibility import ltss_application
from app.rules.programs.magi.application import magi_application
from app.rules.programs.magi.community_engagement import ASKED, DUE, MONTHS, RESULT
from app.rules.programs.magi.coverage import INCOME_OVER
from app.rules.programs.medicaid.death import DECEASED
from app.rules.programs.medicaid.renewal import ASKED as RENEWAL_ASKED
from app.rules.programs.medicaid.renewal import NOT_ANSWERED
from app.rules.programs.msp.application import msp_application
from app.rules.programs.snap.certification import add_months
from app.schemas.notice import ContactOut, LineOut, NoticeKind, NoticeOut, PassageOut, SectionOut
from app.services.determinations import conclusions

# The program a rule decides, by rule id, as the wording names it.
PROGRAMS = {
    msp_application.id: "msp",
    ead_application.id: "ead",
    ltss_application.id: "ltss",
    magi_application.id: "magi",
}
KINDS: dict[Outcome, NoticeKind] = {Outcome.PASS: "approval", Outcome.FAIL: "denial"}
# What a decision concluded that a notice shows as a figure, in this order.
FIGURES = ("countable_income", "ead_income_limit", "penalty_end")
# What a MAGI coverage group was tested on, read from the trace: the household's, or the tax
# family's once its income decided instead (42 CFR 435.603(i)). Name in the trace, then the figure.
MAGI_FIGURES = (("household_income", "magi_income"), ("family_size", "magi_size"))
# What a renewal form asks about, by the open facts of the decision: the first part of a fact's
# name that says what it is about. Anything else is "other information".
NEEDED = (
    ("medical", ("medical_expenses",)),
    ("income", ("income", "wage", "earn", "pay", "amount", "cola", "benefit", "business")),
    ("resources", ("resource", "account", "asset", "savings", "vehicle", "property", "transfer")),
    ("medicare", ("part_a", "part_b", "medicare")),
    ("status", ("immigration", "citizen", "status", "ssn", "qualified", "sponsor")),
    ("disability", ("disab", "blind", "level_of_care", "frail")),
    ("household", ("birth", "age", "relationship", "tax", "family", "pregnan", "spouse", "living")),
)
# Open facts that are about the renewal form itself, not what it asks for.
NOT_ASKED = ("renewal_form_",)
TAX_FAMILY_FIGURES = (
    ("tax_household_income", "magi_tax_income"),
    ("tax_family_size", "magi_tax_size"),
)


def _traced(node: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """Every value used anywhere in a stored trace, from the top down."""
    yield from node["inputs"]
    for child in node["children"]:
        yield from _traced(child)


def traced(row: Determination, name: str) -> Any:
    """The first value called ``name`` in the determination's trace, or None."""
    return next((i["value"] for i in _traced(row.trace) if i["name"] == name), None)


def magi_group(row: Determination) -> str:
    """What the wording calls a MAGI decision's program: its coverage group once one was found,
    or Medicaid."""
    found = conclusions(row).get("coverage_group")
    return f"magi_{found}" if found else "magi"


def _open_facts(trace: Mapping[str, Any], *, unknown: bool) -> list[str]:
    """The facts a stored decision still waits on, read from its trace as ``facts_to_verify``
    reads a live one: what is not verified yet, and, when the decision is unknown, what nobody
    answered. Only undecided steps are followed."""
    accepted = {status.value for status in ACCEPTED}
    names: list[str] = []

    def visit(node: Mapping[str, Any]) -> None:
        if node["outcome"] not in (Outcome.UNKNOWN.value, Outcome.PENDING_VERIFICATION.value):
            return
        for used in node["inputs"]:
            if used["derived_from"]:
                continue
            if used["value"] is None:
                if unknown and node["outcome"] == Outcome.UNKNOWN.value:
                    names.append(str(used["name"]))
            elif used["verify"] and used["verification"] not in accepted:
                names.append(str(used["name"]))
        for child in node["children"]:
            visit(child)

    visit(trace)
    return names


def _needed(fact: str) -> str:
    """What a renewal form asks about for an open fact: the first of ``NEEDED`` its name is
    about, or other information."""
    name = fact.lower()
    return next((what for what, parts in NEEDED if any(p in name for p in parts)), "other")


class MedicaidNotice(Writer):
    """One decision while its notice is being written. ``names``: what to call each person on the
    application, by person id. ``params``: the policy figures as they were held when it was
    decided. ``change``: what it reduces or ends from a person's coverage on the same application,
    from ``app.services.medicaid_changes``, when it does. ``renewed``: the decision that granted
    the period this one renews, for a renewal form (#45)."""

    def __init__(
        self,
        row: Determination,
        names: Mapping[str, str],
        params: ParameterSet,
        wording: Wording,
        language: Language,
        change: Change | None = None,
        renewed: Determination | None = None,
        representative: str | None = None,
    ) -> None:
        self.representative = representative
        self.row, self.names, self.params = row, names, params
        self.wording, self.language = wording, language
        self.change, self.renewed = change, renewed
        self.program = PROGRAMS[row.rule_id]
        self.found: dict[str, Any] = conclusions(row)
        undecided: NoticeKind = "renewal" if self.found.get(RENEWAL_ASKED) else "pending"
        self.kind: NoticeKind = change.kind if change else KINDS.get(row.outcome, undecided)
        self.applied = applied_on(row)
        self.decided = decided_on(row)
        self.month_decided = date.fromisoformat(row.dates["benefit_month"])
        self.name = names[str(row.person_id)]

    def out(self, contacts: Contacts) -> NoticeOut:
        """The whole notice. Raises ``ParameterError`` if a policy figure for what comes after
        the decision was not on record."""
        copy = [self.copy()] if self.representative else []
        sections = [s for s in (*copy, *self._sections()) if s.passages]
        demo = self.row.demo or bool(self.params.drafts_used)
        assert self.row.application_id is not None  # noqa: S101 (only applications have one)
        return NoticeOut(
            determination_id=self.row.id,
            application_id=self.row.application_id,
            kind=self.kind,
            effective_on=self.change.effective if self.change else None,
            waits=self.change is not None and self.change.waits,
            language=self.language,
            wording_version=self.wording.version,
            draft=self.wording.draft,
            demo=demo,
            dated=self.decided,
            addressee=self.representative or self.name,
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
        if self.kind == "pending":
            return [self.decision(), self.community_engagement(), self.help()]
        if self.kind == "renewal":
            # One decision can ask for both, and recording this notice as given starts the days to
            # answer each, so it has to say everything a notice of noncompliance does too.
            return [
                self.decision(),
                self.renewal_form(),
                self.community_engagement(),
                self.help(),
            ]
        if self.kind in ("approval", "reduction"):
            return [
                self.decision(),
                self.coverage(),
                self.share(),
                self.figures(),
                self.community_engagement(),
                self.reporting(),
                self.renewal(),
                self.other_bases(),
                self.hearing(),
                self.help(),
            ]
        return [
            self.decision(),
            self.section("reasons", *(self.reason(c) for c in self.row.reason_codes)),
            self.community_engagement(),
            self.figures(),
            self.other_bases(),
            self.next(),
            self.hearing(),
            self.help(),
        ]

    # -- what it says ---------------------------------------------------------------------

    @property
    def group(self) -> str:
        """What the wording calls the program: an MSP group once one was found."""
        if self.program == "magi":
            return magi_group(self.row)
        found = self.found.get("msp_group") if self.program == "msp" else None
        return str(found) if found else self.program

    @property
    def end(self) -> date:
        """The first day after the period an approval begins."""
        return date.fromisoformat(self.found["period_end"])

    def _program_of(self, row: Determination) -> str:
        """What the wording calls the program a determination gives: an MSP group once one was
        found, or else the program it decided."""
        program = PROGRAMS[row.rule_id]
        if program == "magi":
            return self.say(f"program.{magi_group(row)}")
        found = conclusions(row).get("msp_group") if program == "msp" else None
        return self.say(f"program.{found if found else program}")

    def decision(self) -> SectionOut:
        program = self.say(f"program.{self.group}")
        month = self.month_decided
        if self.kind == "renewal":
            renewed = self._program_of(self.renewed) if self.renewed else program
            said = self.passage(
                "decision.renewal",
                name=self.name,
                program=renewed,
                last=self.month(add_months(month, -1)),
            )
            return self.section("decision", said)
        if self.kind == "pending":
            waits = self.passage(
                "decision.ce_pending", name=self.name, program=program, month=self.month(month)
            )
            return self.section("decision", waits)
        change = self.change
        if change is not None:
            said = self.passage(
                f"decision.{change.kind}",
                name=self.name,
                before=self._program_of(change.before),
                date=change.effective,
            )
        elif self.kind == "denial":
            said = self.passage(
                "decision.denial", name=self.name, program=program, month=self.month(month)
            )
        elif self.end == add_months(month, 1):
            said = self.passage(
                "decision.approval_month", name=self.name, program=program, month=self.month(month)
            )
        else:
            said = self.passage(
                "decision.approval",
                name=self.name,
                program=program,
                start=self.month(month),
                last=self.month(add_months(self.end, -1)),
            )
        passages = [said, self.passage("decision.applied", applied=self.applied)]
        if change is not None and change.kind == "reduction":
            passages.append(self.passage("decision.reduction_to", program=program))
        return self.section("decision", *passages)

    def coverage(self) -> SectionOut:
        if self.program != "magi":
            return self.section(
                "coverage", self.passage(f"coverage.{self.group}"), self.passage("coverage.more")
            )
        passages = [self.passage("coverage.magi")]
        months = self.found.get("continuous_eligibility_months")
        if self.change is None and months:
            # Continuous eligibility for a child, from the date found eligible (SSA 1902(e)(12)).
            passages.append(
                self.passage(
                    "coverage.continuous",
                    months=count(Decimal(months)),
                    start=self.month(self.month_decided),
                )
            )
        return self.section("coverage", *passages, self.passage("coverage.more"))

    def share(self) -> SectionOut:
        """For long-term care, what the person pays toward it in the month decided."""
        if self.program != "ltss":
            return self.section("share")
        amount = self.found.get("patient_share")
        if amount is None:
            return self.section("share", self.passage("share.open"))
        passages = [
            self.passage("share.amount", amount=money(amount))
            if float(amount) > 0
            else self.passage("share.none")
        ]
        carried = self.found.get("medical_expenses_carried_forward")
        if carried is not None and float(carried) > 0:
            passages.append(self.passage("share.carried", amount=money(carried)))
        return self.section("share", *passages)

    def figures(self) -> SectionOut:
        if self.program == "magi":
            return self._magi_figures()
        lines: list[LineOut] = []
        for name in FIGURES:
            value = self.found.get(name)
            if value is None:
                continue
            shown = (
                self.wording.day(self.language, date.fromisoformat(value))
                if name == ("penalty_end")
                else money(value)
            )
            lines.append(self.line(f"figure.{name}", shown))
        if not lines:
            return self.section("figures")
        return self.section("figures", self.passage("figures.intro", lines=lines))

    def _magi_figures(self) -> SectionOut:
        """The household income and size the coverage group was tested on, when income decided
        it: an approval, or a denial because income is over every limit. The tax family's, when
        its income decided instead (``tax_family_fallback``)."""
        if self.kind not in ("approval", "reduction") and INCOME_OVER not in self.row.reason_codes:
            return self.section("figures")
        fallback = bool(self.found.get("tax_family_fallback"))
        lines: list[LineOut] = []
        for name, label in TAX_FAMILY_FIGURES if fallback else MAGI_FIGURES:
            value = traced(self.row, name)
            if value is not None:
                shown = money(value) if label.endswith("income") else count(Decimal(value))
                lines.append(self.line(f"figure.{label}", shown))
        percent = None if fallback else traced(self.row, "percent_fpl")
        if percent is not None:
            ratio = format_value(Unit.RATIO, Decimal(percent) / 100)
            lines.append(self.line("figure.magi_percent_fpl", ratio))
        if not lines:  # pragma: no cover - a decided coverage group always tested income
            return self.section("figures")
        return self.section("figures", self.passage("figures.intro", lines=lines))

    def community_engagement(self) -> SectionOut:
        """What a MAGI decision found about community engagement (42 CFR 435.556(d)) and, when it
        asks for it, everything a notice of noncompliance says (435.558(c)): the months, the
        day to answer by, how to show it or that it does not apply, how to send it, what follows
        for Medicaid and for premium tax credits, and how to apply again."""
        result = self.found.get(RESULT)
        if self.program != "magi" or result is None:
            return self.section("community_engagement")
        months = [
            LineOut(label=self.month(date.fromisoformat(m)), value="")
            for m in self.found.get(MONTHS) or []
        ]
        if result == "excluded":
            return self.section("community_engagement", self.passage("ce.excluded", name=self.name))
        if result == "shown":
            shown = self.passage("ce.shown", name=self.name, lines=months)
            return self.section("community_engagement", shown)
        if result == "not_assessed":
            return self.section(
                "community_engagement", self.passage("ce.not_assessed", name=self.name)
            )
        on = self.month_decided
        if result == "held_harmless":
            through = self.params.get("magi.community_engagement.hold_harmless_through", on)
            held = self.passage(
                "ce.held_harmless",
                name=self.name,
                date=date.fromisoformat(through.text()),
                lines=months,
            )
            return self.section("community_engagement", held, *self._how_to_show(on))
        if not self.found.get(ASKED):  # decided: denied or ended for it
            return self.section(
                "community_engagement",
                self.passage("ce.not_shown", lines=months),
                self.passage("ce.tax_credit"),
                self.passage("ce.reapply"),
            )
        due = self.found.get(DUE)
        if due is None:  # this notice is the first: its days run from its date
            receipt = self.params.get("magi.community_engagement.notice_receipt_days", on)
            days = self.params.get("magi.community_engagement.noncompliance_days", on)
            answer_by = self.decided + timedelta(days=int(receipt.number()) + int(days.number()))
        else:
            answer_by = date.fromisoformat(due)
        enrolled = self.kind != "pending"
        asked = [self.passage("ce.asked", name=self.name, date=answer_by, lines=months)]
        if enrolled:
            asked.append(self.passage("ce.covered"))
        consequence = "ce.consequence_enrolled" if enrolled else "ce.consequence_application"
        return self.section(
            "community_engagement",
            *asked,
            *self._how_to_show(on),
            self.passage("ce.submit"),
            self.passage(consequence, name=self.name),
            self.passage("ce.tax_credit"),
            self.passage("ce.reapply"),
        )

    def _how_to_show(self, on: date) -> list[PassageOut]:
        """How a month is shown or deemed shown, and who is excluded, with the figures and the
        hardships held when it was decided."""
        hours = self.params.get("magi.community_engagement.hours", on).number()
        wage = self.params.get("snap.federal_minimum_wage", on).number()
        seasonal = self.params.get("magi.community_engagement.seasonal_months", on).number()
        age = self.params.get("magi.community_engagement.dependent_child_age", on).number()
        elected = self.params.get("magi.community_engagement.hardship_events", on)
        offered = [
            self.line(f"ce.hardship.{h}", "")
            for h in ("inpatient", "disaster", "high_unemployment", "medical_travel")
            if elected.flag(h)
        ]
        return [
            self.passage(
                "ce.how", hours=count(hours), income=money(hours * wage), seasonal=count(seasonal)
            ),
            self.passage("ce.deemed", lines=offered),
            self.passage("ce.exclusions", age=count(age)),
        ]

    def renewal_form(self) -> SectionOut:
        """The renewal form (42 CFR 435.916(a)(3)): what was used the last time, what is needed,
        by when and how to send it, and what follows if it isn't (435.916(a)(3)(i)-(iv))."""
        passages: list[PassageOut] = []
        if self.renewed is not None:
            before = MedicaidNotice(
                self.renewed, self.names, self.params, self.wording, self.language
            )
            lines = [line for p in before.figures().passages for line in p.lines]
            counted = traced(self.renewed, "countable_income")
            if not lines and counted is not None:  # the SSI method's, from its trace
                lines = [self.line("figure.countable_income", money(counted))]
            if lines:
                passages.append(self.passage("renewal.on_record", lines=lines))
        found = _open_facts(self.row.trace, unknown=self.row.outcome is Outcome.UNKNOWN)
        needed = list(dict.fromkeys(_needed(f) for f in found if not f.startswith(NOT_ASKED)))
        if needed:
            items = [self.say(f"renewal.needed.{n}") for n in needed]
            passages.append(self.passage("renewal.needed", items=items))
        days = self.params.get("medicaid.renewal_response_days", self.decided).number()
        program = self.say(f"program.{self.group}")
        if self.renewed is not None:
            program = self._program_of(self.renewed)
        again = self.params.get("medicaid.reconsideration_days", self.decided).number()
        passages += [
            self.passage(
                "renewal.respond_by",
                date=self.decided + timedelta(days=int(days)),
                days=count(days),
            ),
            self.passage("renewal.how"),
            self.passage("renewal.if_not", program=program),
            self.passage("renewal.reconsideration", days=count(again), program=program),
        ]
        return self.section("renewal_form", *passages)

    def reporting(self) -> SectionOut:
        if self.program == "magi":
            days = self.params.get("magi.report_within_days", self.decided).number()
            return self.section("reporting", self.passage("reporting.magi", days=count(days)))
        days = self.params.get("medicaid.report_within_days", self.decided).number()
        return self.section("reporting", self.passage("reporting.changes", days=count(days)))

    def renewal(self) -> SectionOut:
        """Only for a period that lasts until a renewal, not a single month before the
        application."""
        if self.end == add_months(self.month_decided, 1):
            return self.section("renewal")
        key = "renewal.magi_due" if self.program == "magi" else "renewal.due"
        return self.section("renewal", self.passage(key, date=self.end))

    def other_bases(self) -> SectionOut:
        """For MAGI, the other bases of eligibility, what they give, and how to ask for a
        decision on them (42 CFR 435.917(c)). Read to cover every MAGI notice: the regulation
        names approvals, denials and terminations based on the MAGI standard, and telling every
        MAGI household favors the applicant."""
        if self.program != "magi":
            return self.section("other_bases")
        return self.section(
            "other_bases", self.passage("other_bases.intro"), self.passage("other_bases.ask")
        )

    def next(self) -> SectionOut:
        passages: list[PassageOut] = []
        if NOT_ANSWERED in self.row.reason_codes and self.change is not None:
            # 42 CFR 435.916(a)(3)(iii): counted from the first day without coverage.
            days = self.params.get("medicaid.reconsideration_days", self.decided).number()
            by = self.change.effective + timedelta(days=int(days))
            passages.append(self.passage("next.reconsideration", date=by, days=count(days)))
        if self.program != "magi":
            return self.section("next", *passages, self.passage("next.apply_again"))
        return self.section(
            "next",
            *passages,
            self.passage("next.magi_apply_again"),
            self.passage("next.marketplace"),
        )

    def hearing(self) -> SectionOut:
        limits = self.params.get("medicaid.hearing_days", self.decided)
        within, after = limits.number("request_within"), limits.number("after_mailing")
        last = self.decided + timedelta(days=int(after) + int(within))
        passages: list[PassageOut] = [
            self.passage("hearing.right", days=count(within), after=count(after), date=last)
        ]
        if self.kind == "approval":
            passages.append(self.passage("hearing.benefit_level"))
        # A confirmed death needs no advance notice (42 CFR 431.213(a)), and coverage goes on
        # during a hearing only after one (431.230(a)): neither is said (#52).
        if self.change is not None and DECEASED not in self.row.reason_codes:
            passages.append(self.passage("advance_notice.period", date=self.change.effective))
            continues_until = min(self.change.effective - timedelta(days=1), last)
            passages.append(self.passage("hearing.continue", date=continues_until))
        return self.section(
            "hearing",
            *passages,
            self.passage("hearing.how"),
            self.passage("hearing.representative"),
            self.passage("hearing.legal_help"),
        )

    def copy(self) -> SectionOut:
        """Whose notice this is, for the representative who gets a copy (435.923(b)(3))."""
        whom = self.representative or ""
        return self.section("copy", self.passage("copy", person=self.name, representative=whom))

    def help(self) -> SectionOut:
        return self.section("help", self.passage("help.call"))
