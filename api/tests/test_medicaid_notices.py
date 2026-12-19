"""The notices of MSP, EAD and LTSS decisions (#44): what they say, that every word is there in
both languages and is used, and that they say what the law asks for. The samples themselves are
compared in test_notices.py, and the API in each program's tests."""

from datetime import date

import pytest

from app.notices import Language, Text
from app.notices.medicaid import PROGRAMS, MedicaidNotice
from app.params import Provenance
from app.rules import REGISTRY, load_rules
from app.services.determinations import conclusions
from tests.notice_samples import (
    ANN,
    CONTACTS,
    MEDICAID_CHANGES,
    MEDICAID_SAMPLES,
    MEDICAID_WORDING,
    PARAMS,
    medicaid_notice,
)

EN, ES = Language.EN, Language.ES
APPROVALS = [s for s in MEDICAID_SAMPLES if "denied" not in s and "penalty" not in s]
DENIALS = [s for s in MEDICAID_SAMPLES if "denied" in s or "penalty" in s]
# QI and QDWI can't be decided from an application yet: whether someone could get full Medicaid
# is left unknown (msp-application.md). Their words wait for that, as do these reasons.
NOT_YET = {"program.qi", "program.qdwi", "coverage.qi", "coverage.qdwi"}
REASONS_NOT_IN_SAMPLES = {
    "EAD-RECEIVES-SSI",
    "EAD-INCOME-OVER",
    "EAD-NOT-THIS-MONTH",
    "LTSS-NOT-THIS-MONTH",
    "LTSS-INCOME-OVER",
    "LTSS-NO-LEVEL-OF-CARE",
    "MN-SPENDDOWN-NOT-MET",
    "MSP-OTHER-MEDICAID",
    "MSP-QI-CLOSED",
    "MSP-NOT-THIS-MONTH",
    # Shown beside a decision that waits for proof of resources or income, never its reason (#43).
    "ABD-RESOURCES-NOT-COMPATIBLE",
    "ABD-INCOME-NOT-COMPATIBLE",
}


def test_every_reason_these_rules_can_give_has_words_and_no_more() -> None:
    load_rules()
    families = {rule_id.split(".")[0] for rule_id in PROGRAMS}  # msp, abd, ltss
    codes = {code for r in REGISTRY.all() if r.id.split(".")[0] in families for code in r.reasons}
    assert set(MEDICAID_WORDING[-1].reasons) == codes


def test_every_text_is_used_in_a_sample() -> None:
    class Used(dict[str, Text]):
        keys_read: set[str]

        def __getitem__(self, key: str) -> Text:
            self.keys_read.add(key)
            return super().__getitem__(key)

    wording = MEDICAID_WORDING[-1]
    texts, reasons = Used(wording.texts), Used(wording.reasons)
    texts.keys_read, reasons.keys_read = set(), set()
    recording = wording.model_copy(
        update={"texts": texts, "reasons": reasons, "provenance": Provenance.LLM_DRAFT}
    )
    for make in MEDICAID_SAMPLES.values():
        MedicaidNotice(make(), {str(ANN): "A"}, PARAMS, recording, EN).out(CONTACTS)
    for make_change in MEDICAID_CHANGES.values():
        row, change = make_change()
        MedicaidNotice(row, {str(ANN): "A"}, PARAMS, recording, EN, change).out(CONTACTS)
    assert set(wording.texts) - texts.keys_read == NOT_YET
    assert set(wording.reasons) - reasons.keys_read == REASONS_NOT_IN_SAMPLES


@pytest.mark.parametrize("sample", APPROVALS)
def test_an_approval_says_what_the_law_asks_for(sample: str) -> None:
    """42 CFR 435.917(b)(1): the basis and the date, how to report changes, what is covered,
    and the right to appeal what was approved."""
    out = medicaid_notice(MEDICAID_SAMPLES[sample](), EN)
    assert out.kind == "approval"
    ids = [s.id for s in out.sections]
    assert {"decision", "coverage", "reporting", "hearing", "help"} <= set(ids)
    hearing = next(s for s in out.sections if s.id == "hearing")
    assert any("program or the coverage" in p.text for p in hearing.passages)


@pytest.mark.parametrize("sample", DENIALS)
def test_a_denial_says_what_the_law_asks_for(sample: str) -> None:
    """42 CFR 431.210: the action, its reasons, the rules it rests on, and the hearing."""
    out = medicaid_notice(MEDICAID_SAMPLES[sample](), EN)
    assert out.kind == "denial"
    reasons = next(s for s in out.sections if s.id == "reasons")
    assert reasons.passages and all(p.reason_code and p.sources for p in reasons.passages)
    assert "hearing" in [s.id for s in out.sections]


