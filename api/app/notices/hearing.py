"""Write the notices about a fair hearing (#47): docs/architecture/appeals.md#notices.

``HearingDayNotice`` tells the household when and where its hearing is, and everything it needs to
prepare for it (7 CFR 273.15(l); 42 CFR 431.240(a)(2); 210-RICR-10-05-2 section 2.3.1(B); R.I. Gen.
Laws 42-35-9(b)). ``HearingDecisionNotice`` tells it how the hearing ended, in the hearing officer's
own words where the law asks for the reasons, and how to have a court review it (7 CFR 273.15(q)(3);
42 CFR 431.244(d), (e), 431.245; R.I. Gen. Laws 42-35-12). Only whom to call is as of today: all the
rest follows from what is on record, so a notice is always the same. The words are in
``api/notices/hearing/``.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from app.models.hearings import (
    HearingDecision,
    HearingDecisionText,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.notices import Language, Text, Wording
from app.notices.snap import RHODE_ISLAND
from app.notices.writing import Writer
from app.params import ParameterSet
from app.rules import Program
from app.schemas.notice import ContactOut, PassageOut, SectionOut

# What a hearing is held under (R.I. Gen. Laws 42-35-9(b)(2)).
BOTH = ("210-RICR-10-05-2", "R.I. Gen. Laws 42-35-9")
AUTHORITY = {
    True: ("7 CFR 273.15", "218-RICR-20-00-1 section 1.23", *BOTH),  # SNAP
    False: ("42 CFR 431.200 to 431.250", *BOTH),
}
# The sources of a statement that rest on the other program's rules, by how they begin.
NOT_SNAP, NOT_MEDICAID = ("42 CFR",), ("7 CFR", "218-RICR")
GOOD_CAUSE = ("sudden", "wrong_office", "disability", "illness", "death")


@dataclass(frozen=True)
class HearingContacts:
    """Whom to call or write to. Not part of what is on record, so always as it is today."""

    office_name: str
    office_address: str
    office_phone: str
    legal_aid_name: str
    legal_aid_phone: str


@dataclass(frozen=True)
class Appealed:
    """The decision the hearing is about: its day, its month, and the rules it used."""

    decided: date
    month: date
    rules: tuple[str, ...]


class HearingWriter(Writer):
    """What both notices share. ``name``: the person who asked. ``representative``: whose copy it
    is, if one's."""

    def __init__(
        self,
        hearing: HearingRequest,
        appealed: Appealed,
        name: str,
        params: ParameterSet,
        wording: Wording,
        language: Language,
        contacts: HearingContacts,
        representative: str | None = None,
    ) -> None:
        self.hearing, self.appealed, self.name = hearing, appealed, name
        self.params, self.wording, self.language = params, wording, language
        self.office, self.representative = contacts, representative
        self.snap = hearing.program is Program.SNAP

    def _passage(self, text: Text, details: Mapping[str, str | date], **more: Any) -> PassageOut:
        """Without the sources that are about the other program."""
        other = NOT_SNAP if self.snap else NOT_MEDICAID
        said = super()._passage(text, details, **more)
        mine = [s for s in said.sources if not s.source.startswith(other)]
        return said.model_copy(update={"sources": mine})

    @property
    def program(self) -> str:
        if self.snap:
            return self.say("program.snap")
        msp = self.hearing.program is Program.MSP
        return self.say("program.msp" if msp else "program.medicaid")

    @property
    def reach(self) -> dict[str, Any]:
        """How to reach the hearing office."""
        return {
            "office": self.office.office_name,
            "phone": self.office.office_phone,
            "address": self.office.office_address,
        }

    def figure(self, parameter: str, key: str | None = None) -> int:
        return int(self.params.get(parameter, self.dated).number(key))

    @property
    def dated(self) -> date:
        raise NotImplementedError

    def title(self) -> str:
        raise NotImplementedError

    def _sections(self) -> Iterable[SectionOut]:
        raise NotImplementedError

    def sections(self) -> list[SectionOut]:
        copy = self.section("copy")
        if self.representative:
            copy = self.section(
                "copy", self.passage("copy.for", representative=self.representative, name=self.name)
            )
        return [s for s in (copy, *self._sections(), self.help()) if s.passages]

    def help(self) -> SectionOut:
        return self.section("help", self.passage("help.legal"), self.passage("help.call"))

    def good_causes(self) -> PassageOut:
        items = [self.say(f"good_cause.{cause}") for cause in GOOD_CAUSE]
        return self.passage("good_cause.what", items=items)

    def disclaimers(self, demo: bool) -> list[str]:
        return [
            *([self.say("demo")] if demo else []),
            self.say("disclaimer"),
            *([self.say("draft")] if self.wording.draft else []),
        ]

    def contacts(self) -> list[ContactOut]:
        return [
            ContactOut(
                label=self.say("contact.hearing_office"),
                name=self.office.office_name,
                phone=self.office.office_phone,
            ),
            ContactOut(
                label=self.say("contact.legal_aid"),
                name=self.office.legal_aid_name,
                phone=self.office.legal_aid_phone,
            ),
        ]


