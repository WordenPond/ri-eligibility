"""The registered facts a SNAP determination reads (#113), against the rules that use them."""

from enum import StrEnum
from typing import Any, Literal, get_args, get_origin

import pytest
from pydantic import BaseModel

from app.facts import REGISTRY, DataClass, FactValidationError
from app.rules.programs.snap.eligibility import ReportedPerson, SsnAnswer
from app.services.snap_determinations import ANSWERS, OTHER_FACTS

HISTORY: dict[str, Any] = {
    "earlier_statuses": [],
    "qualified_since": None,
    "groups": [],
    "military_connection": False,
    "lawfully_residing_on_august_22_1996": False,
}


def _options(annotation: Any) -> set[str]:
    """The values a field can take, for a ``Literal`` or an enum however it is wrapped."""
    if isinstance(annotation, type) and issubclass(annotation, StrEnum):
        return {member.value for member in annotation}
    if get_origin(annotation) is Literal:
        return set(get_args(annotation))
    return {option for part in get_args(annotation) for option in _options(part)}


def _field(model: type[BaseModel], name: str) -> set[str]:
    return _options(model.model_fields[name].annotation)


# What the rules know and the facts leave out, because it is recorded elsewhere.
NOT_A_FACT = {
    # These come after being a permanent resident, or are what the person is now.
    ("immigration_history", "earlier_statuses"): {
        *("us_citizen", "us_national", "lawful_permanent_resident"),
    },
}


@pytest.mark.parametrize("code", sorted(ANSWERS))
def test_every_answer_is_one_the_rules_know(code: str) -> None:
    """The lists are spelled out in the fact types, which cannot change once registered."""
    rule_model, latest = ANSWERS[code], REGISTRY.get(code).version
    for version in range(1, latest + 1):
        fact = REGISTRY.get(code, version).model
        for name in set(fact.model_fields) & set(rule_model.model_fields):
            answers = _field(fact, name)
            understood = _field(rule_model, name) - NOT_A_FACT.get((code, name), set())
            assert answers <= understood, (code, version, name)
            if version == latest:
                assert answers == understood, (code, name)


def test_the_answers_that_are_not_models_of_their_own() -> None:
    barred = _field(REGISTRY.get("snap_disqualification").model, "disqualifications")
    assert barred == _field(ReportedPerson, "disqualifications")
    # A number on record and one given to another program are not answers of this kind.
    # Nor is one that only comes later.
    given = {SsnAnswer.PROVIDED.value, SsnAnswer.DEEMED.value, SsnAnswer.POSTPONED.value}
    assert _field(REGISTRY.get("ssn_status").model, "status") == _options(SsnAnswer) - given


@pytest.mark.parametrize("code", sorted({*ANSWERS, *OTHER_FACTS} - {"pregnancy"}))
def test_each_is_cited_and_classified_as_personal(code: str) -> None:
    kind = REGISTRY.get(code)
    assert "CFR" in kind.description or "U.S.C." in kind.description
    assert DataClass.PUBLIC not in kind.data_classes


def test_what_says_something_about_health_is_classified_as_health_information() -> None:
    health = {
        (kind.code, name)
        for kind in REGISTRY.all()
        if kind.code in {*ANSWERS, *OTHER_FACTS}
        for name, data_class in kind.field_classes.items()
        if data_class is DataClass.PHI
    }
    assert health == {
        ("pregnancy", "expected_due_date"),
        ("pregnancy", "number_expected"),
        ("disability_benefit", "benefit"),
        ("snap_work_status", "unfit"),
        ("snap_work_status", "pregnant"),
        ("snap_work_status", "other_exemption"),
    }


@pytest.mark.parametrize("field", sorted(HISTORY))
def test_nothing_left_out_of_an_immigration_history_is_taken_for_a_no(field: str) -> None:
    REGISTRY.validate("immigration_history", HISTORY)
    partial = {k: v for k, v in HISTORY.items() if k != field}
    with pytest.raises(FactValidationError, match=f"{field}: Field required"):
        REGISTRY.validate("immigration_history", partial)


def test_unanswered_questions_stay_unanswered() -> None:
    for code, given in (
        ("snap_work_status", {"unfit": False}),
        ("snap_household", {"farmworker": True}),
        ("student_status", {"enrollment": "not_enrolled"}),
        ("snap_living_situation", {"arrangement": "boarder"}),
    ):
        _, stored = REGISTRY.validate(code, given)
        rest = {k: v for k, v in stored.items() if k not in given}
        # Besides None: no extra months were claimed.
        assert all(v in (None, []) for v in rest.values())
        assert {k for k, v in rest.items() if v is not None} <= {"extension_months"}


@pytest.mark.parametrize(("before", "now"), [(True, True), (False, None)])
def test_a_no_to_including_someone_could_be_no_answer_in_version_1(
    before: bool, now: bool | None
) -> None:
    """It held ``false`` as well when nobody had asked (#160)."""
    old = {"arrangement": "foster", "joins_household": before}
    _, stored = REGISTRY.validate("snap_living_situation", old, 1)
    assert REGISTRY.current("snap_living_situation", 1, stored) == stored | {"joins_household": now}
    _, latest = REGISTRY.validate("snap_living_situation", old)
    assert REGISTRY.current("snap_living_situation", 2, latest) == latest
    assert latest["joins_household"] is before


@pytest.mark.parametrize(
    ("school", "valid"),
    [
        ({"enrollment": "not_enrolled"}, True),
        ({"enrollment": "half_time", "level": "secondary"}, True),
        ({"enrollment": "less_than_half_time", "level": "post_secondary"}, True),
        ({"enrollment": "full_time"}, False),  # which level decides which rules apply
        ({"enrollment": "not_enrolled", "level": "secondary"}, False),
    ],
)
def test_the_level_is_given_for_someone_enrolled(school: dict[str, str], valid: bool) -> None:
    if valid:
        REGISTRY.validate("student_status", school)
        return
    with pytest.raises(FactValidationError, match="give the level of someone enrolled"):
        REGISTRY.validate("student_status", school)


def test_losing_qualifying_work_says_which_months_were_already_extended() -> None:
    """The extension is given once (7 CFR 273.24(e)), so an earlier one may not be left out."""
    with pytest.raises(FactValidationError, match="which months were already extended"):
        REGISTRY.validate("snap_work_status", {"lost_regaining_work": True})
    for answers in (
        {"lost_regaining_work": True, "extension_months": []},
        {"lost_regaining_work": True, "extension_months": ["2026-11-01"]},
        {"lost_regaining_work": False},
    ):
        REGISTRY.validate("snap_work_status", answers)
