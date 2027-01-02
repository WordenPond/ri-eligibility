"""The policy figures of the repository with the review state that a test needs, whatever it is in
the files. So no test breaks on the day that a person has reviewed them."""

from dataclasses import replace
from functools import cache

from app.golden import repository_parameters
from app.params import ParameterValue, Provenance


def as_reviewed(value: ParameterValue) -> ParameterValue:
    return replace(value, provenance=Provenance.REVIEWED, approved_by="Test reviewer")


def as_draft(value: ParameterValue) -> ParameterValue:
    return replace(value, provenance=Provenance.LLM_DRAFT, approved_by=None)


@cache
def _reviewed() -> tuple[ParameterValue, ...]:
    return tuple(as_reviewed(v) for v in repository_parameters().values())


@cache
def _drafts() -> tuple[ParameterValue, ...]:
    return tuple(as_draft(v) for v in repository_parameters().values())


# Read once a process: parsing and validating every file under params/ takes half a second, and
# hundreds of tests ask for them. The values are frozen; each caller gets a list of its own.
def reviewed_figures() -> list[ParameterValue]:
    return list(_reviewed())


def draft_figures() -> list[ParameterValue]:
    return list(_drafts())


__all__ = ["as_draft", "as_reviewed", "draft_figures", "reviewed_figures"]
