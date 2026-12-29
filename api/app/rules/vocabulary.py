"""Everything a decision page can show from the rules, so a test can check that each has words in
both languages (#135, #254).

The decision pages (``docs/architecture/snap-result-view.md``, "Words") turn a determination's trace
into our own English and Spanish under ``explain`` in the frontend locale files. When a step label,
value name, fact, choice, policy figure or reason code has no words there, the page silently falls
back to the API's English. A :class:`Vocabulary` lists every token the rules of one page can show,
by the group the page looks it up under:

- ``steps``   -> ``explain.steps.<slug(label)>`` (``Explanation.tsx``)
- ``names``   -> ``explain.names.<name>`` or ``explain.facts.<name>`` (value names and open facts)
- ``choices`` -> ``explain.choices.<slug(value)>`` or ``explain.reasons.<code>``
- ``figures`` -> ``explain.figures.<slug(parameter_id)>``
- ``reasons`` -> ``explain.reasons.<code>``

The tokens are harvested from the golden cases of the rules a page decides with, which exercise them
comprehensively, plus the reason codes those rules declare. Two things the page does at render time
are mirrored so the list matches what is shown and nothing more: a person is named from the
household, not worded, so a person id is never a token; and a step that asks one yes/no question
shows its input as "answer", not under its own name (``explain.ts`` ``asks``/``answerOf``). What is
still over-listed because the page relabels or hides it at render time is kept in a short exceptions
list in the frontend test.

Each page's module (``app.rules.programs.snap.vocabulary``, ``app.rules.programs.ssi_vocabulary``)
prints its list as JSON when run, or a hash of it with ``--sha``. ``make snap-words`` writes both
for the two test containers (which share no files).
"""

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.golden import GoldenCase, load_cases, repository_parameters, run_all
from app.rules import REGISTRY, Criterion, InputUse, Program, load_rules

