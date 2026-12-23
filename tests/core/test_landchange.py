"""Land-cover change counts: class shares inside the polygon and its ring by pixel centre, tree
cover lost by year in hectares, on hand-made windows."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core import landchange as lc
from gisele.core.types import RasterWindow


def window(data: np.ndarray, x0: float = 0.0, y1: float = 100.0, px: float = 10.0) -> RasterWindow:
    return RasterWindow(np.asarray(data), (px, 0.0, x0, 0.0, -px, y1), "EPSG:32737", 0.0)


def test_shares_count_pixel_centres_inside_the_polygon_and_skip_no_observation() -> None:
    data = np.full((10, 10), 11, dtype=np.uint8)  # rangeland
    data[:, :5] = 5  # crops in the west half
    data[0, 0] = 10  # a cloud, observed nothing
    win = window(data)
    poly = shapely.box(0, 0, 100, 100)
    mi, mr = lc.masks(win, poly, lc.ring_of(poly, 50.0))
    assert mi.sum() == 100 and mr.sum() == 0  # the ring lies outside the window
    shares = lc.class_shares(win.data, mi, (5, 11), skip=(0, 10))
    assert shares == {5: round(49 / 99, 6), 11: round(50 / 99, 6)}
    assert sum(shares.values()) == pytest.approx(1.0, abs=1e-6)
    assert lc.observed(win.data, mi, skip=(0, 10)) == 99


def test_the_ring_excludes_the_polygon() -> None:
    win = window(np.full((20, 20), 2, dtype=np.uint8), x0=-50.0, y1=150.0)
    poly = shapely.box(0, 0, 100, 100)
    mi, mr = lc.masks(win, poly, lc.ring_of(poly, 30.0))
    assert not (mi & mr).any()
    assert mi.sum() == 100
    # the 30 m ring holds the pixel centres within 30 m of the box, corners rounded
    assert 0 < mr.sum() < 20 * 20 - 100


def test_no_observed_pixel_gives_no_shares() -> None:
    win = window(np.zeros((4, 4), dtype=np.uint8))
    mi, _ = lc.masks(win, shapely.box(0, 60, 40, 100), shapely.Polygon())
    assert lc.class_shares(win.data, mi, (1, 2), skip=(0,)) == {}


def test_merged_shares_weigh_tiles_by_their_observed_pixels() -> None:
    merged = lc.merge_shares({"36L": ({2: 1.0}, 30), "37L": ({11: 1.0}, 10)})
    assert merged == {2: 0.75, 11: 0.25}


def test_loss_by_year_sums_to_the_total_and_counts_only_tree_cover() -> None:
    # a degree window on the equator: each 1 x 1 km pixel is about 100 ha
    px = 1 / 111.32
    loss = np.array([[0, 1], [23, 5]], dtype=np.uint8)
    cover = np.array([[80, 80], [80, 10]], dtype=np.uint8)  # the 2005 pixel has no tree cover
    lw = RasterWindow(loss, (px, 0.0, 30.0, 0.0, -px, 0.0045), "EPSG:4326", None)
    cw = RasterWindow(cover, lw.transform, "EPSG:4326", None)
    m = np.ones((2, 2), dtype=bool)
    r = lc.loss_by_year(lw, cw, m, 2001, 2023)
    assert r["loss_ha"][2001] > 0 and r["loss_ha"][2023] > 0 and r["loss_ha"][2005] == 0.0
    assert r["loss_total_ha"] == pytest.approx(sum(r["loss_ha"].values()), abs=1e-6)
    assert r["tree_cover_2000_ha"] == pytest.approx(3 * r["loss_ha"][2001], rel=1e-3)
    assert r["loss_ha"][2001] == pytest.approx(100.0 * 110_574 / 111_320, rel=1e-3)


def test_regroup_maps_value_ranges_to_one_code_and_the_rest_to_other() -> None:
    data = np.array([[0, 18, 19, 48], [100, 244, 250, 255]], dtype=np.uint8)
    groups = {1: ("sparse", ((0, 18),)), 3: ("trees", ((25, 48),)), 7: ("crops", ((244, 244),))}
    out = lc.regroup(data, groups, 255)
    assert out.tolist() == [[1, 1, 255, 3], [255, 7, 255, 255]]


def test_the_maps_disagree_from_the_threshold_largest_gap_first() -> None:
    io = {"rangeland": 0.95, "crops": 0.02, "built area": 0.03}
    glad = {"cropland": 0.70, "built-up": 0.12, "dense short vegetation": 0.18}
    d = lc.disagreements(io, glad, pp=10.0)
    assert [(x["io_class"], x["gap_pp"]) for x in d] == [("crops", 68.0)]
    assert lc.disagreements(io, glad, pp=5.0)[1] == {
        "io_class": "built area",
        "glad_class": "built-up",
        "io": 0.03,
        "glad": 0.12,
        "gap_pp": 9.0,
    }
    assert lc.disagreements(io, io | {"cropland": 0.02, "built-up": 0.03}) == []


def test_the_band_letter_follows_mgrs() -> None:
    assert lc.utm_band(-13.67) == "L"
    assert lc.utm_band(-26.0) == "J"
    assert lc.utm_band(0.5) == "N"
    assert lc.utm_band(83.0) == "X"


def test_the_rings_at_2_5_and_10_km_are_bands_that_never_overlap() -> None:
    poly = shapely.box(0, 0, 1000, 1000)
    bands = lc.rings_of(poly)
    assert [(i, o) for i, o, _ in bands] == [(0.0, 2000.0), (2000.0, 5000.0), (5000.0, 10000.0)]
    assert bands[0][2].equals(lc.ring_of(poly))
    for k, (_, _, g) in enumerate(bands):
        assert not g.intersects(poly.buffer(-1))
        for _, _, h in bands[k + 1 :]:
            assert g.intersection(h).area < 1e-6 * g.area
    whole = poly.buffer(10000).difference(poly)
    assert sum(g.area for _, _, g in bands) == pytest.approx(whole.area, rel=1e-6)


def test_what_became_what_counts_each_pixel_once_in_hectares() -> None:
    first = np.array([[1, 1, 2], [2, 0, 3], [1, 2, 9]], dtype=np.uint8)
    last = np.array([[1, 2, 2], [3, 1, 3], [10, 2, 1]], dtype=np.uint8)
    mask = np.ones((3, 3), dtype=bool)
    mask[2, 2] = False
    classes = {1: "trees", 2: "crops", 3: "built area"}
    got = lc.transitions(first, last, mask, classes, 0.01, skip=(0, 10))
    # (1,1): nodata in the first year, (2,0): clouds in the last, (2,2): masked out
    assert got == pytest.approx(
        {
            ("trees", "trees"): 0.01,
            ("trees", "crops"): 0.01,
            ("crops", "crops"): 0.02,
            ("crops", "built area"): 0.01,
            ("built area", "built area"): 0.01,
        }
    )
    assert lc.transitions(first, last, np.zeros((3, 3), dtype=bool), classes, 0.01) == {}
