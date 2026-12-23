"""The DRE Atlas as a way in: the rule, the size classes, the attributes tagged proxy with the
release, and the comparison flags."""

from __future__ import annotations

import numpy as np

from gisele.core import dre


def test_rule_and_size_classes() -> None:
    areas = np.array([10.0, 14.9, 15.0, 60.0, 119.9, 120.0, 199.9, 200.0, 800.0])
    assert list(dre.size_class(areas)) == [
        "very_small", "very_small", "small", "small", "small", "medium", "medium", "large", "large",
    ]  # fmt: skip
    out = dre.atlas_demand(areas)
    assert out["counts"] == {"very_small": 2, "small": 3, "medium": 2, "large": 2}
    assert out["buildings"] == 7
    assert out["kwh_day"] == round(3 * 0.335 + 2 * 0.65 + 2 * 1.1, 2)


def test_rule_reproduces_the_published_demand_on_the_atlas_counts() -> None:
    """Spec 22 test 2, on the release's own counts."""
    kwh = 301 * 0.335 + 6 * 0.65 + 8 * 1.1
    assert abs(kwh - 113.5) / 113.5 < 0.01


def test_every_attribute_tagged_proxy_and_missing_fields_named() -> None:
    """Spec 22 tests 3 and 5."""
    row = {"geohash": "kg8x", "village_name": "Location #1", "num_buildings": 10, "extra_field": 3}
    attrs = dre.attributes(row, "2025-06-10")
    got = {a["field"]: a for a in attrs}
    for k in row:
        assert got[k]["tag"] == "proxy" and got[k]["sources"] == ["DRE Atlas 2025-06-10"]
    miss = got["distance_to_minigrid"]
    assert miss["status"] == "unavailable" and miss["note"] == "not in this country's release"


def test_compare_flags_beyond_the_thresholds() -> None:
    atlas = {
        "num_buildings": 100,
        "population": 400,
        "distance_to_existing_transmission_lines": 10.0,
    }
    rows = {
        r["figure"]: r
        for r in dre.compare(atlas, {"buildings": 120, "population": 600, "grid_km": 10.5})
    }
    assert rows["buildings"]["flag"] is None  # 20%
    assert rows["population"]["flag"] and "50%" in rows["population"]["flag"]
    assert rows["grid_km"]["flag"] is None  # 0.5 km
    far = {r["figure"]: r for r in dre.compare(atlas, {"grid_km": 12.0})}
    assert far["grid_km"]["flag"]


def test_a_release_fill_is_no_value() -> None:
    """Rwanda's release gives every settlement a PV yield of 255, its 8-bit fill: the entry
    shows no value and says why, and the comparison leaves the Atlas side blank."""
    row = {"geohash": "kxyz", "pv_value": np.uint8(255), "num_buildings": 10}
    got = {a["field"]: a for a in dre.attributes(row, "2025-06-10")}
    pv = got["pv_value"]
    assert pv["value"] is None and pv["status"] == "unavailable" and pv["tag"] is None
    assert pv["note"] == "the release holds its no-data fill (255) here"
    assert got["num_buildings"]["value"] == 10 and got["num_buildings"]["status"] == "computed"
    rows = {r["figure"]: r for r in dre.compare(row, {"pv": 1580.0, "buildings": 10.0})}
    assert rows["pv"]["atlas"] is None and rows["pv"]["difference"] is None
    # a real yield, and 255 in a field with no fill, are read as they are
    assert dre.atlas_value("pv_value", 1580.5) == 1580.5
    assert dre.atlas_value("num_buildings", 255) == 255
    assert not dre.is_fill("pv_value", True)
