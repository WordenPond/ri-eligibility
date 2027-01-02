"""The codes the T-MSIS Eligible file writes beyond eligibility (#50), without a database.

Every value our records can hold maps to a code CMS lists for the element, valid in the period,
and every reason a Medicaid decision can give is either mapped to a termination reason or
named as one that ends nothing.
"""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from app.facts import REGISTRY, enrollment
from app.facts.registry import FactValidationError
from app.rules import REGISTRY as RULES
from app.rules import Program, load_rules
from app.tmsis import participation as p
from app.tmsis.layout import layout
from app.tmsis.situational import NOT_AN_END, TERMINATION, add_months, income_code
from app.tmsis.spans import Span, coded_spans, pieces

ON = date(2026, 11, 30)


def _allowed(record_id: str, element: str, codes: Any) -> None:
    listed = layout()[record_id].element(element)
    for code in codes:
        assert listed.allows(code, ON), (record_id, element, code)


@pytest.mark.parametrize(
    ("record_id", "element", "codes"),
    [
        ("ELG00004", "ELIGIBLE-ADDR-TYPE", p.ADDRESS_TYPE.values()),
        ("ELG00008", "HEALTH-HOME-CHRONIC-CONDITION", p.CHRONIC.values()),
        ("ELG00010", "MFP-QUALIFIED-INSTITUTION", p.INSTITUTION.values()),
        ("ELG00010", "MFP-QUALIFIED-RESIDENCE", p.RESIDENCE.values()),
        ("ELG00010", "MFP-REASON-PARTICIPATION-ENDED", p.MFP_ENDED.values()),
        ("ELG00010", "MFP-REINSTITUTIONALIZED-REASON", p.REINSTITUTIONALIZED.values()),
        ("ELG00010", "MFP-LIVES-WITH-FAMILY", ("0", "1")),
        ("ELG00013", "LTSS-LEVEL-CARE", p.FACILITY_LEVEL.values()),
        ("ELG00014", "MANAGED-CARE-PLAN-TYPE", p.PLAN_TYPE.values()),
        ("ELG00015", "ETHNICITY-CODE", [*p.ETHNICITY.values(), p.ETHNICITY_UNSPECIFIED]),
        ("ELG00016", "RACE", [*p.RACE.values(), p.RACE_UNSPECIFIED]),
        ("ELG00016", "AMERICAN-INDIAN-ALASKA-NATIVE-INDICATOR", ("0", "1")),
        (
            "ELG00017",
            "DISABILITY-TYPE-CODE",
            [*p.DISABILITY.values(), p.DISABILITY_OTHER, p.DISABILITY_NONE],
        ),
        ("ELG00018", "1115A-DEMONSTRATION-IND", ("1",)),
        ("ELG00020", "HCBS-CHRONIC-CONDITION-NON-HEALTH-HOME-CODE", p.HCBS.values()),
        ("ELG00005", "ELIGIBILITY-TERMINATION-REASON", [c for c, _ in TERMINATION.values()]),
        ("ELG00005", "CONTINUOUS-ELIGIBILITY-CODE", ("001",)),
        ("ELG00005", "TANF-CASH-CODE", ("2",)),
        ("ELG00003", "MARITAL-STATUS", ("19", "24")),
        ("ELG00003", "INCOME-CODE", [f"{n:02d}" for n in range(1, 9)]),
    ],
)
def test_every_code_written_is_one_cms_lists_for_the_period(
    record_id: str, element: str, codes: Any
) -> None:
    _allowed(record_id, element, codes)


def test_every_value_our_records_hold_has_a_code() -> None:
    assert set(p.PLAN_TYPE) == set(enrollment.PLAN_TYPES)
    assert set(p.CHRONIC) == set(enrollment.CHRONIC_CONDITIONS)
    assert set(p.HCBS) == set(enrollment.HCBS_CONDITIONS)
    assert set(p.RACE) == set(enrollment.RACES)
    assert set(p.ETHNICITY) == set(enrollment.ETHNICITIES)
    assert set(p.DISABILITY) == set(enrollment.FunctionalDisabilityV1.model_fields)
    mfp = enrollment.MoneyFollowsThePersonV1.model_json_schema()["properties"]

    def choices(name: str) -> set[str]:
        found = mfp[name]
        options = found.get("enum") or next(o["enum"] for o in found["anyOf"] if "enum" in o)
        return set(options)

    assert choices("institution") == set(p.INSTITUTION)
    assert choices("residence") == set(p.RESIDENCE)
    assert choices("ended_reason") == set(p.MFP_ENDED)
    assert choices("reinstitutionalized_reason") == set(p.REINSTITUTIONALIZED)
    assert set(p.RACE_DESCRIBED) == {p.RACE[r] for r in enrollment.RACES_DESCRIBED}


def test_every_medicaid_reason_is_a_termination_reason_or_ends_nothing() -> None:
    load_rules()
    reasons = {
        code
        for r in RULES.all()
        # Medicaid's renewal is a rule of its own (medicaid.renewal_response).
        if r.program in (Program.MSP, Program.NON_MAGI_MEDICAID, Program.MAGI_MEDICAID)
        or r.id.startswith("medicaid.")
        for code in r.reasons
    }
    assert reasons == set(TERMINATION) | NOT_AN_END
    assert not set(TERMINATION) & NOT_AN_END
    # "Other" (22) is the only code that needs words, and has them.
    assert all((code == "22") == (text is not None) for code, text in TERMINATION.values())


