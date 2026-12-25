"""The wording of notices, the same statements in every language (#114):
docs/architecture/snap-notice.md.

``api/notices/<kind>/`` has one YAML file per version of the wording, with the languages side by
side for people who review policy or language. Loading a file checks that no language is missing,
that the languages fill in the same details, and that every source can be linked to.

A notice uses the version in force on the day of the decision, so a new wording never changes
what an earlier notice said.
"""

import re
from collections.abc import Iterable
from datetime import date
from enum import StrEnum
from pathlib import Path
from string import Formatter
from typing import Annotated, Any, Self

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, model_validator

from app.models.financial import ExpenseType, ResourceType
from app.params import Citation, NonEmpty, Provenance

NOTICES_DIR = Path(__file__).resolve().parents[2] / "notices"
# Where each kind of source is published, by how it is written.
PUBLISHED = {
    r"(\d+) CFR (\d+\.\d+)": "https://www.ecfr.gov/current/title-{}/section-{}",
    r"(\d+)-RICR-(\d+)-(\d+)-(\d+)": "https://rules.sos.ri.gov/regulations/part/{}-{}-{}-{}",
    r"Social Security Act (19\d\d)": "https://www.ssa.gov/OP_Home/ssact/title19/{}.htm",
    r"R\.I\. Gen\. Laws ((\d+)-\d+)-([\d.]+)": (
        "https://webserver.rilegislature.gov/Statutes/TITLE{1}/{0}/{0}-{2}.htm"
    ),
    r"(\d+) U\.S\.C\. (\d+[A-Z]*)": "https://www.law.cornell.edu/uscode/text/{}/{}",
}


class WordingError(Exception):
    """A wording file is invalid, or there is no wording for a day."""


class Language(StrEnum):
    EN = "en"
    ES = "es"


def citation(source: Any) -> Any:
    """``7 CFR 273.10(g)(1)`` with the link to where it is published."""
    for pattern, url in PUBLISHED.items():
        if found := re.match(pattern, str(source)):
            return {"source": source, "url": url.format(*found.groups())}
    raise ValueError(f"no link is known for the source {source!r}")


class Text(BaseModel):
    """One statement in every language, and what it rests on. ``{name}`` is a detail that is
    filled in when the statement is used."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    en: NonEmpty
    es: NonEmpty
    cite: list[Annotated[Citation, BeforeValidator(citation)]] = Field(default_factory=list)

    @property
    def details(self) -> set[str]:
        return {name for _, name, _, _ in Formatter().parse(self.en) if name is not None}

    @model_validator(mode="after")
    def _same_details(self) -> Self:
        if {name for _, name, _, _ in Formatter().parse(self.es) if name is not None} != (
            self.details
        ):
            raise ValueError("the languages do not fill in the same details")
        return self

    def say(self, language: Language, **details: str) -> str:
        text: str = getattr(self, language.value)
        return text.format(**details)


class Wording(BaseModel):
    """Everything one kind of notice can say, as written in one file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: NonEmpty
    version: int = Field(ge=1)
    effective: date
    provenance: Provenance
    approved_by: NonEmpty | None = None
    months: dict[Language, Annotated[list[NonEmpty], Field(min_length=12, max_length=12)]]
    texts: dict[str, Text]
    reasons: dict[str, Text]  # by reason code
    facts: dict[str, Text] = Field(default_factory=dict)  # by the name a rule reports them under
    bills: dict[ExpenseType, Text] = Field(default_factory=dict)
    resources: dict[ResourceType, Text] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.months.keys() != set(Language):
            raise ValueError("name the months in every language")
        if (self.provenance is Provenance.REVIEWED) != (self.approved_by is not None):
            raise ValueError("approved_by names who reviewed the wording, once somebody has")
        return self

    @property
    def draft(self) -> bool:
        return self.provenance is Provenance.LLM_DRAFT

    def day(self, language: Language, on: date) -> str:
        """``November 4, 2026``"""
        month = self.months[language][on.month - 1]
        return self.texts["date.day"].say(language, day=str(on.day), month=month, year=str(on.year))

    def month(self, language: Language, on: date) -> str:
        """``November 2026``"""
        month = self.months[language][on.month - 1]
        return self.texts["date.month"].say(language, month=month, year=str(on.year))


def parse(path: Path) -> Wording:
    where = f"{path.parent.name}/{path.name}"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        wording = Wording.model_validate(raw)
    except yaml.YAMLError as exc:
        raise WordingError(f"{where}: not valid YAML ({exc.__class__.__name__})") from exc
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'file'}: {err['msg']}"
            for err in exc.errors()
        )
        raise WordingError(f"{where}: {problems}") from exc
    if where != f"{wording.id}/v{wording.version}.yaml":
        raise WordingError(f"{where}: is version {wording.version} of {wording.id}")
    return wording


def versions(kind: str, root: Path = NOTICES_DIR) -> tuple[Wording, ...]:
    """Every version of the wording of ``kind``, oldest first."""
    found = sorted(map(parse, (root / kind).glob("*.yaml")), key=lambda w: w.version)
    if not found:
        raise WordingError(f"{kind}: there is no wording")
    starts = [w.effective for w in found]
    if starts != sorted(set(starts)):
        raise WordingError(f"{kind}: each version must take effect after the one before it")
    return tuple(found)


def in_force(wordings: Iterable[Wording], on: date) -> Wording:
    """The version in force on ``on``."""
    started = [w for w in wordings if w.effective <= on]
    if not started:
        raise WordingError(f"there is no wording for {on.isoformat()}")
    return started[-1]


__all__ = ["Language", "Text", "Wording", "WordingError", "citation", "in_force", "versions"]
