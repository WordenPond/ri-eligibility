"""The mid-certification reminder letter of a household certified as migrant or seasonal
farmworkers (218-RICR-20-00-1 sections 1.7(C)(3), 1.13.1(A)(1)(e); #45): on or about the 15th day
of the 12th month of its certification, it reminds the household to report changes within ten
days, and of which. docs/architecture/snap-recertification.md#the-migrant-reminder-letter

It is written from the decision that sets the period as it stands, and dated the day it is
written.
"""

from datetime import date

from app.models.determinations import Determination
from app.notices import Language, Wording
from app.notices.snap import SnapNotice
from app.params import ParameterSet
from app.schemas.notice import SectionOut


class SnapReminderNotice(SnapNotice):
    """``row``: the decision that stands for the period ending on ``end``. ``dated``: the day the
    letter is written."""

    def __init__(
        self,
        row: Determination,
        names: dict[str, str],
        params: ParameterSet,
        wording: Wording,
        language: Language,
        *,
        end: date,
        dated: date,
    ) -> None:
        super().__init__(row, names, params, wording, language)
        self.kind = "migrant_reminder"
        self.period_end = end
        self.decided = dated  # the date of this letter, and of the figures it uses

    @property
    def end(self) -> date:
        return self.period_end

    def _sections(self) -> list[SectionOut]:
        return [
            self.section("migrant_reminder", self.passage("migrant_reminder.midway", end=self.end)),
            self.reporting(),
            self.help(),
        ]
