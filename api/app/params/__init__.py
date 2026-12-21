"""Dated, cited policy parameters (#21, ADR 0006).

Every policy figure a rule uses (a percentage of the poverty level, a dollar limit, a count of
months) lives in ``api/params/`` as YAML, one parameter per file, never as a literal in code:

.. code-block:: yaml

    # params/magi/income_disregard_pct_fpl.yaml  ->  id magi.income_disregard_pct_fpl
    description: Five percentage point MAGI income disregard
    unit: ratio
    values:
      - effective: 2014-01-01
        value: 0.05
        citation:
          source: 42 CFR 435.603(d)(4)
          url: https://www.ecfr.gov/current/title-42/section-435.603
        provenance: reviewed
        approved_by: Policy reviewer name or office
        change_ref: PR #123

Each value applies from ``effective`` until the next value's ``effective`` (or its own
``until``, exclusive). Validation rejects a value without a citation, overlapping or duplicate
periods, a value of the wrong kind for the unit, and a file whose path does not match its id.

``provenance: llm-draft`` marks a value drafted by a language model. It cannot carry
``approved_by`` and is refused at run time until a person reviews it (ADR 0006). Only DEMO MODE
uses it, with a label (docs/architecture/demo-mode.md).
"""

import hashlib
import itertools
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

PARAMS_DIR = Path(__file__).resolve().parents[2] / "params"
ID_PATTERN = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$"
KEY_PATTERN = r"^[a-z0-9_]+$"

Scalar = Decimal | bool | str
Value = Scalar | dict[str, Scalar]
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ParameterError(Exception):
    """A parameter file is invalid, or a lookup cannot be answered."""


class UnreviewedParameterError(ParameterError):
    """The value is a draft that no person has reviewed, so nothing may be decided with it."""


class Unit(StrEnum):
    RATIO = "ratio"  # 1.30 = 130 percent
    USD = "usd"  # a dollar amount; say the period in the id or description
    USD_PER_MONTH = "usd_per_month"
    USD_PER_YEAR = "usd_per_year"
    COUNT = "count"
    MONTHS = "months"
    DAYS = "days"
    BOOLEAN = "boolean"
    TEXT = "text"


NUMERIC_UNITS = frozenset(Unit) - {Unit.BOOLEAN, Unit.TEXT}


class Provenance(StrEnum):
    REVIEWED = "reviewed"
    LLM_DRAFT = "llm-draft"


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: NonEmpty  # e.g. "42 CFR 435.603(d)(4)", "RICR 210-RICR-30-00-1.6"
    url: HttpUrl

    @field_validator("url")
    @classmethod
    def _https(cls, url: HttpUrl) -> HttpUrl:
        if url.scheme != "https":
            raise ValueError("citation url must use https")
        return url


class ValueEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    effective: date
    until: date | None = None
    value: Value
    citation: Citation
    provenance: Provenance
    approved_by: NonEmpty | None = None
    change_ref: NonEmpty | None = None

    @field_validator("value", mode="before")
    @classmethod
    def _key_text(cls, value: Any) -> Any:
        # YAML reads a key like ``1:`` (household size) as a number; keys are always text.
        if isinstance(value, dict):
            return {str(k) if isinstance(k, Decimal) else k: v for k, v in value.items()}
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.until is not None and self.until <= self.effective:
            raise ValueError("until must be after effective")
        if self.provenance is Provenance.REVIEWED and self.approved_by is None:
            raise ValueError("a reviewed value needs approved_by")
        if self.provenance is Provenance.LLM_DRAFT and self.approved_by is not None:
            raise ValueError("an llm-draft value cannot be approved; mark it reviewed instead")
        return self


