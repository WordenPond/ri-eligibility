"""Structured logging with PII redaction.

Rule: never log PII. An event says which record was saved, by its UUID, and never what is in it:
the ids lead to the person, so an immigration status or a type of income is PII without a name
too. ``tests/test_logging.py`` lists the fields that may be logged (#139).

As a defense in depth, this module redacts values under sensitive keys and scrubs SSN-shaped
strings from every event. A traceback says where it failed and what kind of exception it was,
never the exception's message: a message can quote anything (a validation error its input, a
database error its parameters), so no pattern could be trusted to clean it. Records from the
standard library (uvicorn's "Exception in ASGI application" among them) go through the same
processors.
"""

import logging
import re
import sys
import traceback
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

SENSITIVE_KEYS = frozenset(
    {
        "ssn",
        "social_security_number",
        "dob",
        "date_of_birth",
        "birth_date",
        "first_name",
        "last_name",
        "middle_name",
        "name",
        "full_name",
        "address",
        "street",
        "email",
        "phone",
        "income",
        "amount",
        "password",
        "token",
        "authorization",
        "secret",
        "body",
    }
)
REDACTED = "[REDACTED]"
_SSN_RE = re.compile(r"\b\d{3}-?\d{2}-?\d{4}\b")


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return _SSN_RE.sub(REDACTED, value)
    if isinstance(value, Mapping):
        return {
            k: (REDACTED if str(k).lower() in SENSITIVE_KEYS else _scrub(v))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return type(value)(_scrub(v) for v in value)
    return value


def redact_pii(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor that redacts sensitive keys and SSN-like strings."""
    for key in list(event_dict.keys()):
        if key.lower() in SENSITIVE_KEYS:
            event_dict[key] = REDACTED
        else:
            event_dict[key] = _scrub(event_dict[key])
    return event_dict


LEFT_OUT = "(message left out: it may quote personal data)"
_CAUSE = "The above exception was the direct cause of the following exception:"
_CONTEXT = "During handling of the above exception, another exception occurred:"


def _described(exc: BaseException, seen: set[int]) -> list[str]:
    if id(exc) in seen:
        return []
    seen.add(id(exc))
    lines: list[str] = []
    if exc.__cause__ is not None:
        lines += [*_described(exc.__cause__, seen), "", _CAUSE, ""]
    elif exc.__context__ is not None and not exc.__suppress_context__:
        lines += [*_described(exc.__context__, seen), "", _CONTEXT, ""]
    lines.append("Traceback (most recent call last):")
    frames = traceback.extract_tb(exc.__traceback__)
    lines += [line.rstrip("\n") for line in traceback.format_list(frames)]
    kind = type(exc)
    lines.append(f"{kind.__module__}.{kind.__qualname__} {LEFT_OUT}")
    if isinstance(exc, BaseExceptionGroup):
        for number, inner in enumerate(exc.exceptions, 1):
            lines.append(f"+-- {number} of {len(exc.exceptions)}")
            lines += [f"|   {line}" for line in _described(inner, seen)]
    return lines


def safe_traceback(exc: BaseException) -> str:
    """Frames and exception types, of the whole chain; never a message or a note."""
    return "\n".join(_described(exc, set()))


def _exception_of(exc_info: Any) -> BaseException | None:
    if isinstance(exc_info, BaseException):
        return exc_info
    if exc_info is True:
        exc_info = sys.exc_info()
    if isinstance(exc_info, tuple) and len(exc_info) == 3:
        found = exc_info[1]
        return found if isinstance(found, BaseException) else None
    return None


def format_exc_info_safely(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor in place of ``format_exc_info``: ``exception`` without messages."""
    exc = _exception_of(event_dict.pop("exc_info", None))
    if exc is not None:
        event_dict["exception"] = safe_traceback(exc)
    return event_dict


class _CurrentStdout:
    """Writes to whatever ``sys.stdout`` is now, so cached loggers survive stream swaps."""

    def write(self, text: str) -> int:
        return sys.stdout.write(text)

    def flush(self) -> None:
        sys.stdout.flush()


class _Handler(logging.StreamHandler):  # type: ignore[type-arg]
    """Ours on the root logger: replaced, never added twice, when logging is configured again."""


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    renderer: Any = (
        structlog.processors.JSONRenderer()
        if json
        # Its own exception formatter would print messages: ``exception`` is a string by now.
        else structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback)
    )
    numeric = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    # The traceback is made safe first, and then scrubbed like everything else.
    last: list[Any] = [format_exc_info_safely, redact_pii, renderer]
    structlog.configure(
        processors=[*shared, *last],
        wrapper_class=structlog.make_filtering_bound_logger(numeric),
        logger_factory=structlog.PrintLoggerFactory(file=_CurrentStdout()),  # type: ignore[arg-type]
        cache_logger_on_first_use=True,
    )
    handler = _Handler(_CurrentStdout())
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=[*shared, structlog.stdlib.add_logger_name],
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *last],
        )
    )
    root = logging.getLogger()
    for old in [h for h in root.handlers if isinstance(h, _Handler)]:
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(numeric)
    # One line for every request the API makes elsewhere, with its URL: not worth logging.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(max(numeric, logging.WARNING))
    # Uvicorn gives its loggers handlers of their own, which would print tracebacks whole.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name)
