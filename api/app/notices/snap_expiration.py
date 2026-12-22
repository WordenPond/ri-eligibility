"""The notice of expiration of a SNAP certification period (7 CFR 273.14(b)(1); 218-RICR-20-00-1
section 1.7(C); #45): when the period ends, by when to apply again to keep the benefits without a
break, what follows from applying late, how and where to apply, the interview and the proof, and
the right to a fair hearing. docs/architecture/snap-recertification.md

It is written from the decision that sets the period as it stands, and dated the day it is
written: the period's end and the day to apply by follow from that decision, the words from the
wording in force that day.
"""

from datetime import date, timedelta

from app.models.determinations import Determination
from app.notices import Language, Wording
from app.notices.snap import SnapNotice, count
from app.params import ParameterSet
from app.rules.programs.snap.certification import add_months
from app.schemas.notice import SectionOut
from app.services.determinations import conclusions


def window(params: ParameterSet, end: date, on: date, *, esap: bool = False) -> tuple[date, date]:
    """The first and the last day on which the notice of expiration of a period ending on ``end``
    may be given (273.14(b)(1)(i)), with the figures in force ``on``. ``esap``: an Elderly
    Simplified Application Project household's combined notice and renewal form, also no earlier
    than ``snap.certification.esap_expiration_notice`` days before the end (218-RICR-20-00-1
    section 1.24.9(A))."""
    last_month = end.replace(day=1)
    before = params.get("snap.certification.expiration_notice", on).number(
        "months_before_last_month"
    )
    first = add_months(last_month, -int(before))
    if esap:
        days = params.get("snap.certification.esap_expiration_notice", on).number("days_before_end")
        first = max(first, end - timedelta(days=int(days)))
    return first, last_month - timedelta(days=1)


def esap(row: Determination) -> bool:
    """Whether the decision that sets a period certified the household for the Elderly
    Simplified Application Project (218-RICR-20-00-1 section 1.24)."""
    return conclusions(row).get("certification_type") == "esap"


class SnapExpirationNotice(SnapNotice):
    """``row``: the decision that stands for the period ending on ``end``. ``dated``: the day the
    notice is written. ``address``: where the SNAP office takes applications
    (273.14(b)(1)(ii)(F))."""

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
        address: str,
    ) -> None:
        super().__init__(row, names, params, wording, language)
        self.kind = "expiration"
        self.esap = esap(row)
        if self.esap:  # the combined notice and renewal form (RICR 1.24.9(A))
            self.title_key = "title.expiration_esap"
        self.period_end, self.address = end, address
        self.decided = dated  # the date of this notice, and of the figures it uses

    @property
    def end(self) -> date:
        return self.period_end

    def _sections(self) -> list[SectionOut]:
        by = int(self.after("snap.certification.deadlines", "apply_again_by_day"))
        apply_by = self.end.replace(day=by)
        if self.esap:
            return self._esap_sections(apply_by)
        return [
            self.section(
                "expiration",
                self.passage("expiration.ends", end=self.end),
                self.passage("expiration.apply_by", date=apply_by, end=self.end),
                self.passage("expiration.late", date=apply_by, end=self.end),
            ),
            self.section(
                "expiration_how",
                self.passage("expiration.form"),
                self.passage("expiration.where", address=self.address),
                self.passage("expiration.ssi"),
            ),
            self.section("expiration_interview", self.passage("expiration.interview")),
            self.section("hearing", self.passage("expiration.hearing")),
            self.help(),
        ]

    def _esap_sections(self, apply_by: date) -> list[SectionOut]:
        """The combined notice of expiration and renewal form of an Elderly Simplified
        Application Project household (218-RICR-20-00-1 sections 1.7(C)(4), 1.24.9(A)): the form
        to return, that its benefits end if it doesn't, that no interview is needed unless one of
        section 1.24.4(A)'s reasons applies, and to report changes meanwhile (section 1.24.7)."""
        days = count(self.after("snap.reporting.days", "change"))
        return [
            self.section(
                "expiration",
                self.passage("expiration.esap_ends", end=self.end),
                self.passage("expiration.esap_form", date=apply_by, end=self.end),
                self.passage("expiration.late", date=apply_by, end=self.end),
            ),
            self.section(
                "expiration_how",
                self.passage("expiration.where", address=self.address),
                self.passage("expiration.ssi"),
            ),
            self.section(
                "expiration_interview",
                self.passage("expiration.esap_interview"),
                self.passage("expiration.esap_proof"),
            ),
            self.section("expiration_changes", self.passage("expiration.esap_changes", days=days)),
            self.section("hearing", self.passage("expiration.hearing")),
            self.help(),
        ]