# Mirrors of what the page does to turn a trace into keys (frontend: useWords.ts, explain.ts,
# Explanation.tsx). Kept here so the harvest and the page agree on which token is which.
_SLUG = re.compile(r"[^a-z0-9]+")
_DATE = re.compile(r"^\d{4}-\d\d-\d\d$")
_PERIOD = re.compile(r"^\d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d$")
_NAMED = re.compile(r"^([^[]+)\[(.+)\]$")  # "age[<id>]" -> "age"
# explain.ts MONTH_LABEL and parseName: a step or value of one month, as in "Month 2027-05" and
# "hours[2027-05]", has the same words whichever month it is.
_MONTH_LABEL = re.compile(r"^Month \d{4}-\d\d$")
_ABOUT = re.compile(r"^.+?: (.+)$")  # "<who>: label" -> "label"
# useWords.ts NUMBERED: one of the lists the SSI-method rules number, as in "income_2_wages".
_NUMBERED = re.compile(r"^(income|spouse_income|family|expense|transfer)_(\d+)_(.+)$")
_REASON_CODE = re.compile(r"^[A-Z]+(-[A-Z0-9]+)+$")  # useWords.ts REASON_CODE: its own key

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
        "late_after_period",  # what was late at the end of a period renewed (#45)
    }
)
# Notes the SSI-method rules write in English, one line each with people and amounts in it (keep
# in sync with explain.ts ENGLISH_NOTES). The page shows them as English; only their name has words.
ENGLISH_NOTES = frozenset({"income_explained", "resources_explained"})
# What follows the number in a numbered value name when it has words of its own (useWords.ts
# field): "income_n_monthly" is a month's worth of the nth income. Any other is a kind, worded
# with the list.
NUMBERED_OWN = frozenset({"monthly", "income", "uncompensated", "exempt"})
# Steps that ask one yes/no question show the answer as "answer", not under the input's own name
# (explain.ts asks()). These labels are the exceptions that asks() itself excludes.
ANSWER_STEPS = frozenset(
    {
        "Another source has different information",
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
        # MAGI's: a group is named with what it grants (ssi.groups), and the others have lists of
        # their own (explain.assessments, explain.explanations), checked in ssiWords.test.ts.
        "coverage_group",
        "eligible_groups",
        "community_engagement_assessment",
        "reasonable_explanation",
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
        self.rules: set[str] = set()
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
        return "Month" if _MONTH_LABEL.match(label) else label

    def _string(self, value: str, name: str) -> None:
        """A string the page routes through useWords.choice (not a person, date, period or number),
        unless its field's choices live with the intake form or it is a reason code."""
        if value in self._persons or _DATE.match(value) or _PERIOD.match(value):
            return
        if _is_number(value):
            return
        if name in INTAKE_CHOICE_FIELDS or _REASON_CODE.match(value):
            return  # a reason code is listed with the reasons its rules declare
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
        numbered = _NUMBERED.match(name)
        if numbered:
            items, _, rest = numbered.groups()
            if rest in NUMBERED_OWN:
                self.names.add(f"{items}_n_{rest}")
            else:
                self.names.add(f"{items}_n")
                self._string(rest, "income.type" if items.endswith("income") else items)
            self._value(used.value, name)
            return
        self.names.add(name)
        if name not in ENGLISH_NOTES:
            self._value(used.value, name)

    def _asks(self, node: Criterion) -> bool:
        """A step that asks one yes/no question; the page shows its input as "answer"."""
        if node.children or len(node.inputs) != 1 or self._label(node.label) in ANSWER_STEPS:
            return False
        return node.detail == "missing input" or isinstance(node.inputs[0].value, bool)

    def node(self, node: Criterion, persons: set[str]) -> None:
        self._persons = persons
        if node.rule:
            self.rules.add(node.rule.id)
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
    """The people of a case, by id: SNAP households name them ``id``, the SSI-method programs
    ``person``, and an application for long-term care names only its applicant and spouses. MAGI
    cases name them inside the household or the income they are about."""
    return set(_named(case.input))


_NAMES_ONE = ("applicant", "person", "spouse", "spouse_at_home", "community_spouse")


def _named(given: Any) -> Iterator[str]:
    if isinstance(given, list):
        for item in given:
            yield from _named(item)
    elif isinstance(given, dict):
        yield from (str(p["id"]) for p in given.get("people", []) if "id" in p)
        yield from (given[key] for key in _NAMES_ONE if isinstance(given.get(key), str))
        yield from map(str, given.get("applying", []) if "applicant" in given else [])
        for value in given.values():
            yield from _named(value)


class Vocabulary:
    """The tokens of one decision page: what the rules ``rules`` show in their golden cases, and the
    reason codes they declare (every code of ``programs``, when given, as SNAP lists them).
    ``also``: tokens by group that the rules can show though no golden case does, such as the rest
    of a closed list."""

    def __init__(
        self,
        rules: tuple[str, ...],
        programs: frozenset[Program] = frozenset(),
        also: Mapping[str, Iterable[str]] | None = None,
    ) -> None:
        self.rules = rules
        self.programs = programs
        self.also = also or {}

    def page_tokens(self) -> dict[str, list[str]]:
        """Harvest every token the page can show from the rules."""
        load_rules()
        tokens = _Tokens()
        cases = sorted((c for c in load_cases() if c.rule in self.rules), key=lambda c: c.id)
        params = repository_parameters()
        for case, result in zip(cases, run_all(cases, params), strict=True):
            if result.trace is None:
                raise RuntimeError(f"golden case did not run: {case.id}: {result.mismatches}")
            persons = _persons_of(case)
            for node in result.trace.walk():
                tokens.node(node, persons)
        tokens.reasons.update(
            code
            for rule in REGISTRY.all()
            if rule.program in self.programs or rule.id in tokens.rules
            for code in rule.reasons
        )
        for group, more in self.also.items():
            getattr(tokens, group).update(more)
        return tokens.as_dict()

    def canonical_json(self) -> str:
        """The committed token file, byte for byte."""
        return json.dumps(self.page_tokens(), indent=2, ensure_ascii=False, sort_keys=True)

    def digest(self) -> str:
        """A hash of the tokens, committed on the API side so a backend test can tell when a rule
        change has left the frontend copy stale (the two test containers share no files)."""
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()

    def main(self, argv: list[str]) -> None:
        print(self.digest() if "--sha" in argv else self.canonical_json())
