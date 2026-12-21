"""The notice of missed interview (7 CFR 273.2(e)(3), 273.14(b)(3)(iii); 218-RICR-20-00-1 section
1.3.4(A)(1); #45): the household missed its interview on this day, setting a new time is its to do,
and from when the application can be denied if it does not get in touch.
docs/architecture/snap-determination.md#the-interview

It is written from the application's latest decision and dated the day it is written.
"""

from datetime import date

from app.models.determinations import Determination
from app.notices import Language, Wording
from app.notices.snap import SnapNotice
from app.params import ParameterSet
from app.schemas.notice import SectionOut


class SnapMissedInterviewNotice(SnapNotice):
    """``row``: the application's latest decision. ``missed_on``: the day of the interview it
    missed. ``dated``: the day the notice is written. ``due``: the day to get in touch by.
    ``deny_on``: from when the application can be denied if the household does not. ``day_30``:
    the 30th day after it applied, when the month of application is at stake because ``due``
    comes before it (not when it applied again before its period ended)."""

    def __init__(
        self,
        row: Determination,
        names: dict[str, str],
        params: ParameterSet,
        wording: Wording,
        language: Language,
        *,
        missed_on: date,
        dated: date,
        due: date,
        deny_on: date,
        day_30: date | None,
    ) -> None:
        super().__init__(row, names, params, wording, language)
        self.kind = "missed_interview"
        self.missed_on, self.denied_from, self.day_30 = missed_on, deny_on, day_30
        self.call_by = due
        self.decided = dated  # the date of this notice, and of the figures it uses

    def _sections(self) -> list[SectionOut]:
        passages = [
            self.passage("missed_interview.missed", date=self.missed_on),
            self.passage("missed_interview.reschedule", date=self.call_by),
        ]
        if self.day_30 is not None:
            month = self.month(self.applied.replace(day=1))
            passages.append(self.passage("missed_interview.late", date=self.day_30, month=month))
        passages.append(self.passage("missed_interview.denial", date=self.denied_from))
        return [self.section("missed_interview", *passages), self.help()]
