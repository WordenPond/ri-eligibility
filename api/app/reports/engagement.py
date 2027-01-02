"""How someone placed in the adult group met community engagement, read from the trace of the
decision (#46): what CMS asks about it at application (Performance Indicators 9n to 9p) and at
renewal (Eligibility Processing metrics 9 to 11)."""

from collections.abc import Iterator
from datetime import date
from typing import Any

from app.reports.records import Decision, Records
from app.rules import REGISTRY
from app.rules.programs.magi.community_engagement import ADULT, RESULT, magi_community_engagement


def begins() -> date:
    """The first month it is in effect (42 CFR 435.559(a))."""
    return REGISTRY.versions(magi_community_engagement.id)[0].effective


def engaged(found: dict[str, Any]) -> str | None:
    """``excluded``, ``shown`` (or deemed by a mandatory exception), or ``hardship`` when a month
    counts only by a short-term hardship exception. None for anyone else, and for someone held
    harmless. ``found``: from ``Records.concluded``, with its whole ``trace`` when it was shown."""
    if found.get("coverage_group") != ADULT or found.get(RESULT) not in ("excluded", "shown"):
        return None
    if found[RESULT] == "excluded":
        return "excluded"
    for node in _walk(found["trace"]):
        if node["label"].startswith("Month ") and node["outcome"] == "pass":
            ways = {c["label"] for c in node["children"] if c["outcome"] == "pass"}
            if ways == {"hardship_offered"}:
                return "hardship"
    return "shown"


def how_engaged(records: Records, decisions: list[Decision]) -> list[str | None]:
    """``engaged`` for each decision. Only one that was shown needs its whole trace read."""
    found = records.concluded(decisions)
    traces = records.traces(d for d in decisions if found[d.id].get(RESULT) == "shown")
    return [engaged(found[d.id] | {"trace": traces.get(d.id)}) for d in decisions]


def _walk(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield node
    for child in node["children"]:
        yield from _walk(child)
