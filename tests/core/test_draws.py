"""Random numbers keyed by building and household, not by position."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from gisele.core import draws as kd

SEED = 20260924


def _draws(ids: list[str], n: int = 50, stream: str = "s", seed: int = SEED) -> np.ndarray:
    return kd.KeyedDraws(seed, 3, stream, kd.keys(ids)).random((n, len(ids)))


def test_a_column_depends_only_on_its_key() -> None:
    a = _draws(["a", "b", "c"])
    b = _draws(["c", "x", "a"])
    assert np.array_equal(a[:, 0], b[:, 2])  # "a" wherever it sits
    assert np.array_equal(a[:, 2], b[:, 0])  # "c"
    assert not np.array_equal(a[:, 1], b[:, 1])  # "b" and "x" differ


def test_a_draw_is_the_same_whatever_the_number_of_draws() -> None:
    ids = [f"b{i:04d}" for i in range(300)]
    assert np.array_equal(_draws(ids, 10), _draws(ids, 200)[:10])
    # past the chunk size too, where every row is a chunk of its own
    wide = kd.keys(range(70_000))
    few = kd.KeyedDraws(SEED, 3, "s", wide).random((3, 70_000))
    more = kd.KeyedDraws(SEED, 3, "s", wide).random((5, 70_000))
    assert np.array_equal(few, more[:3])


def test_seeds_streams_and_calls_give_their_own_numbers() -> None:
    ids = ["a", "b"]
    assert np.array_equal(_draws(ids), _draws(ids))  # a fresh object starts afresh
    assert not np.array_equal(_draws(ids), _draws(ids, stream="t"))
    assert not np.array_equal(_draws(ids), _draws(ids, seed=SEED + 1))
    d = kd.KeyedDraws(SEED, 3, "s", kd.keys(ids))
    first, second = d.random((50, 2)), d.random((50, 2))
    assert np.array_equal(first, _draws(ids)) and not np.array_equal(first, second)
    with pytest.raises(ValueError, match="3 columns asked of 2 keys"):
        d.random((50, 3))


def test_uniforms_and_normals_have_their_distributions() -> None:
    ids = [f"b{i:05d}" for i in range(2_000)]
    u = _draws(ids, 200).ravel()
    assert u.min() > 0.0 and u.max() < 1.0
    assert u.mean() == pytest.approx(0.5, abs=0.002)
    assert u.var() == pytest.approx(1 / 12, rel=0.01)
    assert stats.kstest(u, "uniform").pvalue > 0.001
    z = kd.KeyedDraws(SEED, 3, "n", kd.keys(ids)).standard_normal((200, 2_000)).ravel()
    assert np.isfinite(z).all()
    assert z.mean() == pytest.approx(0.0, abs=0.005) and z.std() == pytest.approx(1.0, rel=0.01)
    assert stats.kstest(z, "norm").pvalue > 0.001


def test_neighbouring_ids_and_households_are_uncorrelated() -> None:
    n = 400
    for columns in (
        kd.keys([f"b{i:04d}" for i in range(300)]),  # ids one character apart
        kd.sub_keys(np.repeat(kd.keys(["b0000"]), 300), np.arange(300)),  # one building
    ):
        u = kd.KeyedDraws(SEED, 3, "s", columns).random((n, len(columns)))
        c = np.corrcoef(u.T)[~np.eye(len(columns), dtype=bool)]
        assert c.std() == pytest.approx(1 / np.sqrt(n), rel=0.1)
        assert np.abs(c).max() < 6 / np.sqrt(n)


def test_repeated_ids_and_households_keep_their_own_keys() -> None:
    k = kd.keys(["a", "a", "b"])
    assert len(set(k.tolist())) == 3 and k[0] == kd.keys(["a"])[0]
    # household r of a building keeps its key whatever the other households are
    a, b = kd.keys(["a", "b"])
    one = kd.sub_keys(np.array([a, a, b]), np.array([0, 1, 0]))
    two = kd.sub_keys(np.array([b, a]), np.array([0, 0]))
    assert one[0] == two[1] and one[2] == two[0]
    assert len(set(one.tolist())) == 3
