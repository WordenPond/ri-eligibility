"""Federal reference parameters (#24), checked against each other and the published tables.

Each check here is independent of the YAML: published figures copied from the source tables,
or arithmetic relationships the sources state (300 percent of the SSI rate, five times the
CSRA minimum, 30 percent of the minimum allowance, $1,500 per person for burial).
"""

import itertools
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlparse

import pytest

from app.params import ParameterError, ParameterSet, load_tree, periods

FILES = [f for f in load_tree() if f.id.startswith("federal.")]
PARAMS = ParameterSet.from_files(FILES, allow_drafts=True)
OFFICIAL_HOSTS = {
    "www.govinfo.gov",
    "www.federalregister.gov",
    "www.cms.gov",
    "www.medicaid.gov",
    "www.ecfr.gov",
    "www.ssa.gov",
    "www.irs.gov",
}
YEARS = (2024, 2025, 2026, 2027)
# The 2016 poverty guidelines add 4,140, then 4,150 and 4,160 per person (81 FR 4036), which a
# constant amount per person can't hold: that year is the table by size instead.
KNOWN_GAPS = {("federal.fpl.additional_person_annual", date(2016, 1, 25))}
# Held only for the years whose guidelines aren't a constant step.
BY_SIZE = "federal.fpl.by_size_annual"


def value(parameter_id: str, on: date) -> object:
    return PARAMS.get(parameter_id, on).value


def test_every_federal_figure_is_cited_to_an_official_source_with_no_gaps() -> None:
    assert len(FILES) == 20
    for parameter in FILES:
        if parameter.id == BY_SIZE:
            continue
        held = periods(parameter)
        assert urlparse(str(held[0].citation.url)).hostname in OFFICIAL_HOSTS, parameter.id
        for earlier, later in itertools.pairwise(held):
            gap = (parameter.id, earlier.end) in KNOWN_GAPS
            assert earlier.end == later.start or gap, parameter.id
            assert urlparse(str(later.citation.url)).hostname in OFFICIAL_HOSTS
        assert held[-1].end is None, parameter.id
        # Every figure covers the whole 2024 benefit year onward.
        assert held[0].start <= date(2024, 1, 11), parameter.id


