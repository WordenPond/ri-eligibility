"""Sample notices about fair hearings (#47), as ``notice_samples.py`` has for decisions: whole
notices as people would read them, in each language, for whoever reviews the wording.
``test_hearing_notice_words.py`` checks that notices still read exactly like them. After changing
one on purpose, run ``python -m tests.hearing_samples`` in the API container and read what it
changed.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from app.models.hearings import (
    HearingChannel,
    HearingDecision,
    HearingDecisionText,
    HearingNoticeKind,
    HearingOutcome,
    HearingRequest,
    HearingSchedule,
)
from app.notices import Language, Wording, versions
from app.notices.hearing import (
    Appealed,
    HearingContacts,
    HearingDayNotice,
    HearingDecisionNotice,
    HearingWriter,
)
from app.params import ParameterSet
from app.rules import Program
from app.schemas.hearing_notice import HearingNoticeOut
from tests.figures import reviewed_figures
from tests.notice_samples import as_text, path

PARAMS = ParameterSet(reviewed_figures())
WORDING = versions("hearing")[-1]
CONTACTS = HearingContacts(
    "Example Hearing Office (fictional)",
    "2 Example Way, Providence, RI 02900 (fictional)",
    "401-555-0102",
    "Example Legal Aid (fictional)",
    "401-555-0101",
)
APPEALED = {
    Program.SNAP: Appealed(date(2027, 1, 5), date(2027, 1, 1), ("7 CFR 273.9(a)(1)",)),
    Program.MSP: Appealed(date(2027, 1, 5), date(2027, 1, 1), ("42 CFR 435.123",)),
    Program.MAGI_MEDICAID: Appealed(date(2027, 1, 5), date(2027, 1, 1), ("42 CFR 435.119",)),
}
SET = datetime(2027, 1, 20, 15, tzinfo=UTC)
# The hearing officer's words, in each language: what a person would have written and translated.
OFFICER = {
    Language.EN: {
        "facts": (
            "Ana Synthetic lives with two children.\n\n"
            "In January 2027 she earned $400 a week, as her pay stubs show."
        ),
        "conclusions": "The agency counted five weeks of pay. The rule counts the usual month.",
        "evidence": "Four pay stubs, and what Ana Synthetic said at the hearing.",
        "regulations": "7 CFR 273.10(c)(2).",
        "effect": "Your benefits for January are worked out again with four weeks of pay.",
    },
    Language.ES: {
        "facts": (
            "Ana Synthetic vive con dos niños.\n\n"
            "En enero de 2027 ganó $400 por semana, según sus talones de pago."
        ),
        "conclusions": "La agencia contó cinco semanas de pago. La norma cuenta el mes habitual.",
        "evidence": "Cuatro talones de pago y lo que Ana Synthetic dijo en la audiencia.",
        "regulations": "7 CFR 273.10(c)(2).",
        "effect": "Sus beneficios de enero se calculan de nuevo con cuatro semanas de pago.",
    },
}
DISMISSED = {
    Language.EN: "The decision was changed as you asked before the hearing.",
    Language.ES: "La decisión se cambió como usted pidió antes de la audiencia.",
}

Make = Callable[[Language, Wording], HearingWriter]


def _asked(program: Program) -> HearingRequest:
    return HearingRequest(
        id=uuid.UUID(int=1),
        program=program,
        person_id=uuid.UUID(int=2),
        application_id=uuid.UUID(int=3),
        determination_id=uuid.UUID(int=4),
        requested_on=date(2027, 1, 12),
        channel=HearingChannel.PHONE,
        expedited=False,
    )


def _about(program: Program, language: Language, wording: Wording) -> tuple[Any, ...]:
    about = (_asked(program), APPEALED[program], "Ana Synthetic")
    return (*about, PARAMS, wording, language, CONTACTS)


def day(program: Program, representative: str | None = None, hour: int = 15) -> Make:
    schedule = HearingSchedule(
        scheduled_for=datetime(2027, 2, 9, hour, 30, tzinfo=UTC),
        adjustment_conference=False,
        location="3 Example Way, Room 2, Providence (fictional)",
        less_notice=False,
        created_at=SET,
    )
    return lambda language, wording: HearingDayNotice(
        schedule, *_about(program, language, wording), representative=representative
    )


def ended(program: Program, outcome: HearingOutcome, orally: bool | None = None) -> Make:
    changed = outcome in (HearingOutcome.REVERSED, HearingOutcome.MODIFIED)
    decision = HearingDecision(
        outcome=outcome,
        decided_on=date(2027, 2, 16),
        redecide_month=date(2027, 1, 1) if changed else None,
        withdrawn_orally=orally,
        created_at=SET,
    )
    missed = date(2027, 2, 9) if outcome is HearingOutcome.NO_SHOW else None

    def make(language: Language, wording: Wording) -> HearingWriter:
        text = None
        if outcome is HearingOutcome.DISMISSED:
            text = HearingDecisionText(conclusions=DISMISSED[language])
        elif outcome not in (HearingOutcome.WITHDRAWN, HearingOutcome.NO_SHOW):
            text = HearingDecisionText(**OFFICER[language])
        return HearingDecisionNotice(decision, text, missed, *_about(program, language, wording))

    return make


SAMPLES: dict[str, Make] = {
    "hearing-day-snap": day(Program.SNAP),
    "hearing-day-magi": day(Program.MAGI_MEDICAID, hour=18),
    "hearing-day-msp-copy": day(Program.MSP, "Rowan Example, Synthetic Legal Aid"),
    "hearing-upheld-snap": ended(Program.SNAP, HearingOutcome.UPHELD),
    "hearing-upheld-magi": ended(Program.MAGI_MEDICAID, HearingOutcome.UPHELD),
    "hearing-reversed-snap": ended(Program.SNAP, HearingOutcome.REVERSED),
    "hearing-modified-msp": ended(Program.MSP, HearingOutcome.MODIFIED),
    "hearing-withdrawn-snap-by-phone": ended(Program.SNAP, HearingOutcome.WITHDRAWN, True),
    "hearing-withdrawn-msp": ended(Program.MSP, HearingOutcome.WITHDRAWN),
    "hearing-no-show-snap": ended(Program.SNAP, HearingOutcome.NO_SHOW),
    "hearing-dismissed-magi": ended(Program.MAGI_MEDICAID, HearingOutcome.DISMISSED),
}


def out(sample: str, language: Language, wording: Wording = WORDING) -> HearingNoticeOut:
    writer = SAMPLES[sample](language, wording)
    day = isinstance(writer, HearingDayNotice)
    return HearingNoticeOut(
        hearing_id=writer.hearing.id,
        application_id=writer.hearing.application_id,
        kind=HearingNoticeKind.SCHEDULED if day else HearingNoticeKind.DECISION,
        language=language,
        wording_version=wording.version,
        draft=wording.draft,
        demo=False,
        dated=writer.dated,
        addressee=writer.representative or writer.name,
        title=writer.title(),
        disclaimers=writer.disclaimers(demo=False),
        sections=writer.sections(),
        contacts=writer.contacts(),
        copies=[],
    )


def written(sample: str, language: Language) -> str:
    return as_text(out(sample, language))


if __name__ == "__main__":  # pragma: no cover
    for sample in SAMPLES:
        for language in Language:
            path(sample, language).write_text(written(sample, language), encoding="utf-8")
