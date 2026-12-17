"""What every notice writer does with its wording: fill in a statement, make it a passage with
the law it rests on, and put passages in sections (#114, #44)."""

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from app.notices import Language, Text, Wording
from app.schemas.notice import LineOut, PassageOut, SectionOut, SourceOut


class Writer:
    """Writes in ``language`` with ``wording``."""

    wording: Wording
    language: Language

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

    def section(self, key: str, *passages: PassageOut, heading: str | None = None) -> SectionOut:
        said = self.say(f"heading.{heading or key}")
        return SectionOut(id=key, heading=said, passages=[*passages])

    def line(self, key: str, value: str, **details: str | date) -> LineOut:
        return LineOut(label=self.say(key, **details), value=value)

    def month(self, month: date) -> str:
        return self.wording.month(self.language, month)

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
