"""Distances from a site to the planned grid: to the nearest planned, under-construction and
under-study line, MV and HV apart, from the centroid and from the edge, each with the source and its
date. Computed from the `grid-planned` layer the API hands in; block 1's own sheet and every stored
run are untouched (the layer has its own namespace and these rows are assembled when a page asks,
like the risk register).
"""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core import grid_planned as cg
from gisele.core import planned_headline as ph
from gisele.core.types import AOI, Artefact, FeatureSet, Mode, Provenance, Status, Tag

LON0, LAT0 = 34.73, -23.06
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
COLS = ("id", "feature", "status", "voltage_kv", "voltage_class", "name", "source", "source_date")


def _aoi() -> AOI:
    return AOI(
        geometry=shapely.geometry.mapping(SITE),
        buffer_m=200.0,
        crs="EPSG:32736",
        iso3="MOZ",
        hash="h",
    )


def _layer(rows: list[tuple[shapely.Geometry, dict]]) -> Artefact[FeatureSet]:
    fs = FeatureSet(
        geometry=np.array([g for g, _ in rows], dtype=object),
        columns={c: np.array([p.get(c) for _, p in rows], dtype=object) for c in COLS},
    )
    prov = Provenance(
        dataset_id="grid-planned",
        version="v1-test",
        mode=Mode.MIRROR,
        tag=Tag.PROXY,
        licence="CC-BY-4.0",
        attribution="World Bank",
    )
    return Artefact(payload=fs, provenance=(prov,))


def _row(i: int, status: str, kv: float | None, cls: str, **kw: object) -> dict:
    return {
        "id": f"t:{i}",
        "feature": "line",
        "status": status,
        "voltage_kv": kv,
        "voltage_class": cls,
        "name": kw.get("name"),
        "source": "worldbank-africa-grid-20170906",
        "source_date": "2017-09-06",
    }


EAST_HV = shapely.LineString([(LON0 + 0.2, LAT0 - 0.3), (LON0 + 0.2, LAT0 + 0.3)])
NORTH_MV = shapely.LineString([(LON0 - 0.3, LAT0 + 0.08), (LON0 + 0.3, LAT0 + 0.08)])
WEST_UNKNOWN = shapely.LineString([(LON0 - 0.5, LAT0 - 0.2), (LON0 - 0.5, LAT0 + 0.2)])
NEAR_SUB = shapely.Point(LON0 + 0.03, LAT0)


@pytest.fixture
def layer() -> Artefact[FeatureSet]:
    return _layer(
        [
            (EAST_HV, _row(1, "planned", 400.0, "HV", name="Backbone")),
            (NORTH_MV, _row(2, "under_construction", 33.0, "MV")),
            (WEST_UNKNOWN, _row(3, "planned", None, "unknown")),
            (NEAR_SUB, {**_row(4, "under_construction", 220.0, "HV"), "feature": "substation"}),
        ]
    )


def _by(rows: list) -> dict:
    return {r.key: r for r in rows}


def test_the_keys_cover_every_status_and_class_from_both_ends(layer: Artefact[FeatureSet]) -> None:
    rows = cg.distances(_aoi(), layer)
    want = {
        f"grid.{s}.{c}.{end}"
        for s in ("planned", "under_construction", "under_study")
        for c in ("mv", "hv", "unknown")
        for end in ("centroid_km", "edge_km")
    }
    assert set(_by(rows)) == want
    assert all(r.section == "3.1 Grid and plan" for r in rows)
    assert all(r.label.startswith("Distance to the nearest ") for r in rows)


def test_the_distances_to_lines(layer: Artefact[FeatureSet]) -> None:
    by = _by(cg.distances(_aoi(), layer))
    hv = by["grid.planned.hv.edge_km"].value
    assert hv.status == Status.COMPUTED and hv.unit == "km" and hv.tag == Tag.PROXY
    # the planned 400 kV line, 0.19 deg of longitude east of the site's edge
    assert hv.value == pytest.approx(0.19 * 111.32 * np.cos(np.radians(LAT0)), rel=0.01)
    assert by["grid.planned.hv.centroid_km"].value.value == pytest.approx(
        0.2 * 111.32 * np.cos(np.radians(LAT0)), rel=0.01
    )
    mv = by["grid.under_construction.mv.edge_km"].value
    assert mv.value == pytest.approx(0.07 * 110.57, rel=0.01)  # 0.07 deg of latitude north
    assert by["grid.planned.unknown.edge_km"].value.status == Status.COMPUTED
    # the substation is a point on the map, not a line: no line distance comes from it
    assert by["grid.under_construction.hv.edge_km"].value.status == Status.UNAVAILABLE


def test_each_distance_names_its_line_its_source_and_its_date(layer: Artefact[FeatureSet]) -> None:
    by = _by(cg.distances(_aoi(), layer))
    hv = by["grid.planned.hv.edge_km"].value
    assert hv.sources == ("grid-planned@v1-test",)
    assert "worldbank-africa-grid-20170906" in hv.note and "2017-09-06" in hv.note
    assert "400 kV" in hv.note and "Backbone" in hv.note
    assert "33 kV" in by["grid.under_construction.mv.edge_km"].value.note