# HHS poverty guidelines as printed in the notices' tables (household sizes 1 to 8).
POVERTY_TABLES = {
    date(2014, 1, 22): {
        "contiguous": [11670, 15730, 19790, 23850, 27910, 31970, 36030, 40090],
        "alaska": [14580, 19660, 24740, 29820, 34900, 39980, 45060, 50140],
        "hawaii": [13420, 18090, 22760, 27430, 32100, 36770, 41440, 46110],
    },
    date(2015, 1, 22): {
        "contiguous": [11770, 15930, 20090, 24250, 28410, 32570, 36730, 40890],
        "alaska": [14720, 19920, 25120, 30320, 35520, 40720, 45920, 51120],
        "hawaii": [13550, 18330, 23110, 27890, 32670, 37450, 42230, 47010],
    },
    date(2017, 1, 26): {
        "contiguous": [12060, 16240, 20420, 24600, 28780, 32960, 37140, 41320],
        "alaska": [15060, 20290, 25520, 30750, 35980, 41210, 46440, 51670],
        "hawaii": [13860, 18670, 23480, 28290, 33100, 37910, 42720, 47530],
    },
    date(2018, 1, 13): {
        "contiguous": [12140, 16460, 20780, 25100, 29420, 33740, 38060, 42380],
        "alaska": [15180, 20580, 25980, 31380, 36780, 42180, 47580, 52980],
        "hawaii": [13960, 18930, 23900, 28870, 33840, 38810, 43780, 48750],
    },
    date(2019, 1, 11): {
        "contiguous": [12490, 16910, 21330, 25750, 30170, 34590, 39010, 43430],
        "alaska": [15600, 21130, 26660, 32190, 37720, 43250, 48780, 54310],
        "hawaii": [14380, 19460, 24540, 29620, 34700, 39780, 44860, 49940],
    },
    date(2020, 1, 14): {
        "contiguous": [12760, 17240, 21720, 26200, 30680, 35160, 39640, 44120],
        "alaska": [15950, 21550, 27150, 32750, 38350, 43950, 49550, 55150],
        "hawaii": [14680, 19830, 24980, 30130, 35280, 40430, 45580, 50730],
    },
    date(2021, 1, 13): {
        "contiguous": [12880, 17420, 21960, 26500, 31040, 35580, 40120, 44660],
        "alaska": [16090, 21770, 27450, 33130, 38810, 44490, 50170, 55850],
        "hawaii": [14820, 20040, 25260, 30480, 35700, 40920, 46140, 51360],
    },
    date(2022, 1, 12): {
        "contiguous": [13590, 18310, 23030, 27750, 32470, 37190, 41910, 46630],
        "alaska": [16990, 22890, 28790, 34690, 40590, 46490, 52390, 58290],
        "hawaii": [15630, 21060, 26490, 31920, 37350, 42780, 48210, 53640],
    },
    date(2023, 1, 12): {
        "contiguous": [14580, 19720, 24860, 30000, 35140, 40280, 45420, 50560],
        "alaska": [18210, 24640, 31070, 37500, 43930, 50360, 56790, 63220],
        "hawaii": [16770, 22680, 28590, 34500, 40410, 46320, 52230, 58140],
    },
    date(2024, 1, 11): {
        "contiguous": [15060, 20440, 25820, 31200, 36580, 41960, 47340, 52720],
        "alaska": [18810, 25540, 32270, 39000, 45730, 52460, 59190, 65920],
        "hawaii": [17310, 23500, 29690, 35880, 42070, 48260, 54450, 60640],
    },
    date(2025, 1, 15): {
        "contiguous": [15650, 21150, 26650, 32150, 37650, 43150, 48650, 54150],
        "alaska": [19550, 26430, 33310, 40190, 47070, 53950, 60830, 67710],
        "hawaii": [17990, 24320, 30650, 36980, 43310, 49640, 55970, 62300],
    },
    date(2026, 1, 13): {
        "contiguous": [15960, 21640, 27320, 33000, 38680, 44360, 50040, 55720],
        "alaska": [19950, 27050, 34150, 41250, 48350, 55450, 62550, 69650],
        "hawaii": [18360, 24890, 31420, 37950, 44480, 51010, 57540, 64070],
    },
}


@pytest.mark.parametrize("effective", sorted(POVERTY_TABLES))
def test_the_poverty_guidelines_reproduce_the_published_tables(effective: date) -> None:
    first = value("federal.fpl.first_person_annual", effective)
    extra = value("federal.fpl.additional_person_annual", effective)
    assert isinstance(first, dict) and isinstance(extra, dict)
    for region, table in POVERTY_TABLES[effective].items():
        computed = [first[region] + extra[region] * (size - 1) for size in range(1, 9)]
        assert computed == table, region
    # Until the day before, the previous guideline applies; nothing is held before 2014's.
    day_before = effective - timedelta(days=1)
    if effective == min(POVERTY_TABLES):
        with pytest.raises(ParameterError, match="no value on 2014-01-21"):
            value("federal.fpl.first_person_annual", day_before)
    else:
        assert value("federal.fpl.first_person_annual", day_before) != first


# 81 FR 4036, as printed: sizes 1 to 8, then the amount for each person over 8.
TABLE_2016 = {
    "contiguous": ([11880, 16020, 20160, 24300, 28440, 32580, 36730, 40890], 4160),
    "alaska": ([14840, 20020, 25200, 30380, 35560, 40740, 45920, 51120], 5200),
    "hawaii": ([13670, 18430, 23190, 27950, 32710, 37470, 42230, 47010], 4780),
}


def test_2016_is_its_published_table_and_has_no_constant_step() -> None:
    on = date(2016, 6, 1)
    first = value("federal.fpl.first_person_annual", on)
    table = value(BY_SIZE, on)
    assert isinstance(first, dict) and isinstance(table, dict)
    expected: dict[str, int] = {}
    for region, (sizes, over) in TABLE_2016.items():
        assert first[region] == sizes[0]
        expected |= {f"{region}_{n}": amount for n, amount in enumerate(sizes, start=1)}
        expected[f"{region}_each_over_8"] = over
    assert table == expected
    with pytest.raises(ParameterError, match="no value on 2016-06-01"):
        value("federal.fpl.additional_person_annual", on)
    # The table is held for exactly the 2016 guideline year.
    [held] = periods(next(f for f in FILES if f.id == BY_SIZE))
    assert (held.start, held.end) == (date(2016, 1, 25), date(2017, 1, 26))


