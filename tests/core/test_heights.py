"""The 3D village view's height rule: the maximum of the height raster within 2 m of a footprint,
kept at 2 m or more, else 3 m a storey."""

from __future__ import annotations

import numpy as np
import shapely

from gisele.core import heights as ch
from gisele.core.types import RasterWindow

PX = 0.5
MISSING = -99.0


def window(
    x0: float, y1: float, values: np.ndarray, nodata: float | None = MISSING
) -> RasterWindow:
    return RasterWindow(
        data=values.astype(np.float32),
        transform=(PX, 0.0, x0, 0.0, -PX, y1),
        crs="EPSG:32737",
        nodata=nodata,
    )


def paint(
    grid: np.ndarray, x0: float, y1: float, box: tuple[float, float, float, float], v: float
) -> None:
    """Set the pixels whose centre lies in `box` (metres) to `v`."""
    bx0, by0, bx1, by1 = box
    h, w = grid.shape
    xs = x0 + (np.arange(w) + 0.5) * PX
    ys = y1 - (np.arange(h) + 0.5) * PX
    cols = (xs >= bx0) & (xs <= bx1)
    rows = (ys >= by0) & (ys <= by1)
    grid[np.ix_(rows, cols)] = v


# four footprints, 10 m squares 30 m apart, in a 140 m x 20 m strip
FOOT = [shapely.box(10 + 30 * i, 5, 20 + 30 * i, 15) for i in range(4)]


def strip() -> tuple[np.ndarray, float, float]:
    grid = np.zeros((40, 280))
    x0, y1 = 0.0, 20.0
    paint(grid, x0, y1, (12, 7, 18, 13), 4.5)  # a: a measured 4.5 m roof
    paint(grid, x0, y1, (42, 7, 48, 13), 1.5)  # b: the product's blur, below 2 m
    # c: nothing above zero
    paint(grid, x0, y1, (95, 0, 140, 20), MISSING)  # d: no imagery under it or its buffer
    return grid, x0, y1


def test_the_four_cases_of_the_rule() -> None:
    grid, x0, y1 = strip()
    out = np.full(4, np.nan)
    ch.accumulate_max(FOOT, window(x0, y1, grid), 2.0, out)
    drawn, measured = ch.heights(out, np.array([np.nan, np.nan, 2.0, np.nan]))
    assert out[0] == 4.5 and out[1] == 1.5 and out[2] == 0.0 and np.isnan(out[3])
    assert drawn.tolist() == [4.5, 3.0, 6.0, 3.0]
    assert measured.tolist() == [True, False, False, False]


def test_windows_in_any_order_or_split_give_the_same_maximum() -> None:
    grid, x0, y1 = strip()
    whole = np.full(4, np.nan)
    ch.accumulate_max(FOOT, window(x0, y1, grid), 2.0, whole)
    # the strip cut at x = 15 m, through footprint a, read right half first
    left = window(x0, y1, grid[:, :30])
    right = window(x0 + 30 * PX, y1, grid[:, 30:])
    split = np.full(4, np.nan)
    ch.accumulate_max(FOOT, right, 2.0, split)
    ch.accumulate_max(FOOT, left, 2.0, split)
    np.testing.assert_array_equal(np.nan_to_num(whole, nan=-1), np.nan_to_num(split, nan=-1))


def test_a_roof_beyond_the_buffer_is_not_the_buildings() -> None:
    grid = np.zeros((40, 80))
    paint(grid, 0.0, 20.0, (23, 7, 26, 13), 7.0)  # a neighbour 3 m past the footprint's edge
    out = np.full(1, np.nan)
    ch.accumulate_max([shapely.box(10, 5, 20, 15)], window(0.0, 20.0, grid), 2.0, out)
    assert out[0] == 0.0
    out = np.full(1, np.nan)
    ch.accumulate_max([shapely.box(10, 5, 20, 15)], window(0.0, 20.0, grid), 3.5, out)
    assert out[0] == 7.0


def test_a_measured_height_wins_over_num_floors() -> None:
    drawn, measured = ch.heights(np.array([5.0]), np.array([3.0]))
    assert drawn.tolist() == [5.0] and measured.tolist() == [True]


def test_the_rule_is_a_set_of_tagged_placeholders() -> None:
    assert {k: p.value for k, p in ch.PARAMS.items()} == {
        "buffer_m": 2.0,
        "min_m": 2.0,
        "storey_m": 3.0,
    }
    assert ch.MEASURED_TAG.value != ch.FALLBACK_TAG.value