def test_a_kind_the_layer_lacks_says_so(layer: Artefact[FeatureSet]) -> None:
    by = _by(cg.distances(_aoi(), layer))
    for key in (
        "grid.planned.mv.edge_km",
        "grid.under_study.mv.edge_km",
        "grid.under_study.hv.centroid_km",
    ):
        v = by[key].value
        assert v.status == Status.UNAVAILABLE and v.value is None
        assert v.note and "grid-planned" in v.note


def test_a_country_with_no_layer_says_so_on_every_row() -> None:
    none = Artefact(
        payload=FeatureSet(geometry=np.array([], dtype=object)),
        provenance=(),
        status=Status.UNAVAILABLE,
        note="no grid-planned layer for KEN",
    )
    rows = cg.distances(_aoi(), none)
    assert rows and all(r.value.status == Status.UNAVAILABLE for r in rows)
    assert {r.value.note for r in rows} == {"no grid-planned layer for KEN"}


def test_the_map_layer_is_what_lies_within_its_radius(layer: Artefact[FeatureSet]) -> None:
    fc = cg.layer_geojson(_aoi(), layer, radius_m=50_000)
    assert fc["type"] == "FeatureCollection"
    ids = {f["properties"]["id"] for f in fc["features"]}
    # the line 0.5 deg west (about 51 km) is outside 50 km; the rest are in
    assert ids == {"t:1", "t:2", "t:4"}
    props = fc["features"][0]["properties"]
    assert set(props) >= {
        "id",
        "feature",
        "status",
        "voltage_kv",
        "voltage_class",
        "source",
        "source_date",
    }
    assert len(cg.layer_geojson(_aoi(), layer, radius_m=60_000)["features"]) == 4


def test_distances_do_not_depend_on_row_order(layer: Artefact[FeatureSet]) -> None:
    flipped = Artefact(
        payload=layer.payload.take(np.arange(len(layer.payload))[::-1]), provenance=layer.provenance
    )
    a = {r.key: r.value for r in cg.distances(_aoi(), layer)}
    b = {r.key: r.value for r in cg.distances(_aoi(), flipped)}
    assert a == b


# ------------------------------------------------- the batch table's column


def test_the_nearest_dated_line_of_any_kind_from_the_edge(layer: Artefact[FeatureSet]) -> None:
    rows = cg.distances(_aoi(), layer)
    km, line = cg.nearest(rows)
    edges = {r.key: r.value.value for r in rows if r.key.endswith(".edge_km") and r.value.value}
    assert km == min(edges.values()) == edges["grid.under_construction.mv.edge_km"]
    assert line.startswith("under construction, 33 kV") and "2017-09-06" in line


def test_no_line_and_no_layer_each_say_why() -> None:
    substation_only = _layer(
        [(NEAR_SUB, {**_row(4, "planned", 220.0, "HV"), "feature": "substation"})]
    )
    assert cg.nearest(cg.distances(_aoi(), substation_only)) == (
        None,
        "no dated plan line in the grid-planned layer",
    )
    none = Artefact(
        payload=FeatureSet(geometry=np.array([], dtype=object)),
        provenance=(),
        status=Status.UNAVAILABLE,
        note="no grid-planned layer for KEN",
    )
    assert cg.nearest(cg.distances(_aoi(), none)) == (None, "no grid-planned layer for KEN")


# ------------------------------------------- the headline planned distance


def test_the_headline_reads_planned_and_under_construction_lines_from_the_edge(
    layer: Artefact[FeatureSet],
) -> None:
    rows = {r.key: r.value.value for r in cg.distances(_aoi(), layer)}
    line = ph.nearest_line(_aoi(), layer, ph.HEADLINE_STATUSES)
    assert line is not None
    assert line["km"] == rows["grid.under_construction.mv.edge_km"]
    assert line["from"] == "edge"
    assert (line["id"], line["status"], line["voltage_kv"], line["voltage_class"]) == (
        "t:2",
        "under_construction",
        33.0,
        "MV",
    )
    assert (line["source"], line["source_date"], line["year_end"]) == (
        "worldbank-africa-grid-20170906",
        "2017-09-06",
        None,
    )
    planned_only = ph.nearest_line(_aoi(), layer, ("planned",))
    assert planned_only is not None and planned_only["name"] == "Backbone"
    assert planned_only["km"] == rows["grid.planned.hv.edge_km"]


def test_a_least_cost_candidate_is_not_the_planned_headline() -> None:
    """Kenya's NRECA lines are candidates a least-cost study found (under study): the
    headline ignores them and they are reported apart."""
    study = _layer([(NORTH_MV, {**_row(5, "under_study", 33.0, "MV"), "name": "KOSAP 12"})])
    assert ph.nearest_line(_aoi(), study, ph.HEADLINE_STATUSES) is None
    apart = ph.nearest_line(_aoi(), study, ("under_study",))
    assert apart is not None and apart["status"] == "under_study" and apart["name"] == "KOSAP 12"


def test_no_layer_and_no_line_give_no_headline() -> None:
    none = Artefact(
        payload=FeatureSet(geometry=np.array([], dtype=object)),
        provenance=(),
        status=Status.UNAVAILABLE,
        note="no grid-planned layer for KEN",
    )
    assert ph.nearest_line(_aoi(), none, ph.HEADLINE_STATUSES) is None
    substation_only = _layer(
        [(NEAR_SUB, {**_row(4, "planned", 220.0, "HV"), "feature": "substation"})]
    )
    assert ph.nearest_line(_aoi(), substation_only, ph.HEADLINE_STATUSES) is None
