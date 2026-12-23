"""Block 0: entry modes, formats, area rules, hashing, border crossing."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import shapefile
import shapely
from pyproj import CRS

from gisele.core.block0 import parsers
from gisele.core.block0.site import (
    EntryMode,
    SiteContext,
    SiteInput,
    cluster_polygon,
    define_site,
    point_radius,
)
from gisele.core.geometry import geodesic_area_km2

LON, LAT = 34.7283, -23.0633
SQUARE = shapely.box(LON - 0.01, LAT - 0.01, LON + 0.01, LAT + 0.01)  # about 4.5 km2


def _geojson(geom: shapely.Geometry) -> bytes:
    return json.dumps(
        {"type": "Feature", "geometry": shapely.geometry.mapping(geom), "properties": {}}
    ).encode()


def _kml(geom: shapely.Polygon) -> bytes:
    coords = " ".join(f"{x},{y},0" for x, y in geom.exterior.coords)
    holes = "".join(
        f"<innerBoundaryIs><LinearRing><coordinates>{' '.join(f'{x},{y}' for x, y in r.coords)}"
        "</coordinates></LinearRing></innerBoundaryIs>"
        for r in geom.interiors
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2">'
        "<Document><Placemark><Polygon><outerBoundaryIs><LinearRing><coordinates>"
        f"{coords}</coordinates></LinearRing></outerBoundaryIs>{holes}</Polygon></Placemark>"
        "</Document></kml>"
    ).encode()


def _shapefile_zip(geom: shapely.Polygon, prj: bool = True) -> bytes:
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON)
    w.field("name", "C")
    w.poly([list(geom.exterior.coords)[::-1]])  # shapefile outer rings run clockwise
    w.record("site")
    w.close()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("site.shp", shp.getvalue())
        z.writestr("site.shx", shx.getvalue())
        z.writestr("site.dbf", dbf.getvalue())
        if prj:
            z.writestr("site.prj", CRS("EPSG:4326").to_wkt("WKT1_ESRI"))
    return out.getvalue()


def _site(geom: shapely.Geometry, **kw: object) -> object:
    return define_site(geom, SiteInput(mode=EntryMode.DRAW), SiteContext(iso3="MOZ", **kw))  # type: ignore[arg-type]


def test_same_polygon_same_hash_across_draw_geojson_kml_and_shapefile() -> None:
    drawn = _site(SQUARE)
    from_geojson = _site(parsers.parse_upload("a.geojson", _geojson(SQUARE)))
    from_kml = _site(parsers.parse_upload("a.kml", _kml(SQUARE)))
    from_shp = _site(parsers.parse_upload("a.zip", _shapefile_zip(SQUARE)))
    hashes = {r.aoi.hash for r in (drawn, from_geojson, from_kml, from_shp)}  # type: ignore[attr-defined]
    assert len(hashes) == 1


def test_start_vertex_and_orientation_do_not_change_the_hash() -> None:
    coords = list(SQUARE.exterior.coords)[:-1]
    rotated = shapely.Polygon(coords[2:] + coords[:2])
    reversed_ = shapely.Polygon(coords[::-1])
    hashes = {_site(g).aoi.hash for g in (SQUARE, rotated, reversed_)}  # type: ignore[attr-defined]
    assert len(hashes) == 1


def test_area_rules() -> None:
    small = _site(SQUARE)
    assert small.ok and not small.warnings  # type: ignore[attr-defined]
    twelve = shapely.box(LON, LAT, LON + 0.034, LAT + 0.034)  # about 12 km2
    assert 11 < geodesic_area_km2(twelve) < 14
    warned = _site(twelve)
    assert warned.ok and any("above 5 km2" in w for w in warned.warnings)  # type: ignore[attr-defined]
    # 80 km2 for every site, so a 5 km circle runs, with the warning
    thirty = shapely.box(LON, LAT, LON + 0.053, LAT + 0.053)
    assert _site(thirty).ok  # type: ignore[attr-defined]
    five_km = point_radius(LON, LAT, 5000.0)
    assert 78 < geodesic_area_km2(five_km) < 79
    wide = _site(five_km)
    assert wide.ok and any("above 5 km2" in w for w in wide.warnings)  # type: ignore[attr-defined]
    ninety = shapely.box(LON, LAT, LON + 0.092, LAT + 0.092)
    assert 85 < geodesic_area_km2(ninety) < 100
    refused = _site(ninety)
    assert not refused.ok and "above the 80 km2 limit" in refused.refused  # type: ignore[attr-defined]


def test_empty_and_degenerate_polygons_are_refused_not_crashing() -> None:
    assert not _site(shapely.Polygon()).ok  # type: ignore[attr-defined]
    line = shapely.LineString([(LON, LAT), (LON + 0.01, LAT)])
    assert not _site(line).ok  # type: ignore[attr-defined]


def test_concave_hole_and_multipolygon_accepted() -> None:
    concave = shapely.Polygon(
        [
            (LON, LAT),
            (LON + 0.02, LAT),
            (LON + 0.02, LAT + 0.005),
            (LON + 0.005, LAT + 0.005),
            (LON + 0.005, LAT + 0.02),
            (LON, LAT + 0.02),
        ]
    )
    holed = shapely.Polygon(
        SQUARE.exterior.coords,
        [shapely.box(LON - 0.002, LAT - 0.002, LON + 0.002, LAT + 0.002).exterior.coords],
    )
    multi = shapely.MultiPolygon(
        [
            shapely.box(LON, LAT, LON + 0.005, LAT + 0.005),
            shapely.box(LON + 0.01, LAT, LON + 0.015, LAT + 0.005),
        ]
    )
    for g in (concave, holed, multi):
        r = _site(g)
        assert r.ok  # type: ignore[attr-defined]
    kml_holed = parsers.parse_upload("h.kml", _kml(holed))
    assert kml_holed.area == pytest.approx(holed.area, rel=1e-6)


def test_self_intersecting_polygon_is_repaired() -> None:
    bowtie = shapely.Polygon(
        [(LON, LAT), (LON + 0.01, LAT + 0.01), (LON + 0.01, LAT), (LON, LAT + 0.01)]
    )
    r = _site(bowtie)
    assert r.ok  # type: ignore[attr-defined]


def test_shapefile_without_prj_asks_for_the_crs() -> None:
    data = _shapefile_zip(SQUARE, prj=False)
    with pytest.raises(parsers.CrsRequired):
        parsers.parse_upload("a.zip", data)
    geom = parsers.parse_upload("a.zip", data, crs="EPSG:4326")
    assert geom.area == pytest.approx(SQUARE.area, rel=1e-9)


def test_csv_and_bad_files() -> None:
    csv_text = "lon,lat\n" + "\n".join(f"{x},{y}" for x, y in list(SQUARE.exterior.coords)[:-1])
    assert parsers.parse_upload("a.csv", csv_text.encode()).area == pytest.approx(SQUARE.area)
    for name, data in (
        ("a.geojson", b"{not json"),
        ("a.kml", b"<kml/>"),
        ("a.zip", b"PK nonsense"),
        ("a.xyz", b""),
    ):
        with pytest.raises(parsers.UploadError):
            parsers.parse_upload(name, data)


def test_border_crossing_warns_and_keeps_the_centroid_country() -> None:
    border = shapely.box(LON - 1, LAT - 1, LON + 0.005, LAT + 1)  # the site pokes out to the east
    r = _site(SQUARE, border=border)
    assert r.ok and r.card.country.value == "MOZ"  # type: ignore[attr-defined]
    assert any("crosses the national border" in w for w in r.warnings)  # type: ignore[attr-defined]


def test_point_radius_area() -> None:
    disk = point_radius(LON, LAT, 500)
    assert geodesic_area_km2(disk) == pytest.approx(np.pi * 0.25, rel=0.01)


def test_cluster_polygon_finds_the_settlement_and_caps_it() -> None:
    rng = np.random.default_rng(1)
    lon = np.r_[LON + rng.normal(0, 0.002, 400), LON + 0.05 + rng.normal(0, 0.002, 100)]
    lat = np.r_[LAT + rng.normal(0, 0.002, 400), LAT + rng.normal(0, 0.002, 100)]
    poly, info = cluster_polygon(LON, LAT, lon, lat)
    assert info["cluster_buildings"] == pytest.approx(400, abs=20)
    assert poly.contains(shapely.Point(LON, LAT))
    small, info2 = cluster_polygon(LON, LAT, lon, lat, cap_km2=0.2)
    assert info2["capped"] and geodesic_area_km2(small) <= 0.2 + 1e-6


def test_the_guard_on_buildings() -> None:
    """Block 0 counts the polygon's buildings before the run, warns above 8,000 that the pages take
    about two minutes and refuses above 15,000, both placeholders; a polygon whose buildings were
    not counted passes without the guard."""
    from gisele.core.block0.site import PARAMS, SiteCard

    assert PARAMS["buildings_warn"].value == 8000
    assert PARAMS["buildings_refuse"].value == 15000
    small = _site(SQUARE, buildings=1928, buildings_sources=("gisele-precompute@v",))
    assert small.ok and not small.warnings  # type: ignore[attr-defined]
    card = small.card  # type: ignore[attr-defined]
    assert card.buildings.value == 1928 and card.buildings.sources == ("gisele-precompute@v",)
    assert _site(SQUARE, buildings=8000).ok and not _site(SQUARE, buildings=8000).warnings  # type: ignore[attr-defined]
    dense = _site(SQUARE, buildings=8566)
    assert dense.ok  # type: ignore[attr-defined]
    assert dense.warnings == [  # type: ignore[attr-defined]
        "the area holds 8,566 buildings, more than 8,000: the pages take about two minutes"
    ]
    assert _site(SQUARE, buildings=15000).ok  # type: ignore[attr-defined]
    over = _site(SQUARE, buildings=15001)
    assert not over.ok  # type: ignore[attr-defined]
    assert over.refused == (  # type: ignore[attr-defined]
        "the area holds 15,001 buildings, more than the 15,000 one run can take. Draw a "
        "smaller area, around one settlement."
    )
    uncounted = _site(SQUARE)
    assert uncounted.ok and uncounted.card.buildings.value is None  # type: ignore[attr-defined]
    # a card saved before the count still reads
    old = card.model_dump(mode="json")
    old.pop("buildings")
    assert SiteCard(**old).buildings.value is None
