"""Everything the SNAP decision pages can show from the rules, so a test can check that each has
words in both languages (#135).

The decision page (``docs/architecture/snap-result-view.md``, "Words") turns a determination's
trace into our own English and Spanish under ``explain`` in the frontend locale files. When a step
label, value name, fact, choice, policy figure or reason code has no words there, the page silently
falls back to the API's English. This module lists every token the rules can show, by the group
the page looks it up under:

- ``steps``   -> ``explain.steps.<slug(label)>`` (``Explanation.tsx``)
- ``names``   -> ``explain.names.<name>`` or ``explain.facts.<name>`` (value names and open facts)
- ``choices`` -> ``explain.choices.<slug(value)>`` or ``explain.reasons.<code>``
- ``figures`` -> ``explain.figures.<slug(parameter_id)>``
- ``reasons`` -> ``explain.reasons.<code>``

The tokens are harvested from the ``snap.eligibility`` golden cases, which exercise the rules
comprehensively, plus every reason code the SNAP rules declare. Two things the page does at render
time are mirrored so the list matches what is shown and nothing more: a person is named from the
household, not worded, so a person id is never a token; and a step that asks one yes/no question
shows its input as "answer", not under its own name (``explain.ts`` ``asks``/``answerOf``). What is
still over-listed because the page relabels or hides it at render time is kept in a short exceptions
list in the frontend test.

``python -m app.rules.programs.snap.vocabulary`` prints the list as JSON; ``--sha`` prints a hash
of it. ``make snap-words`` writes both for the two test containers (which share no files).
"""

import hashlib
import json
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.golden import GoldenCase, load_cases, repository_parameters, run_all
from app.rules import REGISTRY, Criterion, InputUse, Program, load_rules

SNAP_ELIGIBILITY = "snap.eligibility"

# Mirrors of what the page does to turn a trace into keys (frontend: useWords.ts, explain.ts,
# Explanation.tsx). Kept here so the harvest and the page agree on which token is which.
_SLUG = re.compile(r"[^a-z0-9]+")
_DATE = re.compile(r"^\d{4}-\d\d-\d\d$")
_PERIOD = re.compile(r"^\d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d$")
_NAMED = re.compile(r"^([^[]+)\[(.+)\]$")  # "age[<id>]" -> "age"
_ABOUT = re.compile(r"^.+?: (.+)$")  # "<who>: label" -> "label"

# Value names the page never shows as such (keep in sync with explain.ts HIDDEN). The
# household_choices conclusion is shown by Result.tsx with its own result.choices.* words, not
# under explain, so its nested included/outcome values are not tokens here.
HIDDEN = frozenset(
    {
        "person",
        "household",
        "household_facts",
        "household_notes",
        "household_choices",
        "snap_household_members",
        "facts_needed",
        "facts_to_verify",
        "facts_without_effect",
        "not_given",  # what was asked for and not given: the notice lists it (#159)
        "late_on_day_30",  # what was late on day 30: the notice lists it (#132)
    }
)
# Steps that ask one yes/no question show the answer as "answer", not under the input's own name
# (explain.ts asks()). These labels are the exceptions that asks() itself excludes.
ANSWER_STEPS = frozenset(
    {
        "Disabled as SNAP defines it",
        "Energy assistance",
        "Heat or air conditioning",
        "Homeless",
        "Migrant or seasonal farm work",
        "Screening",
    }
)
# Fields whose choices already have words with the intake form (useWords.ts CHOICES), not under
# explain, so a choice read under one of these needs nothing of its own.
INTAKE_CHOICE_FIELDS = frozenset(
    {
        "income.type",
        "income.kind",
        "expense.type",
        "resource.type",
        "income.frequency",
        "expense.frequency",
    }
)
# Keys read out without a name beside them (useWords.ts PLAIN): their value is named by the field.
PLAIN = frozenset({"person", "type", "kind", "amount", "frequency"})


def slug(text: str) -> str:
    return _SLUG.sub("_", text.lower()).strip("_")


def _is_number(value: str) -> bool:
    try:
        Decimal(value)
    except InvalidOperation:
        return False
    return True


