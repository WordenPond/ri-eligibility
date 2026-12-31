import ast
import json
import logging
import logging.config
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn.config

import app
from app.core.logging import (
    LEFT_OUT,
    REDACTED,
    configure_logging,
    get_logger,
    redact_pii,
    safe_traceback,
)

# The only fields a log event may have. None of them says anything about a person: the first
# group says which record it is about, the second how the system is doing. An immigration status
# or a type of income never belongs here, because the ids lead to the person (#139).
IDS = {
    *("actor_id", "application_id", "determination_id", "duplicate_id", "fact_id", "lineage_id"),
    *("person_id", "request_id", "resource_id", "survivor_id"),
}
ABOUT_THE_SYSTEM = {
    *("added", "constraint", "counted", "demo_mode", "environment", "error", "exc_info", "method"),
    *(
        "path",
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


# -- tracebacks: where and what kind, never a message (QA finding S6) ---------------------------

# What an exception's message might quote: made up, never a real person.
QUOTED = ("900-12-3456", "Ana", "Prueba", "1990-02-03", "3100.00")


def _failing() -> None:
    """Every message quotes something; the frames, being code, show only ``QUOTED[...]``."""
    ssn, given, family, born, earns = QUOTED
    try:
        try:
            raise KeyError(given + " " + family)
        except KeyError:
            raise LookupError(born) from None
    except LookupError:
        try:
            raise ValueError(earns) from KeyError(ssn)
        except ValueError as error:
            raise ExceptionGroup(given, [error, TypeError(family)]) from None


def _caught() -> BaseException:
    try:
        _failing()
    except ExceptionGroup as group:
        return group
    raise AssertionError("did not fail")  # pragma: no cover


def _never_quoted(text: str) -> None:
    for quoted in QUOTED:
        assert quoted not in text, quoted


@pytest.mark.parametrize("json_output", [True, False])
@pytest.mark.parametrize("how", ["exc_info=True", "the exception", "a tuple"])
def test_a_traceback_says_where_and_what_never_the_message(
    capsys: pytest.CaptureFixture[str], json_output: bool, how: str
) -> None:
    configure_logging("INFO", json=json_output)
    error = _caught()
    exc_info: Any = {"the exception": error, "a tuple": (type(error), error, error.__traceback__)}
    try:
        raise error
    except ExceptionGroup:
        get_logger("t").error("failed", exc_info=exc_info.get(how, True))
    out = capsys.readouterr().out
    configure_logging("INFO", json=True)
    _never_quoted(out)
    text = json.loads(out.strip().splitlines()[-1])["exception"] if json_output else out
    for where in ("in _failing", "in _caught"):
        assert where in text
    for kind in ("ExceptionGroup", "ValueError", "TypeError"):
        assert f"builtins.{kind} {LEFT_OUT}" in text
    # The cause is shown; a context suppressed with ``from None`` is not.
    assert "direct cause" in text
    assert "builtins.KeyError" in text and "builtins.LookupError" not in text


def test_an_event_without_an_exception_gets_none(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json=True)
    get_logger("t").error("failed", exc_info=True)  # outside an except block: nothing to show
    get_logger("t").error("failed", exc_info=False)
    for line in capsys.readouterr().out.strip().splitlines():
        assert "exception" not in json.loads(line)


def test_records_of_the_standard_library_too_uvicorns_included(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Uvicorn configures its loggers before it loads the app, with handlers that would print a
    traceback whole; configuring ours afterwards (as ``create_app`` does) replaces them."""
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    configure_logging("INFO", json=True)
    configure_logging("INFO", json=True)  # again: still one handler of ours
    try:
        raise ValueError(" ".join(QUOTED))
    except ValueError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
        logging.getLogger("some.library").error(f"lookup of {QUOTED[0]} failed", exc_info=True)
    captured = capsys.readouterr()
    assert captured.err == ""
    first, second = (json.loads(line) for line in captured.out.strip().splitlines())
    assert (first["event"], first["logger"], first["level"]) == (
        "Exception in ASGI application",
        "uvicorn.error",
        "error",
    )
    assert f"builtins.ValueError {LEFT_OUT}" in first["exception"]
    assert second["event"] == f"lookup of {REDACTED} failed"
    _never_quoted(captured.out)


def test_safe_traceback_of_an_exception_never_raised() -> None:
    assert safe_traceback(ValueError(QUOTED[1])) == (
        f"Traceback (most recent call last):\nbuiltins.ValueError {LEFT_OUT}"
    )


def test_an_exception_raised_while_handling_another_shows_both_kinds() -> None:
    ssn, given, *_ = QUOTED
    try:
        try:
            raise KeyError(ssn)
        except KeyError:
            raise ValueError(given)  # noqa: B904 (the implicit context is what is shown)
    except ValueError as error:
        text = safe_traceback(error)
    assert "another exception occurred" in text
    assert text.index("builtins.KeyError") < text.index("builtins.ValueError")
    _never_quoted(text)


def test_a_chain_that_loops_is_shown_once() -> None:
    first, second = ValueError(QUOTED[1]), KeyError(QUOTED[0])
    first.__context__, second.__context__ = second, first
    text = safe_traceback(first)
    assert text.count("builtins.ValueError") == 1 and text.count("builtins.KeyError") == 1


def test_requests_the_api_makes_elsewhere_are_not_logged_one_by_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", json=True)
    logging.getLogger("httpx").info("HTTP Request: GET http://example.invalid/?q=x")
    logging.getLogger("httpx").warning("retrying")
    assert [json.loads(line)["event"] for line in capsys.readouterr().out.splitlines()] == [
        "retrying"
    ]
