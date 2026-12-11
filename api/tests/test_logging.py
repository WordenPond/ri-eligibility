import json

import pytest

from app.core.logging import REDACTED, configure_logging, get_logger, redact_pii


def test_redacts_sensitive_keys() -> None:
    out = redact_pii(None, "info", {"event": "x", "ssn": "000-12-3456", "first_name": "Ann"})
    assert out["ssn"] == REDACTED
    assert out["first_name"] == REDACTED
    assert out["event"] == "x"


def test_scrubs_ssn_patterns_in_values_and_nested_structures() -> None:
    out = redact_pii(
        None,
        "info",
        {"event": "lookup 900-12-3456 failed", "ctx": {"note": "ref 666123456", "dob": "x"}},
    )
    assert "900-12-3456" not in out["event"]
    assert out["ctx"]["note"] == f"ref {REDACTED}"
    assert out["ctx"]["dob"] == REDACTED


def test_leaves_uuids_and_ids_alone() -> None:
    pid = "3f2b8c1e-9a4d-4e2f-8b1a-0c9d8e7f6a5b"
    out = redact_pii(None, "info", {"event": "ok", "person_id": pid})
    assert out["person_id"] == pid


def test_scrubs_lists_and_tuples_preserving_type() -> None:
    out = redact_pii(
        None,
        "info",
        {"event": "batch", "refs": ["900-12-3456", "ok"], "pair": ("666-01-0001", 3)},
    )
    assert out["refs"] == [REDACTED, "ok"]
    assert out["pair"] == (REDACTED, 3)
    assert isinstance(out["pair"], tuple)


def test_sensitive_key_match_is_case_insensitive() -> None:
    out = redact_pii(None, "info", {"event": "x", "SSN": "1", "ctx": {"Email": "a@b.c"}})
    assert out["SSN"] == REDACTED
    assert out["ctx"]["Email"] == REDACTED


def test_non_string_values_pass_through() -> None:
    out = redact_pii(None, "info", {"event": "x", "count": 3, "flag": None})
    assert out["count"] == 3
    assert out["flag"] is None


def test_configured_json_logger_redacts_end_to_end(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json=True)
    get_logger("t").info("lookup", ssn="900-12-3456", person_id="p-1", note="ref 900123456")
    line = capsys.readouterr().out.strip().splitlines()[-1]
    event = json.loads(line)
    assert event["event"] == "lookup"
    assert event["level"] == "info"
    assert event["ssn"] == REDACTED
    assert event["note"] == f"ref {REDACTED}"
    assert event["person_id"] == "p-1"
    assert "900" not in line.replace(event["timestamp"], "")


def test_configured_console_logger_respects_level(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("WARNING", json=False)
    log = get_logger("t2")
    log.info("hidden_event")
    log.warning("shown_event", ssn="900-12-3456")
    out = capsys.readouterr().out
    assert "shown_event" in out
    assert "hidden_event" not in out
    assert "900-12-3456" not in out
    configure_logging("INFO", json=True)