@pytest.mark.parametrize("year", YEARS)
def test_ssi_figures_agree_with_each_other(year: int) -> None:
    on = date(year, 1, 1)
    rate = value("federal.ssi.federal_benefit_rate", on)
    assert isinstance(rate, dict)
    assert value("federal.ssi.special_income_level", on) == 3 * rate["individual"]
    assert rate["individual"] < rate["couple"] < 2 * rate["individual"]
    sga = value("federal.ssi.substantial_gainful_activity", on)
    assert isinstance(sga, dict) and sga["non_blind"] < sga["blind"]
    assert value("federal.ssi.resource_limit", on) == {"individual": 2000, "couple": 3000}


@pytest.mark.parametrize("year", YEARS)
def test_spousal_impoverishment_figures_agree_with_each_other(year: int) -> None:
    on = date(year, 1, 1)
    csra = value("federal.spousal_impoverishment.community_spouse_resource_allowance", on)
    assert isinstance(csra, dict) and csra["maximum"] == 5 * csra["minimum"]
    equity = value("federal.spousal_impoverishment.home_equity_limit", on)
    assert isinstance(equity, dict) and equity["minimum"] < equity["maximum"]
    july = date(year if year < 2027 else 2026, 7, 1)
    minimum = value("federal.spousal_impoverishment.minimum_monthly_maintenance_needs", july)
    housing = value("federal.spousal_impoverishment.housing_allowance", july)
    assert isinstance(minimum, dict) and isinstance(housing, dict)
    for region in ("contiguous", "alaska", "hawaii"):
        thirty_percent = (minimum[region] * Decimal("0.3")).quantize(Decimal("0.01"), ROUND_HALF_UP)
        assert housing[region] == thirty_percent, region
    maximum = value("federal.spousal_impoverishment.maximum_monthly_maintenance_needs", on)
    assert isinstance(maximum, Decimal) and minimum["contiguous"] < maximum


def test_the_july_figures_change_on_july_first() -> None:
    parameter = "federal.spousal_impoverishment.minimum_monthly_maintenance_needs"
    june, july = value(parameter, date(2026, 6, 30)), value(parameter, date(2026, 7, 1))
    assert isinstance(june, dict) and isinstance(july, dict)
    assert (june["contiguous"], july["contiguous"]) == (Decimal("2643.75"), Decimal("2705.00"))


@pytest.mark.parametrize("year", YEARS)
def test_medicare_and_subsidy_resource_figures(year: int) -> None:
    on = date(year, 1, 1)
    lis = value("federal.lis.resource_limit", on)
    assert isinstance(lis, dict)
    assert lis["individual_with_burial"] == lis["individual"] + 1500
    assert lis["couple_with_burial"] == lis["couple"] + 3000
    msp = value("federal.msp.resource_limit", on)
    assert isinstance(msp, dict) and msp["individual"] < lis["individual"]
    part_a = value("federal.medicare.part_a_premium", on)
    assert isinstance(part_a, dict) and part_a["reduced"] < part_a["full"]


def test_spot_values_from_the_sources() -> None:
    jan_2027 = date(2027, 1, 1)
    assert value("federal.ssi.federal_benefit_rate", jan_2027) == {
        "individual": 1029,
        "couple": 1544,
    }
    assert value("federal.medicare.part_b_standard_premium", jan_2027) == Decimal("209.40")
    assert value("federal.medicare.part_b_standard_premium", date(2026, 12, 31)) == Decimal(
        "202.90"
    )
    assert value("federal.msp.resource_limit", jan_2027) == {"individual": 10320, "couple": 15470}
    assert value("federal.lis.resource_limit", date(2024, 6, 1))["individual"] == 15720  # type: ignore[index]