@pytest.mark.parametrize("sample", MEDICAID_SAMPLES)
def test_both_languages_say_the_same_things(sample: str) -> None:
    row = MEDICAID_SAMPLES[sample]()
    english, spanish = medicaid_notice(row, EN), medicaid_notice(row, ES)
    assert [s.id for s in english.sections] == [s.id for s in spanish.sections]
    for a, b in zip(english.sections, spanish.sections, strict=True):
        assert [(p.reason_code, p.sources, len(p.lines)) for p in a.passages] == [
            (p.reason_code, p.sources, len(p.lines)) for p in b.passages
        ]


def test_the_last_day_to_ask_for_a_hearing() -> None:
    """Thirty days, beginning five days after the notice is mailed (210-RICR-10-05-2
    2.2.1(A)(9)): decided on December 14, by January 18."""
    out = medicaid_notice(MEDICAID_SAMPLES["medicaid-ead-approved"](), EN)
    assert out.dated == date(2026, 12, 14)
    hearing = next(s for s in out.sections if s.id == "hearing")
    assert "by January 18, 2027" in hearing.passages[0].text


def test_a_month_before_the_application_has_no_renewal() -> None:
    out = medicaid_notice(MEDICAID_SAMPLES["medicaid-msp-retroactive-month"](), EN)
    assert "renewal" not in [s.id for s in out.sections]
    assert "for September 2026" in out.sections[0].passages[0].text


def test_only_long_term_care_says_what_is_paid_toward_it() -> None:
    shares = {
        sample: [s.id for s in medicaid_notice(make(), EN).sections].count("share")
        for sample, make in MEDICAID_SAMPLES.items()
        if "denied" not in sample and "penalty" not in sample
    }
    assert {s: n for s, n in shares.items() if n} == {
        "medicaid-ltss-share": 1,
        "medicaid-ltss-medical-bills": 1,
        "medicaid-ltss-share-open": 1,
    }


@pytest.mark.parametrize(
    ("language", "label"),
    [
        (EN, "Medicaid can pay for long-term care from"),
        (ES, "Medicaid puede pagar la atención a largo plazo desde"),
    ],
)
def test_a_penalty_says_the_first_day_care_can_be_paid(language: Language, label: str) -> None:
    """``penalty_end`` is the first day after the penalty, the first day services can be paid
    (docs/architecture/ltss.md), so the notice says that day as that, never as the last day of the
    penalty."""
    row = MEDICAID_SAMPLES["medicaid-ltss-in-penalty"]()
    end = date.fromisoformat(conclusions(row)["penalty_end"])
    [figures] = [s for s in medicaid_notice(row, language).sections if s.id == "figures"]
    lines = {line.label: line.value for p in figures.passages for line in p.lines}
    assert lines[label] == MEDICAID_WORDING[-1].day(language, end)


# -- the notice of adverse action (#44) -----------------------------------------------------


def test_a_reduction_names_the_day_it_takes_effect_and_the_new_program() -> None:
    """42 CFR 431.210(e), 431.211: a decision that gives a lesser group says what changes, from
    when, and that it is told at least 10 days (longer in Rhode Island) ahead."""
    row, change = MEDICAID_CHANGES["medicaid-msp-reduction"]()
    out = medicaid_notice(row, EN, change)
    assert out.kind == "reduction"
    assert out.effective_on == change.effective == date(2027, 1, 1)
    assert out.waits is True
    decision = next(s for s in out.sections if s.id == "decision")
    assert "Qualified Medicare Beneficiary" in decision.passages[0].text
    assert "January 1, 2027" in decision.passages[0].text
    assert "Specified Low-Income" in decision.passages[-1].text
    hearing = next(s for s in out.sections if s.id == "hearing")
    assert any(
        "at least 10 days" in p.text and "January 1, 2027" in p.text for p in hearing.passages
    )
    assert any("December 25, 2026" in p.text for p in hearing.passages)


def test_a_termination_names_the_day_it_ends_and_has_no_coverage_or_renewal() -> None:
    row, change = MEDICAID_CHANGES["medicaid-msp-termination"]()
    out = medicaid_notice(row, EN, change)
    assert out.kind == "termination"
    assert out.effective_on == change.effective == date(2027, 1, 1)
    ids = [s.id for s in out.sections]
    assert "coverage" not in ids and "renewal" not in ids and "share" not in ids
    decision = next(s for s in out.sections if s.id == "decision")
    assert "no longer qualifies" in decision.passages[0].text
    assert "January 1, 2027" in decision.passages[0].text
    reasons = next(s for s in out.sections if s.id == "reasons")
    assert reasons.passages and all(p.reason_code for p in reasons.passages)


@pytest.mark.parametrize("sample", MEDICAID_CHANGES)
def test_both_languages_say_the_same_things_about_a_change(sample: str) -> None:
    row, change = MEDICAID_CHANGES[sample]()
    english = medicaid_notice(row, EN, change)
    spanish = medicaid_notice(row, Language.ES, change)
    assert [s.id for s in english.sections] == [s.id for s in spanish.sections]