class _Tokens:
    def __init__(self) -> None:
        self.steps: set[str] = set()
        self.names: set[str] = set()
        self.choices: set[str] = set()
        self.figures: set[str] = set()
        self.reasons: set[str] = set()
        self._persons: set[str] = set()

    def as_dict(self) -> dict[str, list[str]]:
        self.steps.discard("")
        return {
            "steps": sorted(self.steps),
            "names": sorted(self.names),
            "choices": sorted(self.choices),
            "figures": sorted(self.figures),
            "reasons": sorted(self.reasons),
        }

    def _label(self, label: str) -> str:
        """The label without any "<who>: " the page shows from the household instead."""
        found = _ABOUT.match(label)
        if found and label.split(":", 1)[0] in self._persons:
            return found.group(1)
        return label

    def _string(self, value: str, name: str) -> None:
        """A string the page routes through useWords.choice (not a person, date, period or number),
        unless its field's choices live with the intake form or it is a reason code."""
        if value in self._persons or _DATE.match(value) or _PERIOD.match(value):
            return
        if _is_number(value):
            return
        if name in INTAKE_CHOICE_FIELDS or value.startswith("SNAP-"):
            return
        self.choices.add(slug(value))

    def _value(self, value: Any, name: str) -> None:
        if value is None or isinstance(value, bool | int | float | Decimal | date):
            return
        if isinstance(value, str):
            self._string(value, name)
        elif isinstance(value, list | tuple):
            for item in value:
                self._value(item, name)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key in PLAIN:
                    self._value(item, f"{name}.{key}")
                elif str(key) in self._persons:
                    self._value(item, name)
                else:  # the page shows this key with words of its own, then the value under it
                    self.names.add(str(key))
                    self._value(item, str(key))

    def _input(self, used: InputUse) -> None:
        found = _NAMED.match(used.name)
        name = found.group(1) if found else used.name
        if name in HIDDEN:
            return
        self.names.add(name)
        self._value(used.value, name)

    def _asks(self, node: Criterion) -> bool:
        """A step that asks one yes/no question; the page shows its input as "answer"."""
        if node.children or len(node.inputs) != 1 or self._label(node.label) in ANSWER_STEPS:
            return False
        return node.detail == "missing input" or isinstance(node.inputs[0].value, bool)

    def node(self, node: Criterion, persons: set[str]) -> None:
        self._persons = persons
        self.steps.add(slug(self._label(node.label)))
        if node.reason_code:
            self.reasons.add(node.reason_code)
        for figure in node.parameters:
            self.figures.add(slug(figure.parameter_id))
        if self._asks(node):
            return  # the one input is shown as "answer", which has its own words
        for used in node.inputs:
            self._input(used)


def _persons_of(case: GoldenCase) -> set[str]:
    return {str(person["id"]) for person in case.input.get("people", [])}


def page_tokens() -> dict[str, list[str]]:
    """Harvest every token the SNAP decision pages can show from the rules."""
    load_rules()
    tokens = _Tokens()
    tokens.reasons.update(
        code for rule in REGISTRY.all() if rule.program is Program.SNAP for code in rule.reasons
    )
    cases = sorted((c for c in load_cases() if c.rule == SNAP_ELIGIBILITY), key=lambda c: c.id)
    params = repository_parameters()
    for case, result in zip(cases, run_all(cases, params), strict=True):
        if result.trace is None:
            raise RuntimeError(f"golden case did not run: {case.id}: {result.mismatches}")
        persons = _persons_of(case)
        for node in result.trace.walk():
            tokens.node(node, persons)
    return tokens.as_dict()


def canonical_json() -> str:
    """The committed token file, byte for byte."""
    return json.dumps(page_tokens(), indent=2, ensure_ascii=False, sort_keys=True)


def digest() -> str:
    """A hash of the tokens, committed on the API side so a backend test can tell when a rule
    change has left the frontend copy stale (the two test containers share no files)."""
    return hashlib.sha256(canonical_json().encode()).hexdigest()


def main(argv: list[str]) -> None:
    print(digest() if "--sha" in argv else canonical_json())


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