class ParameterFile(BaseModel):
    """One parameter as written in YAML."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, StringConstraints(pattern=ID_PATTERN, max_length=120)]
    description: NonEmpty
    unit: Unit
    values: list[ValueEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _values_fit(self) -> Self:
        entries = sorted(self.values, key=lambda v: v.effective)
        for entry in entries:
            _check_kind(self.unit, entry.value)
        for earlier, later in itertools.pairwise(entries):
            if later.effective == earlier.effective:
                raise ValueError(f"two values take effect on {later.effective}")
            if earlier.until is not None and earlier.until > later.effective:
                raise ValueError(
                    f"value from {earlier.effective} runs to {earlier.until}, "
                    f"overlapping the value from {later.effective}"
                )
        return self


def _check_kind(unit: Unit, value: Value) -> None:
    scalars = value.values() if isinstance(value, dict) else [value]
    if isinstance(value, dict):
        if not value:
            raise ValueError("a keyed value needs at least one key")
        for key in value:
            if not isinstance(key, str) or not _matches(KEY_PATTERN, key):
                raise ValueError(f"bad key {key!r}: use lower-case letters, digits and _")
    for scalar in scalars:
        ok = (
            isinstance(scalar, bool)
            if unit is Unit.BOOLEAN
            else isinstance(scalar, str)
            if unit is Unit.TEXT
            else isinstance(scalar, Decimal)
        )
        if not ok:
            raise ValueError(f"{scalar!r} is not a valid {unit.value} value")


def _matches(pattern: str, text: str) -> bool:
    return re.fullmatch(pattern, text) is not None


# -- YAML: numbers become Decimal, never float -------------------------------------------


class _Loader(yaml.SafeLoader):
    pass


def _decimal(loader: yaml.SafeLoader, node: yaml.Node) -> Decimal:
    if not isinstance(node, yaml.ScalarNode):  # pragma: no cover (the tags are scalars)
        raise yaml.constructor.ConstructorError(None, None, "expected a number", node.start_mark)
    return Decimal(loader.construct_scalar(node).replace("_", ""))


_Loader.add_constructor("tag:yaml.org,2002:float", _decimal)
_Loader.add_constructor("tag:yaml.org,2002:int", _decimal)
DecimalLoader = _Loader  # for other YAML readers (golden cases): numbers as Decimal


def parse_file(path: Path, root: Path) -> ParameterFile:
    """Read and validate one parameter file; its path under ``root`` must spell its id."""
    where = path.relative_to(root).as_posix()
    try:
        raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)  # noqa: S506 (SafeLoader)
    except yaml.YAMLError as exc:
        raise ParameterError(f"{where}: not valid YAML ({exc.__class__.__name__})") from exc
    if not isinstance(raw, dict):
        raise ParameterError(f"{where}: expected a mapping")
    expected = path.relative_to(root).with_suffix("").as_posix().replace("/", ".")
    raw.setdefault("id", expected)
    try:
        parsed = ParameterFile.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'file'}: {err['msg']}"
            for err in exc.errors()
        )
        raise ParameterError(f"{where}: {problems}") from exc
    if parsed.id != expected:
        raise ParameterError(f"{where}: id {parsed.id} does not match its path ({expected})")
    return parsed


def load_tree(root: Path = PARAMS_DIR) -> list[ParameterFile]:
    """Every ``*.yaml`` under ``root``, validated. Collects all problems before failing."""
    files: list[ParameterFile] = []
    problems: list[str] = []
    for path in sorted(root.rglob("*.yaml")):
        try:
            files.append(parse_file(path, root))
        except ParameterError as exc:
            problems.append(str(exc))
    if problems:
        raise ParameterError("\n".join(problems))
    return files


# -- one value over one period, and a set of them ----------------------------------------


@dataclass(frozen=True)
class ParameterValue:
    """A parameter's value over ``[start, end)`` (``end`` None = open-ended)."""

    parameter_id: str
    description: str
    unit: Unit
    start: date
    end: date | None
    value: Value
    citation: Citation
    provenance: Provenance
    approved_by: str | None = None
    change_ref: str | None = None
    content_hash: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "content_hash", _sha256(self.canonical()))

    def _scalar(self, key: str | None) -> Scalar:
        if key is None:
            if isinstance(self.value, dict):
                raise ParameterError(f"{self.parameter_id} is keyed: name a key")
            return self.value
        if not isinstance(self.value, dict) or key not in self.value:
            raise ParameterError(f"{self.parameter_id} has no key {key}")
        return self.value[key]

    def number(self, key: str | None = None) -> Decimal:
        """The value (or one key's value) as a number; refuses text and yes/no values."""
        found = self._scalar(key)
        if not isinstance(found, Decimal):
            raise ParameterError(f"{self.parameter_id} is not a number")
        return found

    def text(self, key: str | None = None) -> str:
        found = self._scalar(key)
        if not isinstance(found, str):
            raise ParameterError(f"{self.parameter_id} is not text")
        return found

    def flag(self, key: str | None = None) -> bool:
        found = self._scalar(key)
        if not isinstance(found, bool):
            raise ParameterError(f"{self.parameter_id} is not yes or no")
        return found

    def canonical(self) -> dict[str, Any]:
        """A JSON-ready form; numbers as strings so no precision is lost."""
        return {
            "parameter_id": self.parameter_id,
            "description": self.description,
            "unit": self.unit.value,
            "start": self.start.isoformat(),
            "end": self.end.isoformat() if self.end else None,
            "value": encode_value(self.value),
            "citation": {"source": self.citation.source, "url": str(self.citation.url)},
            "provenance": self.provenance.value,
            "approved_by": self.approved_by,
            "change_ref": self.change_ref,
        }

    def applies_on(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day < self.end)


