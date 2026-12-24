"""The notices of MSP, EAD, LTSS and MAGI decisions (#44): what they say, that every word is
there in both languages and is used, and that they say what the law asks for. The samples
themselves are compared in test_notices.py, and the API in each program's tests."""

from datetime import date
from typing import Any

import pytest

from app.models.determinations import Determination
from app.notices import Language, Text
from app.notices.medicaid import PROGRAMS, MedicaidNotice, _needed
from app.params import Provenance
from app.rules import REGISTRY, Program, load_rules
from app.services.determinations import conclusions
from app.services.medicaid_changes import is_worse
from app.services.notices import still_to_ask
from tests.notice_samples import (
    ANN,
    CONTACTS,
    MEDICAID_CHANGES,
    MEDICAID_COPIES,
    MEDICAID_RENEWALS,
    MEDICAID_SAMPLES,
    MEDICAID_WORDING,
    PARAMS,
    medicaid_notice,
)

EN, ES = Language.EN, Language.ES
# A notice of noncompliance decides nothing yet (42 CFR 435.558(a)(1)).
PENDING = ["medicaid-magi-ce-noncompliance"]
APPROVALS = [
    s for s in MEDICAID_SAMPLES if "denied" not in s and "penalty" not in s and s not in PENDING
]
DENIALS = [s for s in MEDICAID_SAMPLES if "denied" in s or "penalty" in s]
# QI and QDWI can't be decided from an application yet: whether someone could get full Medicaid
# is left unknown (msp-application.md). Their words wait for that, as do these reasons.
NOT_YET = {"program.qi", "program.qdwi", "coverage.qi", "coverage.qdwi"} | {
    # Rhode Island doesn't offer the high-unemployment hardship (#46): its words wait for it.
    "ce.hardship.high_unemployment",
    # What a renewal form asks about is said only for what the renewal waits on; the sample waits
    # on income and resources, and test_a_renewal_form_asks_about_what_it_waits_on the rest.
    "renewal.needed.medicare",
    "renewal.needed.status",
    "renewal.needed.disability",
    "renewal.needed.household",
    "renewal.needed.other",
}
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
    # magi.retroactive_month is not part of an application yet: its words wait for it.
    "MAGI-RETRO-NOT-AVAILABLE",
    "MAGI-RETRO-TOO-EARLY",
    "MAGI-RETRO-NO-SERVICES",
    # Verification (#43): no sample's evidence is unproved or contradicted.
    "MAGI-INCOME-NOT-COMPATIBLE",
    "MAGI-INCOME-NOT-VERIFIED",
    "MAGI-IMMIGRATION-STATUS",
    "MAGI-FIVE-YEAR-WAIT",
    "MAGI-STATUS-NOT-VERIFIED",
    # Shown beside a decision that waits for proof of resources or income, never its reason (#43).
    "ABD-RESOURCES-NOT-COMPATIBLE",
    "ABD-INCOME-NOT-COMPATIBLE",
}
MAGI = [s for s in MEDICAID_SAMPLES if "magi" in s and s not in PENDING]


def test_every_reason_these_rules_can_give_has_words_and_no_more() -> None:
    load_rules()
    # msp, abd, ltss, magi, and what they all share (medicaid.renewal_response, #45)
    families = {rule_id.split(".")[0] for rule_id in PROGRAMS} | {"medicaid"}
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
    for make_renewal in MEDICAID_RENEWALS.values():
        row, renewed = make_renewal()
        MedicaidNotice(row, {str(ANN): "A"}, PARAMS, recording, EN, renewed=renewed).out(CONTACTS)
    for make_change in MEDICAID_COPIES.values():
        row, change = make_change()
        copy = MedicaidNotice(row, {str(ANN): "A"}, PARAMS, recording, EN, change, None, "R")
        copy.out(CONTACTS)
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


# -- MAGI (#44) -----------------------------------------------------------------------------


