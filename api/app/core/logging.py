"""Structured logging with PII redaction.

Rule: never log PII. An event says which record was saved, by its UUID, and never what is in it:
the ids lead to the person, so an immigration status or a type of income is PII without a name
too. ``tests/test_logging.py`` lists the fields that may be logged (#139).

As a defense in depth, this module redacts values under sensitive keys and scrubs SSN-shaped
strings from every event.
"""

import logging
import re
import sys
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


class _CurrentStdout:
    """Writes to whatever ``sys.stdout`` is now, so cached loggers survive stream swaps."""

    def write(self, text: str) -> int:
        return sys.stdout.write(text)

    def flush(self) -> None:
        sys.stdout.flush()


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    renderer: Any = structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_pii,
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(file=_CurrentStdout()),  # type: ignore[arg-type]
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name)
