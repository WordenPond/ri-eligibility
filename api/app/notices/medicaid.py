"""The shared fair-hearing and advance-notice framework for a Medicaid determination (42 CFR
431.206, 431.210, 431.211; 210-RICR-10-05-2, #44): docs/architecture/medicaid-notice.md.

Every program decided by the generic ``Determination`` model (MSP, Medicaid for elders and
adults with disabilities, long-term services and supports) shares this framework, because the
fair-hearing and advance-notice rules it writes from are EOHHS-wide, not specific to any one of
them. What is written here is only the shared shape: the decision, a reason section for a
denial, the right to a fair hearing, the advance notice of an adverse action, and whom to call.
Full per-program wording for every reason code (amounts, what was counted, the calculation) is
separate, future work (#44); until then, a denial names its reason code and, if the wording file
has no statement for it yet, says so plainly rather than hiding that the wording is incomplete
(``reasons.unworded``) — a worker or household should never be left thinking a decision has no
reason just because nobody has written the plain-language text for it yet.

Unlike SNAP's notice (``app.notices.snap``), this writer does not read a rule's explanation trace
for amounts or figures: it writes only what 431.210 and 431.211 ask every Medicaid notice to say,
whatever the program. A program's own notice, when one exists, can read the trace for its own
figures and reasons; this framework is what every one of them can share underneath that.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.models.determinations import Determination
from app.notices import Language, Text, Wording
from app.rules import REGISTRY, Outcome
from app.schemas.notice import ContactOut, NoticeKind, NoticeOut, PassageOut, SectionOut, SourceOut

RHODE_ISLAND = ZoneInfo("America/New_York")
# What each decision is told with. There is no "pending" here: only a decided application has a
# notice under this framework (#44; a notice of what is missing, as SNAP has, is out of scope).
KINDS: dict[Outcome, NoticeKind] = {
    Outcome.PASS: "approval",
    Outcome.FAIL: "denial",
}
# 210-RICR-10-05-2 section 2.2.2(C) table row (f): the advance notice period for Medicaid is "10
# days beginning on the fifth day after the date on the notice of intended action". Read plainly,
# that is two periods back to back: 5 days before the 10-day notice period starts, so the action
# does not take effect until at least 15 days after the date of the notice. 42 CFR 431.211 asks
# for 10 days at least; Rhode Island's own rule is the longer of the two, so it is the one used
# here. Neither the 8 exceptions of 431.213 nor the fraud-shortened notice of 431.214 are detected
# by anything in this system yet; this framework states the general rule only.
ADVANCE_NOTICE_DAYS = 15


def applied_on(row: Determination) -> date:
    """The application date, present on every program decided from an application
    (``EvaluationDates.application_date``)."""
    found = row.dates.get("application_date")
    if found is None:  # pragma: no cover (every program this framework covers has one)
        raise ValueError("this determination has no application date")
    return date.fromisoformat(found)


def decided_on(row: Determination) -> date:
    """The day of the decision, which is the date of its notice."""
    return row.created_at.astimezone(RHODE_ISLAND).date()


@dataclass(frozen=True)
class Contacts:
    """Whom to call. Not part of what was decided, so always as it is today."""

    office_phone: str
    legal_aid_name: str
    legal_aid_phone: str


class MedicaidNotice:
    """One decided Medicaid application (MSP, EAD or LTSS) while its notice is being written."""

    def __init__(
        self,
        row: Determination,
        addressee: str,
        wording: Wording,
        language: Language,
    ) -> None:
        self.row, self.addressee = row, addressee
        self.wording, self.language = wording, language
        self.kind: NoticeKind = KINDS[row.outcome]
        self.applied = applied_on(row)
        self.decided = decided_on(row)

    def say(self, key: str, **details: str | date) -> str:
        return self._fill(self.wording.texts[key], details)

    def _fill(self, text: Text, details: dict[str, str | date]) -> str:
        return text.say(
            self.language,
            **{
                name: self.wording.day(self.language, value) if isinstance(value, date) else value
                for name, value in details.items()
            },
        )

    def _passage(self, key: str, **details: str | date) -> PassageOut:
        text = self.wording.texts[key]
        sources = [SourceOut(source=c.source, url=str(c.url)) for c in text.cite]
        return PassageOut(text=self._fill(text, details), sources=sources)

    def _reason_passage(self, code: str) -> PassageOut:
        """What this denial's reason code says, if the wording file has a statement for it yet
        (none does today: full per-reason wording for MSP, EAD and LTSS is future work, #44).
        Otherwise the code itself, named plainly as not yet written up, plus the specific
        regulation the determination's own rule rests on (42 CFR 431.210(c))."""
        if (text := self.wording.reasons.get(code)) is not None:
            sources = [SourceOut(source=c.source, url=str(c.url)) for c in text.cite]
            return PassageOut(text=text.say(self.language), sources=sources, reason_code=code)
        rule = next(
            v for v in REGISTRY.versions(self.row.rule_id) if v.version == self.row.rule_version
        )
        citation = rule.citation.source
        passage = self._passage("reasons.unworded", code=code)
        cited = self._passage("reasons.citation", citation=citation)
        return PassageOut(
            text=f"{passage.text} {cited.text}",
            sources=[*passage.sources, SourceOut(source=citation, url=str(rule.citation.url))],
            reason_code=code,
        )

    def section(self, key: str, *passages: PassageOut, heading: str | None = None) -> SectionOut:
        said = self.say(f"heading.{heading or key}")
        return SectionOut(id=key, heading=said, passages=[*passages])

    def _decision(self) -> SectionOut:
        passage = self._passage(f"decision.{self.kind}", applied=self.applied)
        return self.section("decision", passage)

    def _reasons(self) -> SectionOut:
        passages = [self._reason_passage(code) for code in self.row.reason_codes]
        return self.section("reasons", *passages)

    def _hearing(self) -> SectionOut:
        passages = [self._passage("hearing.right"), self._passage("hearing.how")]
        if self.kind != "approval":
            passages.append(self._passage("hearing.continues"))
            not_before = self.decided + timedelta(days=ADVANCE_NOTICE_DAYS)
            passages.append(self._passage("advance_notice.period", not_before=not_before))
        passages.append(self._passage("hearing.representative"))
        passages.append(self._passage("hearing.legal_help"))
        return self.section("hearing", *passages)

    def _help(self) -> SectionOut:
        return self.section("help", self._passage("help.call"))

    def sections(self) -> list[SectionOut]:
        sections = [self._decision()]
        if self.kind == "denial":
            sections.append(self._reasons())
        sections += [self._hearing(), self._help()]
        return sections

    def title(self) -> str:
        return self.say(f"title.{self.kind}")

    def disclaimers(self) -> list[str]:
        demo = self.row.demo
        return [
            *([self.say("demo")] if demo else []),
            self.say("disclaimer"),
            *([self.say("draft")] if self.wording.draft else []),
        ]

    def contacts(self, contacts: Contacts) -> list[ContactOut]:
        return [
            ContactOut(label=self.say("contact.office"), phone=contacts.office_phone),
            ContactOut(
                label=self.say("contact.legal_aid"),
                name=contacts.legal_aid_name,
                phone=contacts.legal_aid_phone,
            ),
        ]

    def out(self, contacts: Contacts) -> NoticeOut:
        application_id = self.row.application_id
        if application_id is None:  # pragma: no cover (every program this framework covers has one)
            raise ValueError("this determination is not about an application")
        return NoticeOut(
            determination_id=self.row.id,
            application_id=application_id,
            kind=self.kind,
            language=self.language,
            wording_version=self.wording.version,
            draft=self.wording.draft,
            demo=self.row.demo,
            dated=self.decided,
            addressee=self.addressee,
            title=self.title(),
            disclaimers=self.disclaimers(),
            sections=self.sections(),
            contacts=self.contacts(contacts),
        )


__all__ = ["KINDS", "Contacts", "MedicaidNotice", "applied_on", "decided_on"]