@pytest.mark.parametrize("sample", MAGI)
def test_every_magi_notice_says_how_to_ask_about_other_bases(sample: str) -> None:
    """42 CFR 435.917(c): a decision based on the MAGI standard says what other bases of
    eligibility there are, what they give, and how to ask for a decision on them. Read to cover
    approvals and denials alike, which favors the applicant."""
    out = medicaid_notice(MEDICAID_SAMPLES[sample](), EN)
    [other] = [s for s in out.sections if s.id == "other_bases"]
    assert [p.sources[0].source for p in other.passages] == [
        "42 CFR 435.917(c)(1)",
        "42 CFR 435.917(c)(2)",
    ]
    assert "65 or older, blind or have a disability" in other.passages[0].text
    assert "ask us to decide" in other.passages[1].text


@pytest.mark.parametrize("sample", [s for s in MEDICAID_SAMPLES if "magi" not in s])
def test_notices_decided_by_the_ssi_method_have_no_other_bases(sample: str) -> None:
    out = medicaid_notice(MEDICAID_SAMPLES[sample](), EN)
    assert "other_bases" not in [s.id for s in out.sections]


def test_a_magi_approval_names_the_group_and_what_it_was_tested_on() -> None:
    """The basis of the decision (42 CFR 435.917(b)(1)(i)): the coverage group, and the household
    income and size it was tested on, read from the trace; reporting within 10 days
    (210-RICR-30-00-3 section 3.2.3(A)(2)) and the renewal date (``period_end``)."""
    row = MEDICAID_SAMPLES["medicaid-magi-adult"]()
    out = medicaid_notice(row, EN)
    assert out.title == "Your Medicaid application is approved"
    decision = next(s for s in out.sections if s.id == "decision")
    assert "Medicaid for adults 19 to 64 from December 2026 through November 2027" in (
        decision.passages[0].text
    )
    [figures] = [s for s in out.sections if s.id == "figures"]
    lines = {line.label: line.value for p in figures.passages for line in p.lines}
    assert lines == {
        "Household income we counted, a month": "$1,330",
        "People in the household": "1",
        "That income as a share of the federal poverty level": "100%",
    }
    [reporting] = [s for s in out.sections if s.id == "reporting"]
    assert "within 10 days" in reporting.passages[0].text
    assert reporting.passages[0].sources[0].source == "210-RICR-30-00-3 section 3.2.3(A)(2)"
    [renewal] = [s for s in out.sections if s.id == "renewal"]
    assert "before December 1, 2027" in renewal.passages[0].text
    # Only a child's has continuous eligibility.
    assert not any("12 months from" in p.text for s in out.sections for p in s.passages)


def test_a_childs_notice_says_how_long_continuous_eligibility_lasts() -> None:
    """Social Security Act 1902(e)(12); 210-RICR-30-00-5 section 5.13(C): 12 months, from the
    figure the decision used."""
    row = MEDICAID_SAMPLES["medicaid-magi-child"]()
    assert conclusions(row)["continuous_eligibility_months"] == 12
    for language, said in ((EN, "12 months from December 2026"), (ES, "12 meses a partir de")):
        [coverage] = [s for s in medicaid_notice(row, language).sections if s.id == "coverage"]
        assert any(said in p.text for p in coverage.passages)


def test_the_tax_familys_income_is_shown_when_it_decided() -> None:
    """42 CFR 435.603(i): when the household's income is over every limit and the tax family's
    decides instead, the notice shows the tax family's figures, under their own name."""
    row = MEDICAID_SAMPLES["medicaid-magi-tax-family"]()
    assert conclusions(row)["tax_family_fallback"] is True
    [figures] = [s for s in medicaid_notice(row, EN).sections if s.id == "figures"]
    lines = {line.label: line.value for p in figures.passages for line in p.lines}
    assert lines == {
        "Income of the tax family we counted, a month": "$1,000",
        "People in the tax family": "2",
    }


