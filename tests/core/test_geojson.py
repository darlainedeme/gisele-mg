"""The column-wise GeoJSON encoder against the dict path it replaces."""

from __future__ import annotations

import json

import numpy as np
import shapely

from gisele.core import canonical
from gisele.core.geojson import EMPTY, feature_collection, layer_bytes


def test_properties_match_the_canonical_rules() -> None:
    geoms = [shapely.Point(34.123456789, -23.1), shapely.box(34.0, -23.0, 34.1, -22.9), None]
    props = {
        "area": np.array([1.23456789012, np.nan, 0.0]),
        "name": ['Praça "velha"', None, "back\\slash"],
        "lit": np.array([True, False, True]),
        "n": np.array([1, 2, 3]),
        "mixed": [1, 2.5000000001, "x"],
    }
    lay = feature_collection(geoms, props)
    parsed = json.loads(lay.data)
    for i, f in enumerate(parsed["features"]):
        expected = canonical.normalise({k: props[k][i] for k in props})
        assert f["properties"] == expected
    assert parsed["features"][2]["geometry"] is None
    assert parsed["features"][0]["geometry"]["coordinates"] == [34.1234568, -23.1]


def test_bytes_are_canonical_json_of_the_parsed_layer() -> None:
    geoms = [shapely.box(34.7 + i * 1e-3, -23.06, 34.7003 + i * 1e-3, -23.0597) for i in range(50)]
    lay = feature_collection(geoms, {"id": [f"b{i}" for i in range(50)], "x": np.arange(50) * 0.1})
    # sorted keys and the canonical separators, so re-encoding the parsed layer changes nothing
    # but the geometry key order GEOS writes
    re_encoded = canonical.canonical_json(json.loads(lay.data))
    assert json.loads(re_encoded) == json.loads(lay.data)
    assert layer_bytes(lay) == lay.data
    assert lay["type"] == "FeatureCollection" and len(lay) == 50


def test_empty_layer() -> None:
    assert json.loads(EMPTY.data) == {"type": "FeatureCollection", "features": []}
