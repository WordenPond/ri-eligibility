"""The SNAP page-token list the bilingual words test reads stays current with the rules (#135).

The frontend copy (``frontend/src/determination/snapRuleTokens.json``) and this digest live in
separate test containers, so this test cannot read the frontend copy. It checks the committed
digest against the live rules; a rule that shows a new token changes the digest and fails here,
and ``make snap-words`` rewrites both the digest and the frontend copy together.
"""

import json
from pathlib import Path

import pytest

from app.rules import REGISTRY, Program, load_rules
from app.rules.programs.snap import vocabulary

DIGEST_FILE = Path(vocabulary.__file__).with_name("page_tokens.sha256")


def test_the_committed_digest_matches_the_rules() -> None:
    assert vocabulary.digest() == DIGEST_FILE.read_text().strip(), (
        "SNAP page tokens changed; run `make snap-words` to update them and the words test"
    )


def test_the_tokens_are_stable() -> None:
    assert vocabulary.page_tokens() == vocabulary.page_tokens()


def test_every_declared_reason_code_is_listed() -> None:
    tokens = vocabulary.page_tokens()
    load_rules()
    declared = {c for r in REGISTRY.all() if r.program is Program.SNAP for c in r.reasons}
    assert declared, "no SNAP reason codes are declared"
    assert declared <= set(tokens["reasons"])


def test_the_corpus_is_comprehensive() -> None:
    tokens = vocabulary.page_tokens()
    # Floors, so an empty or truncated harvest cannot pass unnoticed.
    assert len(tokens["steps"]) > 80
    assert len(tokens["figures"]) > 20
    assert len(tokens["names"]) > 80


def test_the_cli_prints_the_tokens_or_the_digest(capsys: pytest.CaptureFixture[str]) -> None:
    vocabulary.main([])
    assert json.loads(capsys.readouterr().out) == vocabulary.page_tokens()
    vocabulary.main(["--sha"])
    assert capsys.readouterr().out.strip() == vocabulary.digest()