def test_a_magi_denial_shows_figures_only_when_income_decided_it() -> None:
    over = medicaid_notice(MEDICAID_SAMPLES["medicaid-magi-denied-income"](), EN)
    assert [p.reason_code for s in over.sections if s.id == "reasons" for p in s.passages] == [
        "MAGI-INCOME-OVER"
    ]
    [figures] = [s for s in over.sections if s.id == "figures"]
    assert figures.passages[0].lines[0].value == "$3,000"
    no_group = medicaid_notice(MEDICAID_SAMPLES["medicaid-magi-denied-no-group"](), EN)
    assert [p.reason_code for s in no_group.sections if s.id == "reasons" for p in s.passages] == [
        "MAGI-NO-GROUP"
    ]
    assert "figures" not in [s.id for s in no_group.sections]


@pytest.mark.parametrize("sample", ["medicaid-magi-denied-income", "medicaid-magi-termination"])
def test_a_magi_denial_or_end_says_where_else_to_look(sample: str) -> None:
    """210-RICR-30-00-3 section 3.1.8(A): coverage other than Medicaid is through HealthSource RI.
    The notice points there; it never says an account was sent anywhere (42 CFR 435.1200(e) is
    the agency's to do, and is not built)."""
    if sample in MEDICAID_SAMPLES:
        out = medicaid_notice(MEDICAID_SAMPLES[sample](), EN)
    else:
        row, change = MEDICAID_CHANGES[sample]()
        out = medicaid_notice(row, EN, change)
    [after] = [s for s in out.sections if s.id == "next"]
    assert "HealthSource RI" in after.passages[-1].text
    assert not any("sent" in p.text or "transfer" in p.text for p in after.passages)


def test_a_magi_termination_has_no_coverage_or_renewal() -> None:
    row, change = MEDICAID_CHANGES["medicaid-magi-termination"]()
    out = medicaid_notice(row, EN, change)
    assert (out.kind, out.effective_on, out.waits) == ("termination", date(2027, 1, 1), True)
    ids = [s.id for s in out.sections]
    assert "coverage" not in ids and "renewal" not in ids and "reporting" not in ids
    assert "other_bases" in ids
    decision = next(s for s in out.sections if s.id == "decision")
    assert "no longer qualifies for Medicaid for adults 19 to 64" in decision.passages[0].text


def test_moving_between_magi_groups_takes_nothing_away() -> None:
    """Every MAGI group gives full Medicaid: a later decision in another group is not a
    reduction (42 CFR 431.201), and only a failure ends coverage."""
    groups = ["child", "pregnant", "parent_caretaker_1931", "other_parent_caretaker"]
    for old in [*groups, "expansion_adult"]:
        for new in [*groups, "expansion_adult"]:
            assert not is_worse(Program.MAGI_MEDICAID, new, old)
        assert is_worse(Program.MAGI_MEDICAID, None, old)


# -- Community engagement (#46) -------------------------------------------------------------


def _section(sample: str, language: Language = EN) -> list[str]:
    out = medicaid_notice(MEDICAID_SAMPLES[sample](), language)
    found = [s for s in out.sections if s.id == "community_engagement"]
    return [p.text for s in found for p in s.passages]


def test_a_notice_of_noncompliance_says_what_the_regulation_asks_for() -> None:
    """42 CFR 435.558(c)(1): the months; how to show it, a deemed exception or an exclusion; the
    deadline, 5 days for receipt and 30 to answer; how to send it; what follows for Medicaid and
    premium tax credits; how to apply again; the hardships the State offers."""
    out = medicaid_notice(MEDICAID_SAMPLES["medicaid-magi-ce-noncompliance"](), EN)
    assert out.kind == "pending"
    assert [s.id for s in out.sections] == ["decision", "community_engagement", "help"]
    [engagement] = [s for s in out.sections if s.id == "community_engagement"]
    text = " ".join(p.text for p in engagement.passages)
    assert "by August 16, 2027" in text  # given July 12: received July 17, 30 days to answer
    assert [line.label for line in engagement.passages[0].lines] == ["June 2027"]
    for said in ("80 hours", "$580", "under 19", "does not apply to", "13 or younger"):
        assert said in text
    hardships = [line.label for p in engagement.passages for line in p.lines][1:]
    assert len(hardships) == 3  # inpatient, disaster, medical travel; not high unemployment
    sources = {s.source for p in engagement.passages for s in p.sources}
    assert {"42 CFR 435.907(a)", "Social Security Act 1902(xx)(7)(B)"} <= sources
    assert "deny this coverage" in text and "premium tax credits" in text
    assert "Medicaid continues" not in text


