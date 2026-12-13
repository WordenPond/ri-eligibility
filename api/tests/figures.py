"""The policy figures of the repository with the review state that a test needs, whatever it is in
the files. So no test breaks on the day that a person has reviewed them."""

from dataclasses import replace

from app.golden import repository_parameters
from app.params import ParameterValue, Provenance


def as_reviewed(value: ParameterValue) -> ParameterValue:
    return replace(value, provenance=Provenance.REVIEWED, approved_by="Test reviewer")


def as_draft(value: ParameterValue) -> ParameterValue:
    return replace(value, provenance=Provenance.LLM_DRAFT, approved_by=None)


def reviewed_figures() -> list[ParameterValue]:
    return [as_reviewed(v) for v in repository_parameters().values()]


def draft_figures() -> list[ParameterValue]:
    return [as_draft(v) for v in repository_parameters().values()]


__all__ = ["as_draft", "as_reviewed", "draft_figures", "reviewed_figures"]
