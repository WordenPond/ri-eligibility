"""The page-token list of the SSI-method decision pages stays current with the rules (#254).

Like SNAP's (``test_snap_vocabulary.py``): the frontend copy
(``frontend/src/determination/ssiRuleTokens.json``) lives in another test container, so this test
checks the committed digest against the live rules, and ``make snap-words`` rewrites both together.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from app.golden import GoldenCase
from app.rules import Criterion, InputUse, Outcome
from app.rules.programs import ssi_vocabulary
from app.rules.vocabulary import _persons_of, _Tokens

DIGEST_FILE = Path(ssi_vocabulary.__file__).with_name("ssi_page_tokens.sha256")


def test_the_committed_digest_matches_the_rules() -> None:
    assert ssi_vocabulary.digest() == DIGEST_FILE.read_text().strip(), (
        "SSI-method page tokens changed; run `make snap-words` to update them and the words test"
    )


def test_the_corpus_covers_every_program() -> None:
    tokens = ssi_vocabulary.page_tokens()
    for step in (
        "medicare_savings_program_application",
        "application_for_medicaid_for_elders_and_adults_with_disabilities",
        "application_for_long_term_services_and_supports",
        "patient_share_of_the_cost_of_care",
        "magi_application_with_community_engagement",
        "month",  # of any month
    ):
        assert step in tokens["steps"]
    assert {"MSP-INCOME-OVER", "LTSS-NOT-THIS-MONTH"} <= set(tokens["reasons"])
    # Floors, so an empty or truncated harvest cannot pass unnoticed.
    assert len(tokens["steps"]) > 50
    assert len(tokens["names"]) > 80
    assert len(tokens["figures"]) > 30


def test_people_and_english_notes_are_no_tokens() -> None:
    tokens = ssi_vocabulary.page_tokens()
    every = {token for group in tokens.values() for token in group}
    assert not every & {"ann", "bo", "dad", "mom", "kid"}
    assert not any("2027" in token for token in every)  # a step of a month has no month in it
    assert "income_explained" in tokens["names"]  # its name has words, its English lines none
    assert not any(choice.startswith("ann_") for choice in tokens["choices"])


def _case(given: dict[str, object]) -> GoldenCase:
    return GoldenCase.model_validate(
        {
            "file": "x.yaml",
            "name": "x",
            "rule": "ltss.application",
            "dates": {"benefit_month": date(2026, 12, 1)},
            "input": given,
            "expect": {"outcome": "pass"},
            "source": {"kind": "regulation", "reference": "x", "url": "https://example.org"},
            "provenance": "llm-draft",
        }
    )


def test_everyone_a_case_names_is_a_person() -> None:
    given = {
        "applicant": "ann",
        "applying": ["ann", "cy"],
        "community_spouse": "bo",
        "people": [{"person": "di"}, {"id": "ed"}],
    }
    assert _persons_of(_case(given)) == {"ann", "bo", "cy", "di", "ed"}


def test_everyone_a_magi_case_names_is_a_person_wherever_it_names_them() -> None:
    given = {
        "applicant": "dad",
        "income": {
            "household": {"applicant": "dad", "people": [{"id": "dad"}, {"id": "kid"}]},
            "income": [{"person": "aunt", "kind": "wages"}],
        },
    }
    assert _persons_of(_case(given)) == {"dad", "kid", "aunt"}


def test_the_whole_of_a_closed_list_is_listed() -> None:
    """Golden cases show some of the exclusions, hardships and statuses; the page can show any."""
    tokens = ssi_vocabulary.page_tokens()
    assert {"postpartum", "disaster", "deferred_action", "full_time"} <= set(tokens["choices"])
    assert "excluded_postpartum" in tokens["names"]
    assert "postpartum" in tokens["steps"]


def _used(name: str, value: object) -> InputUse:
    return InputUse(name=name, value=value, source="derived")


def test_a_numbered_value_is_worded_by_its_list_and_kind() -> None:
    tokens = _Tokens()
    node = Criterion(
        label="Income",
        outcome=Outcome.PASS,
        inputs=(
            _used("income_2_veterans_benefits", 100),
            _used("income_2_monthly", 100),
            _used("expense_1_in_plan", 50),
            _used("works_20_hours", True),
        ),
    )
    tokens.node(node, set())
    assert tokens.names == {"income_n", "income_n_monthly", "expense_n", "works_20_hours"}
    assert tokens.choices == {"in_plan"}  # an income's kind has the words of the form


def test_the_cli_prints_the_tokens_or_the_digest(capsys: pytest.CaptureFixture[str]) -> None:
    ssi_vocabulary.main([])
    assert json.loads(capsys.readouterr().out) == ssi_vocabulary.page_tokens()
    ssi_vocabulary.main(["--sha"])
    assert capsys.readouterr().out.strip() == ssi_vocabulary.digest()
