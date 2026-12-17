"""The notice of match results from the National Accuracy Clearinghouse (7 CFR 272.18(c)(3)(iii),
#37): docs/architecture/nac.md.

Written from one recorded match and the wording in force on the day it is dated. It says what was
found and when, what to do by when, and what happens if the household does not answer, and never
where the match is: not the other State, nor anything that points to it ((c)(3)(iii)).
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.notices import Language, Text, Wording
from app.schemas.notice import ContactOut, PassageOut, SectionOut, SourceOut


@dataclass(frozen=True)
class NacContacts:
    office_phone: str


class SnapNacNotice:
    """One match while its notice is written. ``person``: whom it is about, by name. ``due``: the
    last day to answer."""

    def __init__(
        self,
        match: dict[str, Any],
        person: str,
        due: date,
        wording: Wording,
        language: Language,
    ) -> None:
        self.match, self.person, self.due = match, person, due
        self.wording, self.language = wording, language

    def say(self, key: str, **details: str) -> str:
        return self.wording.texts[key].say(self.language, **details)

    def _passage(self, key: str, **details: str) -> PassageOut:
        text: Text = self.wording.texts[key]
        sources = [SourceOut(source=c.source, url=str(c.url)) for c in text.cite]
        return PassageOut(text=text.say(self.language, **details), sources=sources)

    def section(self, key: str, *passages: PassageOut) -> SectionOut:
        return SectionOut(id=key, heading=self.say(f"heading.{key}"), passages=[*passages])

    def months(self) -> str:
        """The months of the match in words: "October 2026 and November 2026"."""
        named = [
            self.wording.month(self.language, date.fromisoformat(str(m)))
            for m in sorted(self.match["months"])
        ]
        if len(named) == 1:
            return named[0]
        return self.say("list.and", earlier=", ".join(named[:-1]), last=named[-1])

    def sections(self) -> list[SectionOut]:
        months, due = self.months(), self.wording.day(self.language, self.due)
        return [
            self.section(
                "nac_match",
                self._passage("nac.found", person=self.person, months=months),
                self._passage("nac.nothing_yet"),
            ),
            self.section(
                "nac_respond",
                self._passage("nac.respond", due=due),
                self._passage("nac.if_not", due=due, person=self.person, months=months),
            ),
            self.section("help", self._passage("help.call")),
        ]

    def disclaimers(self) -> list[str]:
        return [self.say("disclaimer"), *([self.say("draft")] if self.wording.draft else [])]

    def title(self) -> str:
        return self.say("title.nac_match")

    def contacts(self, contacts: NacContacts) -> list[ContactOut]:
        return [ContactOut(label=self.say("contact.office"), phone=contacts.office_phone)]


__all__ = ["NacContacts", "SnapNacNotice"]