@pytest.mark.parametrize(
    ("percent", "code"),
    [
        (None, None),
        (0, "01"),
        (100, "01"),
        (101, "02"),
        (133, "02"),
        (134, "03"),
        (150, "03"),
        (200, "04"),
        (255, "05"),
        (300, "06"),
        (301, "07"),
        (400, "07"),
        (401, "08"),
    ],
)
def test_income_is_banded_as_cms_bands_it(percent: int | None, code: str | None) -> None:
    assert income_code(percent) == code


def test_months_are_added_to_the_same_day_or_the_months_last() -> None:
    assert add_months(date(2021, 3, 15), 60) == date(2026, 3, 15)
    assert add_months(date(2020, 2, 29), 60) == date(2025, 2, 28)
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert add_months(date(2026, 12, 1), 1) == date(2027, 1, 1)


def test_a_county_comes_only_from_a_zip_code_in_one_county() -> None:
    assert p.county_of("02903") == "44007"  # Providence
    assert p.county_of("02840") == "44005"  # Newport
    assert p.county_of("02831") is None  # Kent and Providence: never guessed
    assert p.county_of("02861") is None  # partly in Massachusetts
    assert p.county_of("99999") is None


def test_pieces_cover_every_day_from_the_start_with_what_holds() -> None:
    nov, dec, jan = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)
    held = [(None, dec, "a"), (dec, None, "b"), (date(2026, 10, 1), date(2026, 10, 2), "old")]
    assert pieces(held, nov) == [(nov, dec, ["a"]), (dec, None, ["b"])]
    assert pieces([(dec, jan, "x")], nov) == [(nov, dec, []), (dec, jan, ["x"]), (jan, None, [])]

    def codes(on: list[str]) -> Any:
        yield (("C", "set" if on else "none"),)

    # The two stretches with nothing are not next to each other: kept apart.
    assert coded_spans([(dec, jan, "x")], nov, codes) == [
        Span(nov, dec, (("C", "none"),)),
        Span(dec, jan, (("C", "set"),)),
        Span(jan, None, (("C", "none"),)),
    ]


def _refused(code: str, attributes: dict[str, Any]) -> None:
    with pytest.raises(FactValidationError):
        REGISTRY.validate(code, attributes)


def test_what_the_fact_types_refuse() -> None:
    _refused("phone", {"number": "4011234567", "kind": "home"})  # an exchange can't start with 1
    _refused("phone", {"number": "401-555-0123", "kind": "home"})
    _refused("race_ethnicity", {"ethnicity": ["mexican", "mexican"]})
    _refused("race_ethnicity", {"ethnicity": ["not_hispanic", "cuban"]})
    _refused("race_ethnicity", {"ethnicity": ["other_hispanic"]})  # without its words
    _refused("race_ethnicity", {"ethnicity": ["cuban"], "ethnicity_other": "Dominican"})
    _refused("race_ethnicity", {"race": ["other"]})
    _refused("race_ethnicity", {"race": ["white"], "race_other": "words"})
    _refused("race_ethnicity", {"race": ["other"], "race_other": "a|b"})  # the file's separator
    _refused("race_ethnicity", {"race": ["declined", "white"]})
    _refused("race_ethnicity", {"ethnicity": ["declined", "cuban"]})
    with pytest.raises(FactValidationError):  # version 1 stays as it was
        REGISTRY.validate("race_ethnicity", {"race": ["declined"]}, version=1)
    _refused("health_home", {"spa_name": "A", "entity_name": "B", "conditions": []})
    _refused("health_home", {"spa_name": "A", "entity_name": "B", "conditions": ["other"]})
    _refused(
        "health_home",
        {"spa_name": "A", "entity_name": "B", "conditions": ["asthma", "asthma"]},
    )
    _refused(
        "pharmacy_lock_in",
        {"provider_number": "1", "provider_type": "47", "services": ["011", "011"]},
    )
    _refused("hcbs_condition", {"conditions": ["aged", "aged"]})
    mfp = {"lives_with_family": True, "institution": "nursing_facility", "residence": "apartment"}
    _refused("money_follows_the_person", mfp | {"reinstitutionalized_reason": "lost_housing"})
    REGISTRY.validate(
        "money_follows_the_person",
        mfp | {"ended_reason": "reinstitutionalized", "reinstitutionalized_reason": "requested"},
    )
    # A version 2 answer still reads, and says of itself that nobody knows who asked.
    assert "asked_by" not in REGISTRY.current("race_ethnicity", 2, {"race": ["white"]})
    _, clean = REGISTRY.validate("race_ethnicity", {"race": ["white"]})
    assert clean["asked_by"] is None
    REGISTRY.validate("race_ethnicity", {"race": ["other_asian"], "race_other": "Hmong"})
    with pytest.raises(ValidationError):
        enrollment.PhoneV1(number="4015550123", kind="pager")  # type: ignore[arg-type]
