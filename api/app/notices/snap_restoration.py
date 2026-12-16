"""The notice of a check for SNAP benefits lost in a past month (7 CFR 273.17(f); 218-RICR-20-00-1
section 1.19(H), #171): docs/architecture/snap-restoration.md.

Written straight from a stored ``RestorationRecord``, the same every time: nothing here is read
from the two determinations it compares beyond their outcome and amounts, already copied onto the
record when it was made. Uses the ``snap`` wording file, in force on the day the check was made,
so it never changes after the fact either.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.models.restoration import RestorationRecord
from app.notices import Language, Text, Wording
from app.params import Unit, format_value
from app.schemas.notice import ContactOut, PassageOut, SectionOut, SourceOut
from app.services.snap_restoration import NOT_RESTORABLE

# The passage that says why, by the record's ``reason`` (docs/architecture/snap-restoration.md).
NOT_RESTORED_KEY = {"outside_lookback": "restoration.outside_lookback"}
RESTORED_KEY = {
    "reversed_disqualification": "restoration.disqualification_reversed",
    "late_on_reported_change": "restoration.late_action",
    "agency_error": "restoration.agency_error",
}


@dataclass(frozen=True)
class RestorationContacts:
    office_phone: str


def money(amount: Decimal) -> str:
    return format_value(Unit.USD, amount)


class SnapRestorationNotice:
    """One restoration record while its notice is being written. ``month_name``: the benefit
    month, already said in words (``Wording.month``). ``addressee``: who applied, by name."""

    def __init__(
        self,
        row: RestorationRecord,
        month_name: str,
        addressee: str,
        wording: Wording,
        language: Language,
    ) -> None:
        self.row, self.month_name, self.addressee = row, month_name, addressee
        self.wording, self.language = wording, language

    def say(self, key: str, **details: str) -> str:
        return self.wording.texts[key].say(self.language, **details)

    def _passage(self, key: str, **details: str) -> PassageOut:
        text: Text = self.wording.texts[key]
        sources = [SourceOut(source=c.source, url=str(c.url)) for c in text.cite]
        return PassageOut(text=text.say(self.language, **details), sources=sources)

    def section(self, key: str, *passages: PassageOut) -> SectionOut:
        return SectionOut(id=key, heading=self.say(f"heading.{key}"), passages=[*passages])

    def sections(self) -> list[SectionOut]:
        row = self.row
        month = self.month_name
        if row.reason in NOT_RESTORABLE:
            key = NOT_RESTORED_KEY.get(row.reason, "restoration.not_restored")
            outside = row.reason == "outside_lookback"
            details = {"months": str(row.lookback_months)} if outside else {}
            return [self.section("restoration", self._passage(key, month=month, **details))]
        key = RESTORED_KEY[row.reason]
        return [
            self.section(
                "restoration",
                self._passage(key, month=month),
                self._passage(
                    "restoration.amount",
                    month=month,
                    actual=money(row.actual_amount),
                    correct=money(row.correct_amount),
                    restored=money(row.restored_amount),
                ),
                self._passage("restoration.lump_sum"),
            )
        ]

    def disclaimers(self) -> list[str]:
        """``row.demo`` is known for good (it marks a figure nobody has reviewed yet, #136); the
        wording's own ``draft`` state can still change later, so it is said separately."""
        return [
            *([self.say("demo")] if self.row.demo else []),
            self.say("disclaimer"),
            *([self.say("draft")] if self.wording.draft else []),
        ]

    def title(self) -> str:
        key = "title.restoration.restored" if self.row.restorable else "title.restoration.none"
        return self.say(key)

    def contacts(self, contacts: RestorationContacts) -> list[ContactOut]:
        return [ContactOut(label=self.say("contact.office"), phone=contacts.office_phone)]


__all__ = ["RestorationContacts", "SnapRestorationNotice", "money"]
