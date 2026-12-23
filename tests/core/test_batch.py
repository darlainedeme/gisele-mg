"""Block 13's site list and clearing rule."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core import batch as cb
from gisele.core.types import Tag


def test_the_filter_keeps_unlit_settlements_of_100_to_2000_buildings_far_from_the_lines() -> None:
    b = np.array([99, 100, 2000, 2001, 500, 500, 500, 500])
    lit = np.array([False, False, False, False, True, None, np.nan, False], dtype=object)
    km = np.array([10, 10, 10, 10, 10, 10, 10, 5.0])
    assert cb.eligible(b, lit, km).tolist() == [
        False,  # too small
        True,
        True,
        False,  # too large: the rural proxy
        False,  # lit: the access-class proxy
        True,  # a missing light flag counts as unlit
        True,
        False,  # at 5 km, not more than 5
    ]


def test_classes_cut_at_their_edges() -> None:
    assert cb.classes(np.array([100, 149, 150, 1199, 1200, 2000]), cb.SIZE_EDGES).tolist() == [
        0,
        0,
        1,
        3,
        4,
        4,
    ]
    assert cb.classes(np.array([5.1, 20, 20.1, 99, 250]), cb.DIST_EDGES).tolist() == [0, 1, 1, 2, 3]


def test_every_real_province_gets_a_site_before_any_gets_two() -> None:
    prov = ["A"] * 50 + ["B"] * 30 + ["C"] * 25 + ["tiny"] * 5 + [""] * 40
    q = dict(cb.quotas(prov, 5))
    assert q == {"A": 2, "B": 2, "C": 1}  # "tiny" is an admin artefact, "" no province


def _settlements(seed: int = 1) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    prov = [p for p in "ABCDE" for _ in range(60)]
    b = rng.integers(100, 2000, len(prov)).astype(float)
    km = rng.uniform(5.5, 200.0, len(prov))
    named = rng.random(len(prov)) > 0.5
    return prov, b, km, named


def test_the_pick_is_the_same_for_the_same_list_and_seed_and_spreads_the_classes() -> None:
    prov, b, km, named = _settlements()
    a = cb.pick(prov, b, km, named, 10, 7)
    again = cb.pick(prov, b, km, named, 10, 7)
    assert [i for i, _, _ in a] == [i for i, _, _ in again]
    assert len({i for i, _, _ in a}) == 10  # no settlement twice
    assert {prov[i] for i, _, _ in a} == set("ABCDE")
    sizes = set(cb.classes(b[[i for i, _, _ in a]], cb.SIZE_EDGES).tolist())
    dists = set(cb.classes(km[[i for i, _, _ in a]], cb.DIST_EDGES).tolist())
    assert len(sizes) >= 4 and len(dists) >= 3
    assert cb.pick(prov, b, km, named, 10, 8) != a  # another seed, other villages


def test_a_named_settlement_is_preferred_within_its_slot() -> None:
    # four small settlements near the lines, the first slot's class, and 16 others
    prov = ["A"] * 20
    b = np.array([120.0] * 4 + [1500.0] * 16)
    km = np.array([10.0] * 4 + [150.0] * 16)
    named = cb.named(["Location #1", "Location #2", "Aldeia Nova", None] + ["X"] * 16)
    assert named[:4].tolist() == [False, False, True, False]
    [(i, slot, how)] = cb.pick(prov, b, km, named, 1, 3)
    assert i == 2 and how == "exact" and slot.province == "A"


def test_an_empty_slot_widens_to_its_province() -> None:
    prov = ["A"] * 20
    b = np.full(20, 1500.0)  # no small settlement
    km = np.full(20, 150.0)  # none near the lines
    [(_, slot, how)] = cb.pick(prov, b, km, np.ones(20, dtype=bool), 1, 0)
    assert slot.size_class == 0 and slot.dist_class == 0 and how == "province only"


def test_the_pick_over_its_own_slots_with_none_kept_is_the_pick() -> None:
    prov, b, km, named = _settlements()
    for n, seed in ((19, 20261005), (10, 7), (3, 1)):
        expected = cb.pick(prov, b, km, named, n, seed)
        assert cb.pick_slots(cb.slots(prov, n), prov, b, km, named, seed) == expected


def test_kept_rows_hold_their_slots_and_the_other_slots_draw_from_the_rest() -> None:
    """A redraw that keeps an earlier batch's passing sites: a kept slot keeps its row and draws
    nothing, every other slot draws as the pick does from the filtered pool and never takes a kept
    row."""
    prov, b, km, named = _settlements()
    first = cb.pick(prov, b, km, named, 10, 7)
    slot_list = [s for _, s, _ in first]
    far = km > 60.0  # the filter: a pool without the settlements near the line
    pool = np.flatnonzero(far)
    where = {int(r): k for k, r in enumerate(pool)}
    kept = {k: where[i] for k, (i, _, _) in enumerate(first) if i in where}
    assert 0 < len(kept) < 10
    sub = [prov[i] for i in pool]
    again = cb.pick_slots(slot_list, sub, b[pool], km[pool], named[pool], 7, kept=kept)
    assert [s for _, s, _ in again] == slot_list
    rows = [int(pool[i]) for i, _, _ in again]
    assert len(set(rows)) == len(rows) == 10
    for k, (i, s, how) in enumerate(again):
        if k in kept:
            assert (rows[k], how) == (first[k][0], "kept")
        else:
            assert how != "kept" and sub[i] == s.province and far[rows[k]]
    assert cb.pick_slots(slot_list, sub, b[pool], km[pool], named[pool], 7, kept=kept) == again


def test_the_distance_to_a_line_is_in_metres_in_each_points_own_utm_zone() -> None:
    # a meridian with a vertex every 0.01 degree, as gridfinder's short segments are: a
    # 2-degree chord would sit 49 m off the meridian in UTM at its middle
    line = shapely.LineString([(36.0, y) for y in np.linspace(-16.0, -14.0, 201)])
    lon = np.array([35.9, 36.1, 36.0, 34.0])
    lat = np.full(4, -15.0)
    d = cb.line_distance_m(lon, lat, [line])
    # 0.1 degree of longitude at 15 S is 10,755 m on the ellipsoid; UTM's scale stays
    # within 0.1% this near a zone's central meridian
    assert d[0] == pytest.approx(10_755, rel=2e-3) and d[1] == pytest.approx(10_755, rel=2e-3)
    assert d[2] == pytest.approx(0.0, abs=1e-6)
    assert d[3] == pytest.approx(215_090, rel=2e-3)
    assert np.isinf(cb.line_distance_m(lon, lat, [])).all()
    assert cb.line_distance_m(np.zeros(0), np.zeros(0), [line]).shape == (0,)


@pytest.mark.parametrize(("buildings", "grid_km"), [(120, 10), (120, 150), (1500, 10), (1500, 150)])
def test_inclusion_probabilities_on_a_known_frame(buildings: int, grid_km: int) -> None:
    # Two named sites compete for one slot at each fallback level. The other 18 in A
    # are unnamed; the tiny and missing provinces have no quota. True pi: .5, .5, 0...
    prov = ["A"] * 20 + ["tiny"] * 19 + [""] * 20
    b = np.full(len(prov), buildings)
    km = np.full(len(prov), grid_km)
    named = np.ones(len(prov), dtype=bool)
    named[2:20] = False
    probabilities = cb.inclusion_probabilities(prov, b, km, named, 1)
    np.testing.assert_allclose(probabilities[:2], [0.5, 0.5], atol=0.05, rtol=0)
    np.testing.assert_array_equal(probabilities[2:], 0.0)
    assert probabilities.sum() == 1.0
    # With two slots both named sites must be selected, each once per draw.
    both = cb.inclusion_probabilities(prov, b, km, named, 2, draws=10, seed=37)
    np.testing.assert_array_equal(both, [1.0, 1.0] + [0.0] * (len(prov) - 2))


def test_replays_keep_the_default_batch_draw_and_frame_exactly_unchanged() -> None:
    # Captured before adding the estimator, using select's defaults.
    prov, b, km, named = _settlements()
    frame = (prov.copy(), b.copy(), km.copy(), named.copy())
    rows = [40, 79, 163, 191, 269, 18, 96, 126, 211, 288, 16, 100, 175, 190, 245, 43, 73, 133, 200]
    how = [
        "any distance",
        "exact",
        "exact",
        "exact",
        "exact",
        "any size",
        "exact",
        "exact",
        "exact",
        "exact",
        "any size",
        "exact",
        "exact",
        "exact",
        "exact",
        "any size",
        "any distance",
        "any distance",
        "exact",
    ]
    expected = [
        (row, cb.Slot("ABCDE"[k % 5], k % 5, k % 4), met)
        for k, (row, met) in enumerate(zip(rows, how, strict=True))
    ]
    assert cb.pick(prov, b, km, named, 19, 20261005) == expected
    probabilities = cb.inclusion_probabilities(prov, b, km, named, 19, draws=12, seed=7)
    again = cb.inclusion_probabilities(prov, b, km, named, 19, draws=12, seed=7)
    np.testing.assert_array_equal(probabilities, again)
    counts = np.zeros(len(prov), dtype=int)
    for seed in range(7, 19):
        for row, _, _ in cb.pick(prov, b, km, named, 19, seed):
            counts[row] += 1
    np.testing.assert_array_equal(probabilities, counts / 12)
    assert cb.pick(prov, b, km, named, 19, 20261005) == expected
    for original, after in zip(frame, (prov, b, km, named), strict=True):
        np.testing.assert_array_equal(original, after)


@pytest.mark.parametrize("kwargs", [{"draws": 0}, {"draws": -1}, {"n": -1}, {"seed": -1}])
def test_inclusion_probabilities_reject_invalid_replay_parameters(kwargs: dict[str, int]) -> None:
    prov, b, km, named = _settlements()
    with pytest.raises(ValueError, match="must be"):
        cb.inclusion_probabilities(prov, b, km, named, **{"n": 19, **kwargs})


def test_inclusion_probabilities_handle_empty_frames_and_no_slots() -> None:
    empty = np.array([])
    assert cb.inclusion_probabilities([], empty, empty, empty, 19, draws=1).size == 0
    prov, b, km, named = _settlements()
    np.testing.assert_array_equal(cb.inclusion_probabilities(prov, b, km, named, 0, draws=1), 0)
    with pytest.raises(ValueError, match="same length"):
        cb.inclusion_probabilities(prov, b[:-1], km, named, 19)


def test_the_failure_point_is_the_farthest_from_every_settlement() -> None:
    lon = np.array([37.5, 37.6])
    lat = np.array([-12.0, -12.0])
    x, y, d = cb.empty_point(lon, lat, (37.5, -12.5, 38.2, -11.9), step=0.1)
    assert x > 38.0 and y < -12.3 and d > 50


def test_a_site_clears_only_against_a_threshold() -> None:
    # Mozambique has no RBF per connection on record: never a yes
    assert cb.clears(100.0, None) == "no threshold on record"
    assert cb.clears(None, None) == "no threshold on record"
    assert cb.clears(300.0, 350.0) is True
    assert cb.clears(351.0, 350.0) is False
    assert cb.clears(None, 350.0) is None  # a failed run has no figure
    assert cb.PARAMS["clear_threshold_usd_per_connection"].value is None


def test_the_dares_lines_are_references_and_only_read_the_table() -> None:
    refs = cb.REFERENCES
    assert [p.value for p in refs.values()] == [350.0, 600.0]
    assert all(p.tag is Tag.REFERENCE for p in refs.values())
    assert cb.against_references(350.0) == "at or below USD 350"
    assert cb.against_references(351.0) == "USD 350 to 600"
    assert cb.against_references(600.5) == "above USD 600"
    assert cb.against_references(None) is None