def test_a_renewal_asks_while_coverage_continues() -> None:
    """42 CFR 435.558(a)(3): an enrolled beneficiary stays covered while they answer."""
    text = " ".join(_section("medicaid-magi-ce-renewal"))
    assert "Your Medicaid continues while you do this." in text
    assert "end this coverage" in text and "deny" not in text


def test_a_denial_for_it_gives_the_months_and_no_deadline() -> None:
    out = medicaid_notice(MEDICAID_SAMPLES["medicaid-magi-ce-denied"](), EN)
    assert out.kind == "denial"
    text = " ".join(_section("medicaid-magi-ce-denied"))
    assert "Send us information by" not in text
    assert "premium tax credits" in text and "apply again" in text


@pytest.mark.parametrize(
    ("sample", "code", "en", "es"),
    [
        (
            "medicaid-magi-ce-denied",
            "MAGI-CE-NOT-ANSWERED",
            "We did not get everything we asked for",
            "No recibimos todo lo que pedimos",
        ),
        (
            "medicaid-magi-ce-denied-not-met",
            "MAGI-CE-NOT-MET",
            "does not show enough work or community engagement",
            "no demuestra suficiente trabajo o participación comunitaria",
        ),
        (
            "medicaid-magi-ce-denied-not-shown",  # a month before July 2027
            "MAGI-CE-NOT-SHOWN",
            "We did not get information showing work or community engagement",
            "No recibimos información que demostrara trabajo o participación comunitaria",
        ),
    ],
)
def test_a_denial_says_whether_it_was_not_met_or_not_answered(
    sample: str, code: str, en: str, es: str
) -> None:
    """#364: each has its own reason, in both languages, and never the other's."""
    row = MEDICAID_SAMPLES[sample]()
    assert row.reason_codes == [code]
    for language, said in ((EN, en), (ES, es)):
        out = medicaid_notice(row, language)
        text = " ".join(p.text for s in out.sections for p in s.passages)
        assert said in text


@pytest.mark.parametrize(
    ("sample", "said"),
    [
        ("medicaid-magi-ce-shown", "showed work or community engagement"),
        ("medicaid-magi-ce-excluded", "does not have to show"),
        ("medicaid-magi-ce-held-harmless", "Until June 30, 2027"),
    ],
)
def test_an_approval_says_how_community_engagement_was_decided(sample: str, said: str) -> None:
    """42 CFR 435.556(d): excluded, or shown or deemed for which months."""
    assert said in _section(sample)[0]
    assert _section(sample, ES)


def test_a_decision_before_2027_says_nothing_about_it() -> None:
    assert _section("medicaid-magi-adult") == []


def test_a_renewal_form_says_what_was_used_what_is_needed_and_by_when() -> None:
    """42 CFR 435.916(a)(3)(i): what the agency has, at least 30 days from the date of the form,
    any way of sending it, no interview, and the 90 days after coverage ends (iii)."""
    row, renewed = MEDICAID_RENEWALS["medicaid-msp-renewal-form"]()
    out = medicaid_notice(row, EN, renewed=renewed)
    assert (out.kind, out.waits, out.effective_on) == ("renewal", False, None)
    assert [s.id for s in out.sections] == ["decision", "renewal_form", "help"]
    form = out.sections[1].passages
    assert form[0].lines[0].value == "$1,507.50"  # from the decision that granted the period
    assert form[1].items == [
        "Income, and proof of it",
        "Bank accounts and other resources, and proof of them",
    ]
    assert "by October 15, 2027. That is 30 days" in form[2].text
    cited = {source.source for p in form for source in p.sources}
    assert {"42 CFR 435.916(a)(3)(i)(B)", "42 CFR 435.916(a)(3)(iii)"} <= cited


