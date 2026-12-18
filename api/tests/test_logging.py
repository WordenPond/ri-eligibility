import ast
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

import app
from app.core.logging import REDACTED, configure_logging, get_logger, redact_pii

# The only fields a log event may have. None of them says anything about a person: the first
# group says which record it is about, the second how the system is doing. An immigration status
# or a type of income never belongs here, because the ids lead to the person (#139).
IDS = {
    *("actor_id", "application_id", "determination_id", "duplicate_id", "fact_id", "lineage_id"),
    *("person_id", "request_id", "resource_id", "survivor_id"),
}
ABOUT_THE_SYSTEM = {
    *("added", "constraint", "demo_mode", "environment", "error", "exc_info", "method", "path"),
    *(
        "permission",
        "refused",
        "retired",
        "snapshot_hash",
        "sqlstate",
        "status_code",
        "table",
        "unchanged",
    ),
}
LOG_CALLS = {
    *("debug", "info", "warning", "error", "exception", "critical"),
    *("bind", "bind_contextvars", "bound_contextvars"),
}


def _more_than_ids(source: str) -> Iterator[str]:
    """The log calls that say more than which record it is: a field that is not on the lists
    above, fields that can't be read here (``**fields``), or an event name put together from
    something."""
    for call in ast.walk(ast.parse(source)):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        if call.func.attr not in LOG_CALLS or "log" not in ast.unparse(call.func.value).lower():
            continue
        fields = {field.arg for field in call.keywords}
        fixed_name = all(isinstance(name, ast.Constant) for name in call.args)
        if fields - IDS - ABOUT_THE_SYSTEM or not fixed_name:
            yield f"line {call.lineno}: {ast.unparse(call)}"


def test_the_log_says_which_record_and_never_what_is_in_it() -> None:
    (folder,) = map(Path, app.__path__)
    found = {
        str(path.relative_to(folder)): calls
        for path in folder.rglob("*.py")
        if (calls := list(_more_than_ids(path.read_text())))
    }
    assert found == {}


@pytest.mark.parametrize(
    "call",
    [
        'log.info("income_recorded", fact_id=str(row.fact_id), income_type=kind.value)',
        'log.info("income_recorded", **fields)',
        'log.info(f"{kind.value}_recorded")',
        'log.info("income_recorded", kind.value)',
        'get_logger(__name__).warning("income_recorded", kind=kind.value)',
        'log.bind(status=status.value).info("saved")',
        "structlog.contextvars.bind_contextvars(status=status.value)",
    ],
)
def test_a_log_call_that_says_more_is_found(call: str) -> None:
    assert len(list(_more_than_ids(call))) == 1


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
