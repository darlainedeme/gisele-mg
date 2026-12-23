import numpy as np
import pytest

from gisele.core.pv_layout.hydrology import derive_drainage


def test_d8_accumulation_conserves_area_and_hand_follows_downstream_channel():
    rr, cc = np.indices((21, 21))
    z = (20 - rr) * 0.2 + abs(cc - 10)
    d = derive_drainage(z, 10, 10, 800)
    downstream = d["downstream_index"].ravel()
    assert d["accumulation_m2"].ravel()[downstream == -1].sum() == pytest.approx(z.size * 100)
    assert np.all(d["hand_m"][d["drainage_mask"]] == 0)
    assert d["hand_m"][10, 17] > 2
    for start in np.flatnonzero(d["reference_index"].ravel() >= 0):
        index, visited = int(start), set()
        reference = d["reference_index"].ravel()[start]
        while index != reference:
            assert index >= 0 and index not in visited
            visited.add(index)
            index = downstream[index]
        assert d["drainage_mask"].ravel()[reference]
        assert d["hand_m"].ravel()[start] == pytest.approx(
            max(0, z.ravel()[start] - z.ravel()[reference])
        )


def test_no_channel_is_unknown_and_nodata_is_not_zero():
    z = np.arange(49, dtype=float).reshape(7, 7)
    z[2, 2] = np.nan
    d = derive_drainage(z, 30, 30, 1e9)
    assert not d["drainage_mask"].any()
    assert np.isnan(d["hand_m"]).all()
    assert not d["valid_mask"][2, 2]


def test_priority_flood_fills_a_pit_and_routes_flats_without_cycles():
    z = np.ones((7, 7)) * 10
    z[2:5, 2:5] = 1
    d = derive_drainage(z, 10, 10, 300)
    assert d["depression_fill_max_m"] == 9
    assert np.all(d["filled_elevation_m"] == 10)
    assert np.nanmin(d["hand_m"]) >= 0
    for index in range(z.size):
        visited = set()
        while index >= 0:
            assert index not in visited
            visited.add(index)
            index = d["downstream_index"].ravel()[index]
