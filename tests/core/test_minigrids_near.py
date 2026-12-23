"""A site and the mini-grids near it: the distance to the nearest existing one and to the nearest
under development or planned, how many lie within X km of the site's edge (10 km, a placeholder
screening distance, block 10's `minigrid_near_km`), whether a service area overlaps the site, and
the one sentence the verdict carries. No number of the run moves.
"""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core import minigrids as cm
from gisele.core.types import AOI, Artefact, FeatureSet, Mode, Provenance, Status, Tag

LON0, LAT0 = 34.73, -23.06
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
COLS = (
    "id",
    "name",
    "operator",
    "status",
    "service_area",
    "capacity_kw",
    "connections",
    "potential_customers",
    "year",
    "source",
    "source_date",
    "tag",
)
KM_LON = 111.32 * np.cos(np.radians(LAT0))


def _aoi() -> AOI:
    return AOI(
        geometry=shapely.geometry.mapping(SITE),
        buffer_m=200.0,
        crs="EPSG:32736",
        iso3="MOZ",
        hash="h",
    )


def _pt(i: int, lon: float, lat: float, status: str, name: str, **kw: object) -> tuple:
    props = {
        "id": f"t:{i}",
        "name": name,
        "operator": kw.get("operator"),
        "status": status,
        "service_area": kw.get("service_area"),
        "capacity_kw": None,
        "connections": None,
        "potential_customers": None,
        "year": None,
        "source": kw.get("source", "test-list"),
        "source_date": "2026-10-20",
        "tag": kw.get("tag", "measured"),
    }
    return shapely.Point(lon, lat), props


def _layer(pts: list[tuple]) -> Artefact[FeatureSet]:
    fs = FeatureSet(
        geometry=np.array([g for g, _ in pts], dtype=object),
        columns={c: np.array([p[c] for _, p in pts], dtype=object) for c in COLS},
    )
    prov = Provenance(
        dataset_id="minigrids",
        version="v1-test",
        mode=Mode.MIRROR,
        tag=Tag.MEASURED,
        licence="CC0-1.0",
        attribution="test",
    )
    return Artefact(payload=fs, provenance=(prov,))


VILA = _pt(1, LON0 + 0.045, LAT0, "existing", "Vila Nova", operator="FUNAE")  # 3.6 km off the edge
MAVUME = _pt(2, LON0, LAT0 - 0.3, "planned", "Mavume", tag="proxy")  # 32 km
FAR = _pt(3, LON0 + 0.5, LAT0, "existing", "Chicumbane")  # 50 km
POT = _pt(4, LON0 - 0.03, LAT0, "potential", "Somewhere")  # 2 km, potential only


@pytest.fixture
def layer() -> Artefact[FeatureSet]:
    return _layer([VILA, MAVUME, FAR, POT])


def test_the_nearest_existing_and_planned(layer: Artefact[FeatureSet]) -> None:
    near = cm.near(_aoi(), layer, near_km=10.0)
    assert near.available and near.near_km == 10.0
    e = near.nearest_existing
    assert e is not None and e.name == "Vila Nova" and e.operator == "FUNAE"
    assert e.edge_km == pytest.approx(0.035 * KM_LON, rel=0.01)
    assert e.centroid_km == pytest.approx(0.045 * KM_LON, rel=0.01)
    assert (e.source, e.source_date, e.tag) == ("test-list", "2026-10-20", "measured")
    p = near.nearest_planned
    assert p is not None and p.name == "Mavume" and p.status == "planned"
    assert p.edge_km == pytest.approx(0.29 * 110.57, rel=0.01)


def test_the_count_within_and_the_overlap(layer: Artefact[FeatureSet]) -> None:
    near = cm.near(_aoi(), layer, near_km=10.0)
    assert near.count_within == 1  # Vila Nova; a potential site is not counted
    assert near.overlap is None  # no point in the layer carries a service area
    assert cm.near(_aoi(), layer, near_km=40.0).count_within == 2
    assert cm.near(_aoi(), layer, near_km=2.0).count_within == 0


def test_a_service_area_over_the_site_is_an_overlap() -> None:
    area = shapely.box(LON0 + 0.005, LAT0 - 0.02, LON0 + 0.05, LAT0 + 0.02)
    inside = _pt(
        5, LON0 + 0.03, LAT0, "existing", "Overlap Grid", service_area=shapely.to_wkb(area)
    )
    near = cm.near(_aoi(), _layer([inside, MAVUME]), near_km=10.0)
    assert near.overlap is True
    s = cm.sentence(near)
    assert s is not None and s.startswith(
        "This site lies inside the service area of an existing mini-grid"
    )
    assert "Overlap Grid" in s and "test-list" in s and "2026-10-20" in s
    away = _pt(
        6,
        LON0 + 0.3,
        LAT0,
        "existing",
        "Away",
        service_area=shapely.to_wkb(
            shapely.box(LON0 + 0.29, LAT0 - 0.01, LON0 + 0.31, LAT0 + 0.01)
        ),
    )
    assert cm.near(_aoi(), _layer([away]), near_km=10.0).overlap is False


