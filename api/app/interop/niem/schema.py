"""The check that a message keeps to its schema (``message.schema.json``, ``make niem-schema``)
before it is written.

It reads the part of JSON Schema that the schema uses, and nothing else: a keyword it doesn't know
stops it, so the schema can't say something that nobody checks.
"""

import json
import re
from collections.abc import Iterator
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import Any

FILE = Path(__file__).with_name("message.schema.json")
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}
SAYS_NOTHING = {"$schema", "$comment", "$defs", "title", "description"}


@cache
def message_schema() -> dict[str, Any]:
    read: dict[str, Any] = json.loads(FILE.read_text(encoding="utf-8"))
    return read


def problems(message: Any) -> list[str]:
    """What the schema doesn't allow: the path of each value and what is wrong, never the value.
    Empty when the message is valid."""
    return list(_check(message, message_schema(), "message"))


def _check(value: Any, schema: dict[str, Any], at: str) -> Iterator[str]:
    kind = schema.get("type")
    if kind is not None and not isinstance(value, TYPES[kind]):
        yield f"{at}: {kind} expected"
        return
    for keyword, said in schema.items():
        match keyword:
            case "$ref":
                yield from _check(value, message_schema()["$defs"][said.split("/")[-1]], at)
            case "properties":
                for name in value.keys() & said.keys():
                    yield from _check(value[name], said[name], f"{at}.{name}")
            case "additionalProperties":  # always false in it
                for name in sorted(value.keys() - schema["properties"].keys()):
                    yield f"{at}.{name}: no such property"
            case "required":
                yield from (f"{at}.{name}: required" for name in said if name not in value)
            case "items":
                for one in value:
                    yield from _check(one, said, at)
            case "minItems" | "minProperties":
                if len(value) < said:
                    yield f"{at}: empty"
            case "enum" | "const":
                if value not in (said if keyword == "enum" else [said]):
                    yield f"{at}: not a value of its list"
            case "pattern" | "format":
                if not _written(value, keyword, said):
                    yield f"{at}: not written as it should be"
            case _ if keyword != "type" and keyword not in SAYS_NOTHING:
                raise NotImplementedError(keyword)


def _written(value: str, keyword: str, said: str) -> bool:
    if keyword == "pattern":
        return re.search(said, value) is not None
    try:
        if said == "date":
            return date.fromisoformat(value).isoformat() == value
        return "T" in value and datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False