class HearingDayNotice(HearingWriter):
    def __init__(self, schedule: HearingSchedule, *about: Any, **more: Any) -> None:
        super().__init__(*about, **more)
        self.schedule = schedule

    @property
    def dated(self) -> date:
        return self.schedule.created_at.astimezone(RHODE_ISLAND).date()

    def title(self) -> str:
        return self.say("title.scheduled")

    def _time(self, moment: datetime) -> str:
        half = "time.am" if moment.hour < 12 else "time.pm"
        return self.say(half, time=f"{(moment.hour - 1) % 12 + 1}:{moment.minute:02}")

    def _sections(self) -> Iterable[SectionOut]:
        at = self.schedule.scheduled_for.astimezone(RHODE_ISLAND)
        assert self.schedule.location is not None  # noqa: S101 (the service asks for it first)
        yield self.section(
            "when",
            self.passage("when.hearing", date=at.date(), time=self._time(at)),
            self.passage("when.place", place=self.schedule.location),
            self.passage("when.changed"),
        )
        yield self.section(
            "about",
            self.passage(
                "about.decision",
                requested=self.hearing.requested_on,
                decided=self.appealed.decided,
                program=self.program,
                month=self.month(self.appealed.month),
            ),
            self.passage("about.rules", items=self.appealed.rules),
            self.passage("about.authority", items=AUTHORITY[self.snap]),
        )
        postpone = []
        if self.snap:
            days = str(self.figure("snap.hearing.postponement_days"))
            postpone.append(self.passage("absent.postpone", days=days))
        yield self.section(
            "absent",
            self.passage("absent.call", **self.reach),
            *postpone,
            self.passage("absent.dismissed"),
            self.good_causes(),
        )
        hours = str(self.figure("hearing.notice_days", "file_hours"))
        yield self.section(
            "rights",
            self.passage("rights.file", hours=hours),
            self.passage("rights.free_copy" if self.snap else "rights.packet"),
            self.passage("rights.represent"),
            self.passage("rights.evidence"),
            self.passage("rights.question"),
            self.passage("rights.telephone"),
            self.passage("rights.access"),
            self.passage("rights.withdraw"),
        )
        magi = self.hearing.program is Program.MAGI_MEDICAID
        yield self.section(
            "how",
            self.passage("how.officer"),
            self.passage("how.decision"),
            *([self.passage("how.others")] if magi else []),
        )


class HearingDecisionNotice(HearingWriter):
    """``text``: what the hearing officer wrote, in the notice's language; needed for a decision on
    the merits and for a dismissal that is not a no-show. ``held``: the day the hearing was set
    for, for a no-show."""

    def __init__(
        self,
        decision: HearingDecision,
        text: HearingDecisionText | None,
        held: date | None,
        *about: Any,
        **more: Any,
    ) -> None:
        super().__init__(*about, **more)
        self.decision, self.text, self.held = decision, text, held

    @property
    def dated(self) -> date:
        return self.decision.decided_on

    def title(self) -> str:
        outcome = self.decision.outcome
        if outcome is HearingOutcome.WITHDRAWN:
            return self.say("title.withdrawn")
        if outcome in (HearingOutcome.DISMISSED, HearingOutcome.NO_SHOW):
            return self.say("title.dismissed")
        return self.say("title.decided")

    def _said(self, part: str) -> SectionOut:
        """A part of what the hearing officer wrote, a passage for each paragraph."""
        said = getattr(self.text, part, None) or ""
        paragraphs = [" ".join(p.split()) for p in said.split("\n\n")]
        return self.section(part, *(PassageOut(text=p, sources=[]) for p in paragraphs if p))

    def _sections(self) -> Iterable[SectionOut]:
        outcome = self.decision.outcome
        about: dict[str, Any] = {
            "date": self.decision.decided_on,
            "decided": self.appealed.decided,
            "program": self.program,
        }
        if outcome is HearingOutcome.WITHDRAWN:
            yield self._withdrawn(about)
            return
        if outcome in (HearingOutcome.DISMISSED, HearingOutcome.NO_SHOW):
            yield from self._dismissed(about)
        else:
            month = self.month(self.appealed.month)
            yield self.section("outcome", self.passage(f"outcome.{outcome}", month=month, **about))
            for part in ("effect", "facts", "conclusions", "evidence", "regulations"):
                yield self._said(part)
            yield self.section("next", *self._next())
        days = self.figure("hearing.review_days", "reconsider")
        by = self.dated + timedelta(days=days)
        yield self.section("reconsider", self.passage("reconsider.how", days=str(days), date=by))
        days = self.figure("hearing.review_days", "court")
        by = self.dated + timedelta(days=days)
        yield self.section(
            "review",
            self.passage("review.right"),
            self.passage("review.how", days=str(days), date=by),
            self.passage("review.serve"),
        )

    def _withdrawn(self, about: dict[str, Any]) -> SectionOut:
        passages = [
            self.passage("withdrawn.confirmed", requested=self.hearing.requested_on, **about)
        ]
        if self.snap and self.decision.withdrawn_orally:
            days = str(self.figure("snap.hearing.withdrawal_days", "reinstate"))
            passages.append(self.passage("withdrawn.reinstate", days=days, **self.reach))
        else:
            passages.append(self.passage("withdrawn.new"))
        return self.section("withdrawn", *passages)

    def _dismissed(self, about: dict[str, Any]) -> Iterable[SectionOut]:
        if self.decision.outcome is HearingOutcome.DISMISSED:
            yield self.section("dismissed", self.passage("dismissed.other", **about))
            yield self._said("conclusions")
            return
        assert self.held is not None  # noqa: S101 (the service asks for it first)
        yield self.section("dismissed", self.passage("dismissed.no_show", held=self.held, **about))
        yield self.section(
            "good_cause", self.passage("good_cause.tell", **self.reach), self.good_causes()
        )

    def _next(self) -> Iterable[PassageOut]:
        program = "snap" if self.snap else "medicaid"
        if self.decision.outcome is HearingOutcome.UPHELD:
            yield self.passage(f"next.{program}_upheld")
            return
        assert self.decision.redecide_month is not None  # noqa: S101 (a reversal names one)
        yield self.passage("next.redecide", month=self.month(self.decision.redecide_month))
        yield self.passage(f"next.{program}_owed")


__all__ = ["Appealed", "HearingContacts", "HearingDayNotice", "HearingDecisionNotice"]