NEAREST = (
    "The nearest listed mini-grid, Vila Nova, existing (test-list, 2026-10-20), is 3.6 km from "
    "this site, a distance given as context only: ask locally whether any mini-grid serves or "
    "plans to serve these households."
)


def test_the_verdict_sentence_names_the_nearest_listed_system(
    layer: Artefact[FeatureSet],
) -> None:
    """The follow-up: with no overlap, the sentence gives the nearest listed system's distance as
    context, with its source and date, and no distance threshold decides whether it shows."""
    assert cm.sentence(cm.near(_aoi(), layer, near_km=10.0)) == NEAREST
    # the screening distance no longer gates the sentence
    assert cm.sentence(cm.near(_aoi(), layer, near_km=2.0)) == NEAREST
    # the nearest is planned, 32 km off: named with its status
    s = cm.sentence(cm.near(_aoi(), _layer([MAVUME, FAR]), near_km=10.0))
    assert s is not None
    assert s.startswith("The nearest listed mini-grid, Mavume, planned (test-list")
    assert "is 32." in s and "context only" in s
    udev = _pt(7, LON0 + 0.03, LAT0, "under_development", "Kerio")
    s = cm.sentence(cm.near(_aoi(), _layer([udev]), near_km=10.0))
    assert s is not None and s.startswith("The nearest listed mini-grid, Kerio, under development")
    # a potential site alone is no listed system
    assert cm.sentence(cm.near(_aoi(), _layer([POT]), near_km=10.0)) is None


def test_a_mapped_point_inside_the_site_where_the_list_draws_no_area() -> None:
    inside = _pt(8, LON0, LAT0, "existing", "Inside Grid")
    s = cm.sentence(cm.near(_aoi(), _layer([inside, VILA]), near_km=10.0))
    assert s == (
        "A listed existing mini-grid, Inside Grid (test-list, 2026-10-20), is mapped inside this "
        "site, and this listing draws no service area: check whether it serves or plans to serve "
        "these households before going further."
    )
    kiwa = _pt(7, LON0, LAT0, "under_development", "Kiwa")
    s = cm.sentence(cm.near(_aoi(), _layer([kiwa, VILA]), near_km=10.0))
    assert s is not None and s.startswith("A listed mini-grid under development, Kiwa (test-list")


def test_the_rows_beside_block_1s(layer: Artefact[FeatureSet]) -> None:
    rows = {r.key: r for r in cm.near(_aoi(), layer, near_km=10.0).rows}
    assert set(rows) == {
        "grid.minigrid.existing.edge_km",
        "grid.minigrid.existing.centroid_km",
        "grid.minigrid.planned.edge_km",
        "grid.minigrid.planned.centroid_km",
        "grid.minigrid.count_within",
        "grid.minigrid.overlap",
    }
    assert all(r.section == "3.1 Grid and plan" for r in rows.values())
    ex = rows["grid.minigrid.existing.edge_km"].value
    assert ex.status == Status.COMPUTED and ex.unit == "km" and ex.tag == Tag.MEASURED
    assert ex.sources == ("minigrids@v1-test",) and "Vila Nova" in ex.note
    assert rows["grid.minigrid.planned.edge_km"].value.tag == Tag.PROXY  # Mavume's own tag
    count = rows["grid.minigrid.count_within"]
    assert count.value.value == 1 and "10 km" in count.value.note
    # the count stays, labelled what it is: the 10 km decides nothing
    assert count.label == "Mini-grids within 10 km (a placeholder, context only)"
    assert "decides nothing" in str(count.value.note)
    assert rows["grid.minigrid.overlap"].value.status == Status.UNAVAILABLE  # no service areas


def test_a_country_without_a_list_says_so() -> None:
    none = Artefact(
        payload=FeatureSet(geometry=np.array([], dtype=object)),
        provenance=(),
        status=Status.UNAVAILABLE,
        note="no mini-grid list for MOZ",
    )
    near = cm.near(_aoi(), none, near_km=10.0)
    assert not near.available and near.note == "no mini-grid list for MOZ"
    assert near.count_within is None and near.overlap is None
    assert near.nearest_existing is None and near.nearest_planned is None
    assert cm.sentence(near) is None
    assert {r.value.note for r in near.rows} == {"no mini-grid list for MOZ"}
    assert all(r.value.status == Status.UNAVAILABLE for r in near.rows)


