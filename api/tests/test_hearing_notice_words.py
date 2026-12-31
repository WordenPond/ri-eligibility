"""The words of the notices about a fair hearing (#47): docs/architecture/appeals.md#notices."""

import pytest

from app.notices import Language, Text
from tests.hearing_samples import SAMPLES, WORDING, out, written
from tests.notice_samples import path

EN = Language.EN


@pytest.mark.parametrize("language", Language)
@pytest.mark.parametrize("sample", SAMPLES)
def test_the_samples_read_exactly_as_reviewed(sample: str, language: Language) -> None:
    """After a change made on purpose: ``python -m tests.hearing_samples``."""
    assert written(sample, language) == path(sample, language).read_text()


def test_every_text_is_used_in_a_sample() -> None:
    class Used(dict[str, Text]):
        keys_read: set[str]

        def __getitem__(self, key: str) -> Text:
            self.keys_read.add(key)
            return super().__getitem__(key)

    texts = Used(WORDING.texts)
    texts.keys_read = set()
    recording = WORDING.model_copy(update={"texts": texts})
    for sample in SAMPLES:
        out(sample, EN, recording)
    assert set(WORDING.texts) - texts.keys_read == {"demo"}  # tested with the API


@pytest.mark.parametrize("sample", SAMPLES)
def test_a_notice_cites_only_the_rules_of_its_program(sample: str) -> None:
    notice = out(sample, EN)
    cited = [s.source for part in notice.sections for p in part.passages for s in p.sources]
    assert cited
    other = ("42 CFR",) if "snap" in sample else ("7 CFR", "218-RICR")
    assert not [source for source in cited if source.startswith(other)]


@pytest.mark.parametrize("sample", [s for s in SAMPLES if "day" in s])
def test_the_day_is_told_with_all_the_law_asks_for(sample: str) -> None:
    """7 CFR 273.15(l)(1)-(4); 42 CFR 431.240(a)(2); 210-RICR-10-05-2 section 2.3.1(B), (Q)."""
    said = written(sample, EN)
    for words in (
        "February 9, 2027",
        "Room 2",
        "401-555-0102",  # whom to tell if one can't come
        "will be dismissed",
        "at least 72 hours",
        "interpreter",
        "Free legal help",
        "R.I. Gen. Laws 42-35-9",
    ):
        assert words in said
    assert ("put off once, by 30 days" in said) is ("snap" in sample)


def test_a_paragraph_the_officer_wrote_stays_a_paragraph() -> None:
    [facts] = [s for s in out("hearing-reversed-snap", EN).sections if s.id == "facts"]
    assert [p.text for p in facts.passages] == [
        "Ana Synthetic lives with two children.",
        "In January 2027 she earned $400 a week, as her pay stubs show.",
    ]
    assert not any(p.sources for p in facts.passages)
