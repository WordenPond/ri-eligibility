"""Write the notice of a decision on an MSP, EAD or LTSS application from a stored determination
(#44): docs/architecture/medicaid-notice.md.

An approval says what the person qualifies for, from when and until when, what it pays for, and
for long-term care what they pay toward it (42 CFR 435.917(b)(1)). A denial says why, with the
rules it rests on (42 CFR 431.210). Both say how to ask for a fair hearing (42 CFR 431.206;
210-RICR-10-05-2). Everything comes from the determination and the figures held when it was
made, so a determination always gives the same notice. The words are in
``api/notices/medicaid/``.

A decision that reduces or ends coverage needs a notice given ten days before (42 CFR 431.211)
and isn't written here yet: such a decision changes nothing (``ssi_eligibility``).
"""

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from app.models.determinations import Determination
from app.notices import Language, Wording
from app.notices.snap import Contacts, applied_on, count, decided_on, money
from app.notices.writing import Writer
from app.params import ParameterSet
from app.rules import Outcome
from app.rules.programs.abd.ead_application import ead_application
from app.rules.programs.ltss.eligibility import ltss_application
from app.rules.programs.msp.application import msp_application
from app.rules.programs.snap.certification import add_months
from app.schemas.notice import ContactOut, LineOut, NoticeKind, NoticeOut, PassageOut, SectionOut
from app.services.determinations import conclusions

# The program a rule decides, by rule id, as the wording names it.
PROGRAMS = {msp_application.id: "msp", ead_application.id: "ead", ltss_application.id: "ltss"}
KINDS: dict[Outcome, NoticeKind] = {Outcome.PASS: "approval", Outcome.FAIL: "denial"}
# What a decision concluded that a notice shows as a figure, in this order.
FIGURES = ("countable_income", "ead_income_limit", "penalty_end")


class MedicaidNotice(Writer):
    """One decision while its notice is being written. ``names``: what to call each person on the
    application, by person id. ``params``: the policy figures as they were held when it was
    decided."""

    def __init__(
        self,
        row: Determination,
        names: Mapping[str, str],
        params: ParameterSet,
        wording: Wording,
        language: Language,
    ) -> None:
        self.row, self.names, self.params = row, names, params
        self.wording, self.language = wording, language
        self.kind = KINDS[row.outcome]
        self.program = PROGRAMS[row.rule_id]
        self.found: dict[str, Any] = conclusions(row)
        self.applied = applied_on(row)
        self.decided = decided_on(row)
        self.month_decided = date.fromisoformat(row.dates["benefit_month"])
        self.name = names[str(row.person_id)]

    def out(self, contacts: Contacts) -> NoticeOut:
        """The whole notice. Raises ``ParameterError`` if a policy figure for what comes after
        the decision was not on record."""
        sections = [s for s in self._sections() if s.passages]
        demo = self.row.demo or bool(self.params.drafts_used)
        assert self.row.application_id is not None  # noqa: S101 (only applications have one)
        return NoticeOut(
            determination_id=self.row.id,
            application_id=self.row.application_id,
            kind=self.kind,
            language=self.language,
            wording_version=self.wording.version,
            draft=self.wording.draft,
            demo=demo,
            dated=self.decided,
            addressee=self.name,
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
        if self.kind == "approval":
            return [
                self.decision(),
                self.coverage(),
                self.share(),
                self.figures(),
                self.reporting(),
                self.renewal(),
                self.hearing(),
                self.help(),
            ]
        return [
            self.decision(),
            self.section("reasons", *(self.reason(c) for c in self.row.reason_codes)),
            self.figures(),
            self.section("next", self.passage("next.apply_again")),
            self.hearing(),
            self.help(),
        ]

    # -- what it says ---------------------------------------------------------------------

    @property
    def group(self) -> str:
        """What the wording calls the program: an MSP group once one was found."""
        found = self.found.get("msp_group") if self.program == "msp" else None
        return str(found) if found else self.program

    @property
    def end(self) -> date:
        """The first day after the period an approval begins."""
        return date.fromisoformat(self.found["period_end"])

    def decision(self) -> SectionOut:
        program = self.say(f"program.{self.group}")
        month = self.month_decided
        if self.kind == "denial":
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
        return self.section(
            "decision", said, self.passage("decision.applied", applied=self.applied)
        )

    def coverage(self) -> SectionOut:
        return self.section(
            "coverage", self.passage(f"coverage.{self.group}"), self.passage("coverage.more")
        )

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

    def reporting(self) -> SectionOut:
        days = self.params.get("medicaid.report_within_days", self.decided).number()
        return self.section("reporting", self.passage("reporting.changes", days=count(days)))

    def renewal(self) -> SectionOut:
        """Only for a period that lasts until a renewal, not a single month before the
        application."""
        if self.end == add_months(self.month_decided, 1):
            return self.section("renewal")
        return self.section("renewal", self.passage("renewal.due", date=self.end))

    def hearing(self) -> SectionOut:
        limits = self.params.get("medicaid.hearing_days", self.decided)
        within, after = limits.number("request_within"), limits.number("after_mailing")
        last = self.decided + timedelta(days=int(after) + int(within))
        passages: list[PassageOut] = [
            self.passage("hearing.right", days=count(within), after=count(after), date=last)
        ]
        if self.kind == "approval":
            passages.append(self.passage("hearing.benefit_level"))
        return self.section(
            "hearing",
            *passages,
            self.passage("hearing.how"),
            self.passage("hearing.representative"),
            self.passage("hearing.legal_help"),
        )

    def help(self) -> SectionOut:
        return self.section("help", self.passage("help.call"))