def format_value(unit: Unit, value: Any) -> str:
    """A value as people read it: dollars with separators, ratios as percentages."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        if unit is Unit.RATIO:
            return f"{_number(value * 100)}%"
        if unit in {Unit.USD, Unit.USD_PER_MONTH, Unit.USD_PER_YEAR}:
            return f"${_number(value)}"
        return _number(value)
    return str(value)


def _number(value: Decimal) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def encode_value(value: Value) -> Any:
    if isinstance(value, dict):
        return {k: encode_value(v) for k, v in sorted(value.items())}
    if isinstance(value, Decimal):
        return str(value)
    return value


def decode_value(unit: Unit, raw: Any) -> Value:
    if isinstance(raw, dict):
        return {k: _decode_scalar(unit, v) for k, v in raw.items()}
    return _decode_scalar(unit, raw)


def _decode_scalar(unit: Unit, raw: Any) -> Scalar:
    return Decimal(raw) if unit in NUMERIC_UNITS else raw


def _sha256(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def periods(parameter: ParameterFile) -> list[ParameterValue]:
    """The parameter's values with their end dates filled in."""
    entries = sorted(parameter.values, key=lambda v: v.effective)
    out = []
    for i, entry in enumerate(entries):
        following = entries[i + 1].effective if i + 1 < len(entries) else None
        out.append(
            ParameterValue(
                parameter_id=parameter.id,
                description=parameter.description,
                unit=parameter.unit,
                start=entry.effective,
                end=entry.until or following,
                value=entry.value,
                citation=entry.citation,
                provenance=entry.provenance,
                approved_by=entry.approved_by,
                change_ref=entry.change_ref,
            )
        )
    return out


class ParameterSet:
    """Parameter values a rule can look up by id and date, from files or the database."""

    def __init__(self, values: Iterable[ParameterValue], *, allow_drafts: bool = False) -> None:
        self._by_id: dict[str, list[ParameterValue]] = {}
        for value in values:
            self._by_id.setdefault(value.parameter_id, []).append(value)
        for bucket in self._by_id.values():
            bucket.sort(key=lambda v: v.start)
        self.allow_drafts = allow_drafts
        self.drafts_used: set[str] = set()  # every draft handed out, shown in a trace or not

    @classmethod
    def from_files(cls, files: Iterable[ParameterFile], *, allow_drafts: bool = False) -> Self:
        return cls((v for f in files for v in periods(f)), allow_drafts=allow_drafts)

    def ids(self) -> list[str]:
        return sorted(self._by_id)

    def values(self) -> list[ParameterValue]:
        return [v for pid in self.ids() for v in self._by_id[pid]]

    def holds(self, parameter_id: str, on: date) -> bool:
        """Whether the parameter has a value on ``on``; an unknown parameter is an error."""
        bucket = self._by_id.get(parameter_id)
        if bucket is None:
            raise ParameterError(f"unknown parameter {parameter_id}")
        return any(v.applies_on(on) for v in bucket)

    def get(self, parameter_id: str, on: date) -> ParameterValue:
        """The value in force on ``on``, with its citation. Drafts are refused unless allowed."""
        bucket = self._by_id.get(parameter_id)
        if bucket is None:
            raise ParameterError(f"unknown parameter {parameter_id}")
        match = next((v for v in bucket if v.applies_on(on)), None)
        if match is None:
            raise ParameterError(f"{parameter_id} has no value on {on.isoformat()}")
        if match.provenance is Provenance.LLM_DRAFT:
            if not self.allow_drafts:
                raise UnreviewedParameterError(
                    f"{parameter_id} on {on.isoformat()} is an unreviewed llm-draft value"
                )
            self.drafts_used.add(parameter_id)
        return match

    def snapshot_hash(self) -> str:
        """Identifies exactly these values; stored with determinations so they can be replayed."""
        return _sha256(sorted(v.content_hash for v in self.values()))
