"""The density-tercile calibration test (gisele.data.homestead_density)."""

from __future__ import annotations

import numpy as np

from gisele.data import homestead_density as hd
from gisele.data import homesteads as dhs


def test_density_counts_the_3_by_3_cells_per_hectare():
    lon0, lat0 = 36.0, -16.0
    c = hd.CELL_DEG
    # nine points in one cell, one in the next cell east, one three cells away
    lon = np.r_[np.full(9, lon0), lon0 + c, lon0 + 3 * c]
    lat = np.full(11, lat0)
    got = hd.neighbourhood(lon, lat, lon[[0, 10]], lat[[0, 10]], lon0, lat0)
    side = c * hd.M_PER_DEG
    block = 9 * side * side * np.cos(np.radians(lat0)) / 1e4
    assert np.allclose(got, [10 / block, 1 / block])


def test_a_cell_s_persons_are_shared_equally_among_its_buildings():
    cell = np.array([7, 7, 9, 11], dtype=np.uint64)
    got = hd.shared_by_cell(cell, np.array([9, 7, 5], dtype=np.uint64), np.r_[4.0, 10.0, 99.0])
    assert got.tolist() == [5.0, 5.0, 4.0, 0.0]


def test_terciles_split_each_group_by_count_and_ties_go_up():
    group = np.r_[np.zeros(6, int), np.ones(3, int)]
    value = np.r_[1.0, 2, 3, 4, 5, 6, 7, 7, 7]
    _, t = hd.terciles(group, value, 2)
    assert t[:6].tolist() == [0, 0, 1, 1, 2, 2]
    assert t[6:].tolist() == [2, 2, 2]


def test_the_terciles_targets_add_up_to_the_district_s():
    adm = dhs.Admin(
        prov_codes=["MZ-A"],
        prov_names=["A"],
        dist_names=["one", "two"],
        dist_prov=np.array([0, 0]),
        dist_polys=[None, None],
        dist_bounds=np.zeros((2, 4)),
    )
    census = dhs.Census(
        households=np.array([1000.0, 500.0]),
        persons=np.array([4500.0, 2200.0]),
        size=np.array([[4.0, 4.6]]),
        growth=np.array([[1.2, 1.3]]),
        sources=("test",),
    )
    persons = np.array([[3000.0, 1000.0, 500.0], [2000.0, 0.0, 300.0]])
    share = np.array([[[0.2, 0.3, 0.5], [0.1, 0.1, 0.8]], [[1 / 3, 1 / 3, 1 / 3], [0.0, 0.0, 1.0]]])
    persons2 = np.zeros((6, 3))
    for c in (0, 1):
        persons2[:, c] = (persons[:, c][:, None] * share[:, c, :]).reshape(-1)
    persons2[2::3, 2] = persons[:, 2]
    a2 = dhs.Admin(
        prov_codes=["MZ-A"] * 3,
        prov_names=["A0", "A1", "A2"],
        dist_names=[f"{d} {t}" for d in ("one", "two") for t in range(3)],
        dist_prov=np.array([0, 1, 2, 0, 1, 2]),
        dist_polys=[None] * 6,
        dist_bounds=np.zeros((6, 4)),
    )
    c2 = hd.pseudo_census(census, persons, persons2, adm)
    t1, _ = dhs.targets(census, adm, persons)
    t2, _ = dhs.targets(c2, a2, persons2)
    assert np.allclose(t2.reshape(2, 3, 3).sum(axis=1), t1)
    # each tercile's rural target is its share of the district's
    assert np.allclose(t2.reshape(2, 3, 3)[0, :, 0], t1[0, 0] * share[0, 0])


def test_the_buildings_split_follows_the_buildings_and_the_persons_split_the_persons():
    import pytest

    assigned = np.array([[[10.0, 30.0, 60.0], [0.0, 0.0, 0.0]]])  # one district, two classes
    bcount = np.array([[[40.0, 40.0, 20.0], [0.0, 3.0, 1.0]]])
    by_buildings = hd.split_shares(assigned, bcount, "buildings")
    assert np.allclose(by_buildings[0, 0], [0.4, 0.4, 0.2])
    assert np.allclose(by_buildings[0, 1], [0.0, 0.75, 0.25])
    by_persons = hd.split_shares(assigned, bcount, "persons")
    assert np.allclose(by_persons[0, 0], [0.1, 0.3, 0.6])
    assert np.allclose(by_persons[0, 1], [0.0, 0.75, 0.25])  # no persons: by buildings
    with pytest.raises(ValueError, match="split is one of"):
        hd.split_shares(assigned, bcount, "area")