def test_a_renewal_form_that_asks_for_community_engagement_says_all_of_it() -> None:
    """Giving it starts the days to answer both, and coverage can end for either one, so a person
    asked for both has to read about both (42 CFR 435.558(c), 435.916(a)(3)(i))."""
    row, renewed = MEDICAID_RENEWALS["medicaid-magi-ce-renewal-form"]()
    found = conclusions(row)
    assert found["renewal_form_asked"] and found["community_engagement_asked"]
    out = medicaid_notice(row, EN, renewed=renewed)
    assert out.kind == "renewal"
    assert [s.id for s in out.sections] == [
        "decision",
        "renewal_form",
        "community_engagement",
        "help",
    ]
    alone = medicaid_notice(MEDICAID_SAMPLES["medicaid-magi-ce-renewal"](), EN)
    [said] = [s for s in alone.sections if s.id == "community_engagement"]
    assert out.sections[2] == said  # word for word what the notice of noncompliance says


@pytest.mark.parametrize(
    ("found", "still"),
    [
        ({}, False),
        ({"renewal_form_asked": True}, True),
        ({"renewal_form_asked": True, "renewal_respond_by": "2027-10-01"}, False),
        ({"community_engagement_asked": True}, True),
        (
            {"community_engagement_asked": True, "community_engagement_due": "2027-08-15"},
            False,
        ),
        # Community engagement is asked for after the renewal form was given.
        (
            {
                "renewal_form_asked": True,
                "renewal_respond_by": "2027-10-01",
                "community_engagement_asked": True,
            },
            True,
        ),
    ],
)
def test_what_is_asked_waits_for_a_notice_that_asks_it(found: dict[str, Any], still: bool) -> None:
    inputs = [
        {"name": k, "value": v, "source": "derived", "derived_from": []} for k, v in found.items()
    ]
    assert still_to_ask(Determination(trace={"inputs": inputs})) is still


def test_a_renewal_form_without_the_period_renewed_still_asks() -> None:
    row, _ = MEDICAID_RENEWALS["medicaid-msp-renewal-form"]()
    out = medicaid_notice(row, EN)
    assert out.kind == "renewal"
    assert "Income we counted" not in str(out)  # nothing on record to show
    assert out.sections[0].passages[0].text.startswith("It is time to renew the Qualified")


@pytest.mark.parametrize(
    ("fact", "asked"),
    [
        ("income[0]", "income"),
        ("income_1_wages", "income"),
        ("title_ii_cola", "income"),
        ("resources[0]", "resources"),
        ("part_a", "medicare"),
        ("immigration_status", "status"),
        ("disabled", "disability"),
        ("level_of_care", "disability"),
        ("birth_date", "household"),
        ("relationship[ann]", "household"),
        ("not_otherwise_eligible_for_medicaid", "other"),
    ],
)
def test_a_renewal_form_asks_about_what_it_waits_on(fact: str, asked: str) -> None:
    assert _needed(fact) == asked


def test_a_renewal_not_answered_says_how_long_the_form_can_still_be_sent() -> None:
    row, change = MEDICAID_CHANGES["medicaid-msp-renewal-not-answered"]()
    assert row.reason_codes == ["MEDICAID-RENEWAL-NOT-ANSWERED"]
    out = medicaid_notice(row, EN, change)
    assert (out.kind, out.effective_on) == ("termination", date(2027, 11, 1))
    after = next(s for s in out.sections if s.id == "next")
    assert "by January 30, 2028, 90 days after your coverage ends" in after.passages[0].text
