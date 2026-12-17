"""The shared fair-hearing and advance-notice framework for a Medicaid determination (42 CFR
431.206, 431.210, 431.211; 210-RICR-10-05-2, #44): docs/architecture/medicaid-notice.md.

Every program decided by the generic ``Determination`` model (MSP, Medicaid for elders and
adults with disabilities, long-term services and supports) shares this framework, because the
fair-hearing and advance-notice rules it writes from are EOHHS-wide, not specific to any one of
them. What is written here is only the shared shape: the decision, a reason section for a
denial, the right to a fair hearing, the advance notice of an adverse action, and whom to call.
Full per-program wording for every reason code (amounts, what was counted, the calculation) is
separate, per-program work (#44); until a program's reason code has a statement in the wording
file, a denial still names the code plainly and says the wording is not written yet
(``reasons.unworded``) — a worker or household should never be left thinking a decision has no
reason just because nobody has written the plain-language text for it yet.

Like SNAP's notice (``app.notices.snap``), this writer can read a determination's explanation
trace for the amounts and policy figures a reason needs (``amount``, ``figure`` below). What it
writes on its own, without reading the trace, is only what 431.210 and 431.211 ask every Medicaid
notice to say regardless of program. Turning a trace's figures into words for one program's own
reason codes is that program's own dispatch function (``app.notices.msp`` for MSP and Part D
Extra Help today), called from ``_reason_passage`` by ``row.rule_id``; EAD and LTSS can add their
own the same way, without changing this class.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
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


def reason_paths(row: Determination, code: str) -> list[list[dict[str, Any]]]:
    """Every path from the top of the trace down to a step whose own ``reason_code`` is ``code``,
    each path ending with that step. A trace can have more than one step with the same reason
    code — MSP's ``any_of`` evaluates every coverage group, and more than one can fail on the
    same code (income over its own limit) — so there can be more than one path.

    Each path never crosses into a sibling branch: for MSP's groups, the path to the step that
    failed inside "Qualifying Individuals (QI)" never passes through "Qualified Medicare
    Beneficiaries (QMB)", so it never reads QMB's own, undeemed income or resources where QI's
    deemed figures are what the reason actually rests on (docs/architecture/medicaid-notice.md).
    When a program's own dispatch needs to choose one group's path over another (MSP's income
    reasons: #44), it can look at each path's own step labels to tell them apart."""

    def walk(step: dict[str, Any]) -> Iterator[list[dict[str, Any]]]:
        if step.get("reason_code") == code:
            yield [step]
            return
        for child in step.get("children", ()):
            for below in walk(child):
                yield [step, *below]

    return list(walk(row.trace))


def path_scope(path: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Every amount and policy figure the steps of one path (``reason_paths``) read or derived,
    first occurrence wins, the same rule SNAP's ``worked_out`` uses over its whole trace."""
    amounts: dict[str, Any] = {}
    figures: dict[str, Any] = {}
    for step in path:
        for used in step.get("inputs", ()):
            if used["value"] is not None:
                amounts.setdefault(used["name"], used["value"])
        for figure in step.get("parameters", ()):
            figures.setdefault(figure["parameter_id"], figure["value"])
    return amounts, figures


def reason_scope(row: Determination, code: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Every amount and policy figure a reason code's own step, and the steps on the path to it
    from the top of the trace, read or derived — never a sibling branch's (``reason_paths``).
    When a code has more than one such path (more than one group failed the same way), every
    path's steps are read, first path first; a program whose reason can have more than one such
    path and needs to choose between them (MSP's income reasons) reads ``reason_paths`` itself
    instead of this.

    Scoping to the path to the reason code, rather than a flat whole-tree search, matters because
    MSP's trace can hold two steps for the same name at once: a person's own income or resources,
    and what is deemed with a spouse's added in, for a group that deems and one that does not. A
    flat search would silently take whichever happened to come first in the trace, which is not
    always the one the failing reason rests on."""
    amounts: dict[str, Any] = {}
    figures: dict[str, Any] = {}
    for path in reason_paths(row, code):
        path_amounts, path_figures = path_scope(path)
        for name, value in path_amounts.items():
            amounts.setdefault(name, value)
        for parameter, value in path_figures.items():
            figures.setdefault(parameter, value)
    return amounts, figures


@dataclass(frozen=True)
class Contacts:
    """Whom to call. Not part of what was decided, so always as it is today."""

    office_phone: str
    legal_aid_name: str
    legal_aid_phone: str


# What a program's own dispatch function returns for one reason code: the placeholder details
# its wording statement needs, or ``None`` for a code it does not recognize (the generic
# ``reasons.unworded`` fallback then applies, as it does for every code with no dispatch at all).
ReasonDispatch = Callable[["MedicaidNotice", str], dict[str, str] | None]
# Registered by each program's own notice module (``app.notices.msp`` today), by the ``rule_id``
# of the determination it reads figures for. Keeping this here, rather than on ``MedicaidNotice``
# itself, is what lets EAD and LTSS add their own dispatch later without editing this class.
DISPATCH: dict[str, ReasonDispatch] = {}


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

    def amount(self, code: str, name: str) -> Decimal:
        """An amount named ``name`` on a reason code's own step, or a step on the path to it
        (``reason_scope``), by exact name. Safe whenever that name means the same thing wherever
        it appears on the path (SNAP-style first-occurrence-wins). When more than one group's own
        value could share a name but mean different things at once — MSP's per-group limits, each
        named its own way (``qmb_limit``, ``qi_limit``, ...), are a case this does not help with
        — a program's own dispatch should pick the right path itself (``reason_paths``,
        ``path_scope``), the way ``app.notices.msp._income_over`` does, rather than call this.
        Raises ``KeyError`` if nothing on the path reported it."""
        amounts, _ = reason_scope(self.row, code)
        return Decimal(amounts[name])

    def figure(self, code: str, parameter: str, key: str | None = None) -> Decimal:
        """A policy figure a reason code's own step, or a step on the path to it, used
        (``reason_scope``). The same caveat as ``amount`` applies to a parameter whose value
        differs by which step attached it, rather than always being the one whole table."""
        _, figures = reason_scope(self.row, code)
        value = figures[parameter]
        return Decimal(value[key] if key is not None else value)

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
        """What this denial's reason code says, with the figures the determination's own program
        reads from the trace for it (``DISPATCH``, by ``row.rule_id``), if the wording file has a
        statement for the code (EAD and LTSS's reason codes have none yet, #44). Otherwise the
        code itself, named plainly as not yet written up, plus the specific regulation the
        determination's own rule rests on (42 CFR 431.210(c))."""
        if (text := self.wording.reasons.get(code)) is not None:
            dispatch = DISPATCH.get(self.row.rule_id)
            details = (dispatch(self, code) if dispatch else None) or {}
            sources = [SourceOut(source=c.source, url=str(c.url)) for c in text.cite]
            return PassageOut(
                text=text.say(self.language, **details), sources=sources, reason_code=code
            )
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


__all__ = [
    "DISPATCH",
    "KINDS",
    "Contacts",
    "MedicaidNotice",
    "ReasonDispatch",
    "applied_on",
    "decided_on",
    "path_scope",
    "reason_paths",
    "reason_scope",
]