def test_the_map_layer_within_its_radius(layer: Artefact[FeatureSet]) -> None:
    fc = cm.layer_geojson(_aoi(), layer, radius_m=50_000)
    names = {f["properties"]["name"] for f in fc["features"]}
    assert names == {"Vila Nova", "Mavume", "Somewhere"}  # Chicumbane lies 51 km off
    props = fc["features"][0]["properties"]
    assert set(props) >= {"id", "name", "status", "operator", "source", "source_date", "tag"}


def test_the_answer_does_not_depend_on_row_order(layer: Artefact[FeatureSet]) -> None:
    flipped = Artefact(
        payload=layer.payload.take(np.arange(len(layer.payload))[::-1]), provenance=layer.provenance
    )
    a, b = cm.near(_aoi(), layer, 10.0), cm.near(_aoi(), flipped, 10.0)
    assert a.model_dump() == b.model_dump()


def test_a_listed_point_inside_the_site_is_kept_for_the_review(
    layer: Artefact[FeatureSet],
) -> None:
    """Where a list draws no service area, a listed system's mapped point inside the site's customer
    area is the overlap the risk row reviews. A potential site is never one; the Context page's
    overlap row still reads the service areas only."""
    near = cm.near(_aoi(), layer, near_km=10.0)
    assert near._inside is None and near._has_areas is False
    mid = _pt(7, LON0 + 0.002, LAT0 - 0.002, "under_development", "Kiwa")
    pot = _pt(8, LON0 - 0.002, LAT0, "potential", "Candidate")
    near = cm.near(_aoi(), _layer([mid, pot, VILA]), near_km=10.0)
    assert near._inside is not None and near._inside.name == "Kiwa"
    assert near._inside.edge_km == 0.0 and near.overlap is None
    area = shapely.box(LON0 + 0.29, LAT0 - 0.01, LON0 + 0.31, LAT0 + 0.01)
    away = _pt(9, LON0 + 0.3, LAT0, "existing", "Away", service_area=shapely.to_wkb(area))
    assert cm.near(_aoi(), _layer([away, VILA]), near_km=10.0)._has_areas is True


# A listing's polygon service area takes precedence; its mapped point refers only where the listing
# has no polygon, whatever the country's other listings draw.
INSIDE_NO_AREA = (
    "A listed existing mini-grid, Inside Grid (test-list, 2026-10-20), is mapped inside this "
    "site, and this listing draws no service area: check whether it serves or plans to serve these "
    "households before going further."
)
OFF_SITE = shapely.box(LON0 + 0.29, LAT0 - 0.01, LON0 + 0.31, LAT0 + 0.01)


def test_a_listing_with_a_service_area_refers_by_its_area_not_its_point() -> None:
    """Its point inside the site and its polygon off it: no referral. An earlier version counted the
    point first, so the register rated the row "review", saying the list draws no service area for
    it, which it does."""
    from tests.core.test_block10_minigrid import NEAR, row

    listed = _pt(10, LON0, LAT0, "existing", "Polygon Grid", service_area=shapely.to_wkb(OFF_SITE))
    near = cm.near(_aoi(), _layer([listed, VILA]), near_km=10.0)
    assert near._inside is None and near.overlap is False and near._has_areas is True
    s = cm.sentence(near)
    assert s is not None and s.startswith("The nearest listed mini-grid, Polygon Grid")
    assert "mapped inside this site" not in s
    r = row(
        **{
            **NEAR,
            "minigrid_km": 0.0,
            "minigrid_name": "Polygon Grid",
            "minigrid_overlap": near.overlap,
            "minigrid_inside": near._inside is not None,
            "minigrid_coverage": "areas",
        }
    )
    assert r.level == "not_assessed" and "draws no service area" not in r.evidence


def test_a_point_only_listing_refers_whatever_the_other_listings_draw() -> None:
    """A listing with no polygon, its point inside the site, refers even where another
    listing of the country draws a service area. An earlier sentence hid it whenever any listing
    had a polygon (`_has_areas`)."""
    inside = _pt(8, LON0, LAT0, "existing", "Inside Grid")
    away = _pt(9, LON0 + 0.3, LAT0, "existing", "Away", service_area=shapely.to_wkb(OFF_SITE))
    near = cm.near(_aoi(), _layer([inside, away, VILA]), near_km=10.0)
    assert near._has_areas is True and near.overlap is False
    assert near._inside is not None and near._inside.name == "Inside Grid"
    assert cm.sentence(near) == INSIDE_NO_AREA
