"""Only explicitly supplied, checksum-verified raster snapshots are admitted."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from gisele.core.pv_siting import Source
from gisele.core.types import RasterWindow
from gisele.data.pv_siting import (
    RasterAsset,
    SentinelScene,
    dem_screens,
    load_rasters,
    seasonal_composite,
)
from gisele.data.storage import LocalStore


def test_raster_manifest_verifies_bytes_and_preserves_native_grid(tmp_path) -> None:
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            width=3,
            height=3,
            count=1,
            dtype="float32",
            crs="EPSG:32736",
            transform=from_origin(500000, 7000000, 20, 20),
            nodata=-99,
        ) as out:
            out.write(np.ones((3, 3), dtype="float32"), 1)
        data = memory.read()
    store = LocalStore(tmp_path)
    store.put_bytes("inputs/canopy.tif", data)
    source = Source(
        dataset="canopy",
        version="test",
        checksum=hashlib.sha256(data).hexdigest(),
        licence="CC BY 4.0",
        attribution="Synthetic",
    )
    asset = RasterAsset(key="inputs/canopy.tif", source=source)
    win = load_rasters(store, {"canopy": asset})["canopy"]
    assert win.data.shape == (3, 3) and win.transform[0] == 20 and np.isnan(win.nodata)
    changed = asset.model_copy(update={"source": source.model_copy(update={"checksum": "wrong"})})
    with pytest.raises(ValueError, match="checksum"):
        load_rasters(store, {"canopy": changed})
    with pytest.raises(ValueError, match="together"):
        load_rasters(store, {"wet_clear": asset})
    with pytest.raises(ValueError, match="relative object-store keys"):
        load_rasters(store, {"canopy": asset.model_copy(update={"key": "../canopy.tif"})})


def test_seasonal_counts_distinct_dates_clouds_and_ndvi() -> None:
    def window(value: float) -> RasterWindow:
        return RasterWindow(np.full((3, 3), value), (10, 0, 500000, 0, -10, 7000000), "EPSG:32736")

    reference = window(0)
    bands = {"green": window(2), "swir": window(1), "scl": window(4)}
    scenes = [
        SentinelScene("a", "2025-01-01", bands),
        SentinelScene("duplicate", "2025-01-01", bands),
        SentinelScene("cloud", "2025-01-02", {**bands, "scl": window(9)}),
        SentinelScene("b", "2025-02-01", bands),
        SentinelScene("c", "2025-03-01", bands),
    ]
    result, identifiers = seasonal_composite(scenes, reference, wet=True, year=2025)
    assert identifiers == ("a", "b", "c")
    assert (result["wet_clear"].data == 3).all()
    assert (result["wet_count"].data == 3).all()
    with pytest.raises(ValueError, match="outside the declared"):
        seasonal_composite(scenes, reference, wet=False, year=2025)
    dry = [
        SentinelScene("dry", "2025-07-01", {"red": window(1), "nir": window(3), "scl": window(4)})
    ]
    result, _ = seasonal_composite(dry, reference, wet=False, year=2025)
    assert (result["dry_ndvi"].data == 0.5).all()
    empty, _ = seasonal_composite([], reference, wet=False, year=2025)
    assert np.isnan(empty["dry_ndvi"].data).all()


def test_dem_derivation_keeps_native_resolution_and_rejects_degree_slopes() -> None:
    elevation = np.tile(np.arange(20, dtype=float), (20, 1))
    dem = RasterWindow(elevation, (30, 0, 500000, 0, -30, 7000000), "EPSG:32736")
    layers = dem_screens(dem)
    assert layers["hand"].transform == dem.transform
    assert np.allclose(layers["slope"].data, np.degrees(np.arctan(1 / 30)))
    assert np.allclose(layers["gradient_east"].data, 1 / 30)
    assert np.allclose(layers["gradient_north"].data, 0)
    dem.crs = "EPSG:4326"
    with pytest.raises(ValueError, match="projected metres"):
        dem_screens(dem)


def test_compute_fits_a_complete_separated_triple_and_reports_run_basis() -> None:
    from shapely.geometry import shape

    from gisele.data.pv_siting import catalogue_rows, compute
    from tests.fixtures.pv_siting import three_plots

    request, terrain = three_plots()
    request = request.model_copy(update={"capacity_basis": {"planner": "synthetic stored supply"}})
    result = compute(request, terrain, catalogue_rows())
    assert result["status"] == "complete"
    assert len(result["candidates"]) == 3
    assert result["chosen"] == result["candidates"][0]["candidate_id"]
    assert result["metric_crs"] == request.metric_crs
    costs = [c["cost"]["total_usd"] for c in result["candidates"]]
    assert costs == sorted(costs)
    assert result["rule_provenance"]["search_buffer_m"]["tag"] == "D"
    for candidate in result["candidates"]:
        assert candidate["fitted_kwp"] >= 22
        assert candidate["cost"]["fenced_area_m2"] == candidate["fence_area_m2"]
        assert candidate["cost"]["fence_length_m"] == candidate["fence_length_m"]
        assert candidate["clearing_inside_fence"]["trees_over_3m_estimate"] == 0
        assert candidate["clearing_inside_fence"]["priced_canopy_area_m2"] == 0
        battery = candidate["layout_provenance"]["parameters"]["battery_usable_kwh"]
        assert battery["tag"] == "P" and "synthetic stored supply" in battery["note"]
        assert "Riverbend" not in battery["note"]
        assert shape(candidate["polygon"]).is_valid


def test_access_screen_removes_only_regions_the_full_layout_cannot_fit() -> None:
    """The screen is necessary only: every region the full layout fits is kept, and the
    screened run fits and chooses exactly what the full layout does."""
    from shapely.geometry import Point

    from gisele.core import pv_siting as pv
    from gisele.data.pv_siting import catalogue_rows, compute, fit_candidate, prepare
    from tests.fixtures.pv_siting import access_plots

    request, terrain, centres = access_plots()
    rows = catalogue_rows()
    prepared = prepare(request, terrain)
    regions = pv.regions(prepared)
    name = {
        identifier: next(k for k, c in centres.items() if region.contains(Point(c)))
        for identifier, region in regions
    }
    assert sorted(name.values()) == ["A", "B", "C", "D"]
    _, capacity = request.design()
    full = [fit_candidate(i, r, prepared, terrain, capacity, rows) for i, r in regions]
    kept = pv.reachable(
        regions, pv.access_corridors(prepared.area, prepared.blocked, prepared.roads)
    )
    status = {
        name[i]: (keep, f["status"]) for (i, _), keep, f in zip(regions, kept, full, strict=True)
    }
    # A touches the road's clearing, D reaches it by a 6 m corridor: both kept and fitted.
    # C's 2 m corridor and B's enclosure leave no 3 m track: removed, and unfittable.
    assert status == {
        "A": (True, "fits"),
        "B": (False, "infeasible"),
        "C": (False, "infeasible"),
        "D": (True, "fits"),
    }
    assert all(keep for keep, f in zip(kept, full, strict=True) if f["status"] == "fits")
    result = compute(request, terrain, rows)
    by_name = {name[a["candidate_id"]]: a["status"] for a in result["attempts"]}
    assert by_name == {
        "A": "fits",
        "B": pv.SCREENED_OUT,
        "C": pv.SCREENED_OUT,
        "D": "fits",
    }
    chosen = pv.choose([f for f in full if f["status"] == "fits"])
    assert result["candidates"] == [
        {k: v for k, v in c.items() if k != "region"} for c in canonical_normalise(chosen)
    ]
    screen = result["access_screen"]
    assert (screen["regions"], screen["fitted"], screen["screened_out"]) == (4, 2, 2)
    assert screen["track_width_m"] == 3 and screen["slack_m"] == pv.ACCESS_SLACK_M


def test_a_fitter_geometry_error_is_one_failed_candidate_not_a_failed_run(monkeypatch) -> None:
    """A floating-point overlay failure inside the pinned fitter is recorded on its region; the run
    completes with the others."""
    import shapely
    from shapely.geometry import Point

    from gisele.data import pv_siting as data
    from tests.fixtures.pv_siting import access_plots

    request, terrain, centres = access_plots()
    real = data.plan_layout
    a_x, a_y = centres["A"]

    def plan_layout(*args, **kwargs):
        plot = data.shape(kwargs["plot"])
        to_m = data.Transformer.from_crs(4326, request.metric_crs, always_xy=True).transform
        if data.transform(to_m, plot).contains(Point(a_x, a_y)):
            raise shapely.errors.GEOSException("TopologyException: side location conflict")
        return real(*args, **kwargs)

    monkeypatch.setattr(data, "plan_layout", plan_layout)
    result = data.compute(request, terrain, data.catalogue_rows())
    statuses = sorted(a["status"] for a in result["attempts"])
    assert statuses == ["fits", data.GEOMETRY_ERROR, "no_road_connection", "no_road_connection"]
    assert result["status"] == "partial" and len(result["candidates"]) == 1


def canonical_normalise(value):
    from gisele.core import canonical

    return canonical.normalise(value)


def test_mapped_streams_stand_30_m_clear_from_the_centreline(monkeypatch) -> None:
    """The prototype read OSM water 15 m wide, then set fences back 15 m more: 30 m from a stream's
    centreline. Tracks keep the same distance."""
    from dataclasses import replace

    from pyproj import Transformer
    from shapely.geometry import LineString
    from shapely.ops import transform

    from gisele.core.pv_siting import RULES
    from gisele.data.pv_siting import prepare
    from tests.fixtures.pv_siting import inputs

    request, terrain = inputs()
    crs = terrain.rasters["canopy"].crs
    to_m = Transformer.from_crs(4326, crs, always_xy=True).transform
    to_ll = Transformer.from_crs(crs, 4326, always_xy=True).transform
    x, y = (round(v) for v in to_m(*request.load_centre))
    stream_m = LineString([(x + 20, y - 60), (x + 20, y + 110)])
    terrain = replace(terrain, water=(transform(to_ll, stream_m),))
    request = request.model_copy(update={"metric_crs": crs})
    now = prepare(request, terrain)
    assert now.land.distance(stream_m) >= 30 - 0.05
    assert now.land.distance(stream_m) < 31
    assert now.blocked.buffer(-0.01).contains(stream_m.buffer(29.9).intersection(now.area))
    monkeypatch.setitem(RULES, "osm_water_reading_m", 1e-6)  # the port before: 15 m
    before = prepare(request, terrain)
    assert 15 - 0.05 <= before.land.distance(stream_m) < 16
    assert before.land.area > now.land.area


def test_limits_are_explicit_without_resampling_or_changing_the_polygon(monkeypatch) -> None:
    from shapely.geometry import box, mapping

    from gisele.core.pv_siting import Capacity
    from gisele.data import pv_siting as data
    from tests.fixtures.pv_siting import inputs

    request, terrain = inputs()
    lon, lat = request.load_centre
    large = request.model_copy(
        update={"outline": mapping(box(lon - 0.1, lat - 0.1, lon + 0.1, lat + 0.1))}
    )

    def forbidden(*args, **kwargs):
        pytest.fail("Oversized searches must stop before allocating or gridding")

    monkeypatch.setattr(data, "regrid", forbidden)
    result = data.compute(large, terrain, data.catalogue_rows())
    assert result["status"] == "too_large" and "25 million" in result["reason"]
    capacity = request.model_copy(
        update={"capacities": {"planner": Capacity(pv_kwp=1000, battery_usable_kwh=0, peak_kw=500)}}
    )
    assert (
        data.compute(capacity, terrain, data.catalogue_rows())["status"] == "unsupported_capacity"
    )


def test_catalogue_uses_run_mode_edits_and_ledger() -> None:
    from gisele.core.costs import apply_edits, apply_mode, parse_catalogue
    from gisele.data import adapters
    from gisele.data.catalogue import Catalogue
    from gisele.data.pv_siting import catalogue_rows

    ctx = adapters.DataContext(public=None, catalogue=Catalogue())
    edits = {
        "catalogue.mode": "current_v5_0147",
        "catalogue.fencing": {"value": 27, "measured": True, "note": "synthetic quote"},
    }
    rows = catalogue_rows(ctx, edits)
    expected = apply_edits(
        apply_mode(
            parse_catalogue(adapters.COST_CATALOGUE.package_text()),
            edits["catalogue.mode"],
            adapters.COST_CATALOGUE_06.package_text(),
        ),
        edits,
    )
    assert {key: row["rate"] for key, row in rows.items()} == {
        key: row.central for key, row in expected.items()
    }
    assert rows["fencing"]["tag"] == "measured"
    assert "synthetic quote" in rows["fencing"]["edit_note"]
    assert ctx.ledger.used() == {("cost-catalogue", "v9"), ("cost-catalogue-06-revised", "v4")}
    assert catalogue_rows()["fencing"]["rate"] != 27


def test_cropped_fence_quantities_measure_canopy_and_match_source_pixel_centres() -> None:
    from rasterio.features import geometry_mask
    from shapely.geometry import box, mapping

    from gisele.core.pv_siting import crown_peaks
    from gisele.data.pv_siting import fence_quantities, prepare
    from tests.fixtures.pv_siting import inputs

    request, terrain = inputs()
    prepared = prepare(request, terrain)
    # A synthetic fence exercises the measurement even where the open-land screen
    # would reject trees, so forced-zero clearing cannot pass this regression.
    a = prepared.affine
    prepared.layers["canopy"][450:455, 450:455] = 4
    prepared.layers["cover"][450:455, 450:455] = 40
    prepared.crown_pixels = crown_peaks(prepared.layers["canopy"])
    fence = box(*(a * (448, 458)), *(a * (458, 448)))
    out = fence_quantities(prepared, fence)
    pixels = geometry_mask([mapping(fence)], prepared.dims, a, invert=True)
    assert out["trees_over_3m_estimate"] == 1
    assert out["priced_canopy_area_m2"] == float((pixels & (prepared.layers["canopy"] > 1)).sum())
    assert out["canopy_area_over_3m_m2"] == 25
    assert out["cropland_m2"] == 25


def test_search_cells_counts_what_prepare_allocates() -> None:
    from gisele.data.pv_siting import prepare, search_cells
    from tests.fixtures.pv_siting import three_plots

    request, terrain = three_plots()
    prepared = prepare(request, terrain)
    assert search_cells(request.outline, request.metric_crs) == prepared.dims[0] * prepared.dims[1]


def test_pv_sources_tiles_hosts_and_a_failed_source(monkeypatch) -> None:
    from gisele.data import pv_sources

    assert pv_sources.dem_tiles((34.7, -23.07, 34.8, -23.02)) == [
        "Copernicus_DSM_COG_10_S24_00_E034_00_DEM"
    ]
    assert pv_sources.cover_tiles((34.7, -23.1, 34.8, -23.0)) == ["S24E033"]
    with pytest.raises(ValueError, match="host not in"):
        pv_sources.http("https://example.com/x")

    def broken(c, ext, year):
        raise TimeoutError("slow")

    monkeypatch.setattr(
        pv_sources, "SOURCES", (("osm", broken), ("dem", lambda c, e, y: {"files": []}))
    )
    got = pv_sources.acquire(object(), {}, 2025)
    assert got["sources"]["osm"]["error"] == "TimeoutError: slow"
    assert "error" not in got["sources"]["dem"] and got["manifest"]["dem"] == {"files": []}


def test_the_line_is_priced_to_the_load_centre_on_block7s_cable_for_the_peak() -> None:
    """pv-siting/6: the target is the load centre, as pv-siting/5 had it, and the result says so;
    the cable is Block 7's for the village's design peak."""
    from pyproj import Transformer
    from shapely.geometry import Point

    from gisele.core.pv_plot_costs import connection_cost
    from gisele.core.pv_siting import Capacity, Request
    from gisele.data.pv_siting import CONNECTION_TARGET, catalogue_rows, connect, prepare
    from tests.fixtures.pv_siting import three_plots

    request, terrain = three_plots()
    to_m = Transformer.from_crs(4326, request.metric_crs, always_xy=True).transform
    x, y = to_m(*request.load_centre)
    house = Point(x - 260, y - 150)  # in the south-west opening
    rows, cap = catalogue_rows(), Capacity(pv_kwp=22, battery_usable_kwh=44, peak_kw=10)
    prepared = prepare(request, terrain)
    line = connect(house, prepared, cap, rows)
    assert line is not None and line["target"]["kind"] == "load_centre"
    assert line["length_m"] == pytest.approx(house.distance(Point(x, y)))
    assert line["route"] == "straight" and line["water"] == {"crosses": False}
    # the same line as connection_cost on the peak: the PV size plays no part
    same = connection_cost(line["length_m"], rows, load_kw=10, mode="overhead")
    assert line["conductor"] == same["conductor"] and line["line_usd"] == same["line_usd"]
    bigger = connect(house, prepared, cap.model_copy(update={"pv_kwp": 220}), rows)
    assert bigger is not None and bigger["line_usd"] == line["line_usd"]
    assert CONNECTION_TARGET["kind"] == "load_centre"
    assert "lv_tree" not in Request.model_fields


@pytest.mark.parametrize("bridge", [True, False])
def test_the_river_rule_routes_lv_over_a_mapped_road_else_spans_mv_and_flags(bridge) -> None:
    """A straight line over mapped water: the cheaper of LV routed on Block 7's graph (the
    river a barrier, the mapped road the crossing) and an MV long span with its structures;
    flagged, and dropped only with no LV route and no MV allowed."""
    from shapely.geometry import Point

    from gisele.core.pv_siting import Capacity
    from gisele.data.pv_siting import catalogue_rows, connect, prepare
    from tests.fixtures.pv_siting import river_plots

    request, terrain, (hx, hy) = river_plots(bridge=bridge)
    prepared = prepare(request, terrain)
    house = Point(hx, hy - 30)
    rows = catalogue_rows()
    line = connect(house, prepared, Capacity(pv_kwp=22, battery_usable_kwh=44, peak_kw=10), rows)
    assert line is not None and line["water"]["crosses"]
    # the river is 100 m wide, read 15 m wider each side as mapped OSM water is
    assert line["water"]["straight_over_water_m"] == pytest.approx(130, abs=0.5)
    options = line["water"]["options_usd"]
    assert ("lv_routed" in options) is bridge and "mv_long_span" in options
    mv_cost = options["mv_long_span"]
    if bridge:
        assert line["route"] == "lv_routed" and options["lv_routed"] < mv_cost
        assert line["length_m"] > house.distance(prepared.load) and line["route_road_m"] > 0
        assert line["voltage"].startswith("LV")
        # the one place the mapped road crosses the water, for its field check: the river's
        # 100 m and the 15 m OSM reading each side, no fence setback
        (crossing,) = line["crossings"]
        assert crossing["over_water_m"] == pytest.approx(130, abs=0.5)
        from pyproj import Transformer

        to_m = Transformer.from_crs(4326, prepared.crs, always_xy=True).transform
        # on the road 400 m east, in the middle of the river (y + 60 to y + 160 of the
        # load centre, the north opening's centre at y + 260)
        mid = Point(*to_m(*crossing["at"]))
        assert mid.distance(Point(hx + 400, hy - 150)) < 1
    else:
        assert line["route"] == "mv_long_span" and line["crossing_usd"] == pytest.approx(
            1492.48, abs=0.01
        )
        assert line["wide_crossings_m"] == [pytest.approx(130, abs=0.5)]
        # no LV route and no MV: the one case the rule drops
        no_mv = prepare(request.model_copy(update={"mv_allowed": False}), terrain)
        assert (
            connect(house, no_mv, Capacity(pv_kwp=22, battery_usable_kwh=44, peak_kw=10), rows)
            is None
        )


@pytest.mark.parametrize("bridge", [False, True])
def test_a_fit_over_the_river_records_its_target_and_flags_the_crossing(bridge) -> None:
    from gisele.data.pv_siting import catalogue_rows, compute
    from tests.fixtures.pv_siting import river_plots

    request, terrain, _ = river_plots(bridge=bridge)
    result = compute(request, terrain, catalogue_rows())
    assert result["status"] == "complete"
    assert result["connection_target"]["kind"] == "load_centre"
    crossing = [c for c in result["candidates"] if c["cost"]["connection"]["water"]["crosses"]]
    assert crossing, "the north plot's line crosses the river"
    for c in crossing:
        assert "connection crosses mapped water" in c["flags"]
        line = c["cost"]["connection"]
        assert line["route"] == ("lv_routed" if bridge else "mv_long_span")
        if not bridge:
            assert line["crossing_status"] == "placeholder, not yet sourced"
    first = result["candidates"][0]
    checks = {f["id"]: f for f in result["field_checks"]}
    assert ("pv_connection_crossing" in checks) is first["cost"]["connection"]["water"]["crosses"]
    if "pv_connection_crossing" in checks:
        check = checks["pv_connection_crossing"]
        if bridge:
            assert "a bridge, a ford or a culvert" in check["question"]
            assert check["metres_over_water"] == pytest.approx(130, abs=0.5) and check["at"]
        else:
            assert check["crossing_status"] == "placeholder, not yet sourced"
