"""CI's parallel jobs (``--shard``) and long property tests in parts (``in_parts``)."""

import pytest
from hypothesis import strategies as st

from tests.conftest import shard
from tests.in_parts import in_parts


@pytest.mark.parametrize("n", [1, 2, 4, 7])
def test_every_test_is_in_exactly_one_shard(n: int) -> None:
    weights = [650.0, 360.0, 1.0, 1.0, 166.0] + [1.0] * 300 + [48.0, 3.0]
    parts = [shard(weights, k, n) for k in range(1, n + 1)]
    everyone = sorted(i for part in parts for i in part)
    assert everyone == list(range(len(weights)))


def test_the_shards_take_about_as_long() -> None:
    weights = [110.0] * 6 + [90.0] * 4 + [80.0] * 6 + [1.0] * 3500
    loads = [sum(weights[i] for i in shard(weights, k, 4)) for k in range(1, 5)]
    assert max(loads) - min(loads) <= max(weights)


@pytest.mark.parametrize("k", [0, 5])
def test_a_shard_outside_them_is_refused(k: int) -> None:
    with pytest.raises(pytest.UsageError):
        shard([1.0, 2.0], k, 4)


def test_a_property_in_parts_checks_at_least_as_many_examples_each_its_own() -> None:
    seen: list[list[int]] = [[], [], []]
    current = [0]

    def body(value: int) -> None:
        seen[current[0]].append(value)

    test = in_parts(3, 30, 6.0, st.integers(0, 10**9))(body)
    for part in range(3):
        current[0] = part
        test(part)
    assert sum(map(len, seen)) >= 30
    assert seen[0] != seen[1] != seen[2]
    assert test.__name__ == "body"
    (mark,) = [m for m in test.pytestmark if m.name == "slow"]  # type: ignore[attr-defined]
    assert mark.kwargs == {"seconds": 2.0}
