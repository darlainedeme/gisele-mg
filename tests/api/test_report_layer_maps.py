"""The maps: the report's map slots drawn from the layers the run stores, kept once a run, the
placeholder only where the run holds none, and no home or building drawn. Read from the synthetic
data's raster store, built as the background pass builds it."""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import shapely

from gisele.api import context_pass as cp
from gisele.api import raster_store as rs
from gisele.api import report as rp
from gisele.api import report_evidence_maps as evidence
from gisele.api import report_layer_maps as lm
from gisele.data import layout
from gisele.data.storage import LocalStore, NotFound
from tests.api.test_raster_store import _aoi, _io
from tests.fixtures import synthetic

RUN = "r_maps"


@pytest.fixture(scope="module")
def stored(tmp_path_factory: pytest.TempPathFactory) -> tuple[LocalStore, Any]:
    """A run's raster store as the background pass keeps it, and its tiles part."""
    ctx = synthetic.build(tmp_path_factory.mktemp("maps_data"))
    store = LocalStore(tmp_path_factory.mktemp("maps_store"))
    aoi = _aoi()
    got = rs.build(store, RUN, ctx, aoi, 2023, which=rs.layers(io_reader=_io))
    kept = {"version": rs.CODE_VERSION, "pass_version": cp.VERSION, "body": got}
    store.put_bytes(cp.part_path(RUN, rs.PART), json.dumps(kept).encode())
    site = aoi.shape()
    c = site.centroid
    town = {
        "name": "Testville",
        "people": 12345,
        "distance_km": 4.2,
        "from": "edge",
        "rule": "the nearest DRE Atlas settlement of 10,000 people or more",
        "line": shapely.geometry.mapping(
            shapely.LineString([(c.x, c.y + 0.004), (c.x + 0.03, c.y + 0.03)])
        ),
    }
    cell = shapely.box(c.x - 0.04, c.y - 0.04, c.x + 0.04, c.y + 0.04)
    feedstock = {
        "id": "feedstock-cereals",
        "title": "Cereal production (MapSPAM 2020), 5 arc-minute cells",
        "data": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": shapely.geometry.mapping(cell),
                    "properties": {"value": 120.0, "colour": "#77c679"},
                }
            ],
        },
        "disk": {
            "geometry": shapely.geometry.mapping(c.buffer(0.03)),
            "rule": "the run's biomass reach",
        },
        "legend": {
            "unit": "tonnes of cereal a year",
            "stops": [{"value": 0, "colour": "#ffffe5"}, {"value": 120, "colour": "#77c679"}],
        },
        "source": {
            "dataset": {"id": "mapspam-2020", "version": "2020-v2r2"},
            "attribution": "IFPRI (2024), MapSPAM 2020. More words.",
            "licence": "CC-BY-SA-4.0",
        },
    }
    tiles = {"version": "test", "body": {"layers": [feedstock], "nearest_town": town}}
    store.put_bytes(cp.part_path(RUN, "tiles"), json.dumps(tiles).encode())
    return store, aoi


def run_data(
    store: LocalStore,
    aoi: Any,
    distributed: bool = False,
    kept: dict[str, bytes] | None = None,
    status: str = "done",
    digests: dict[str, str] | None = None,
) -> rp.RunData:
    def file(step: str, name: str) -> bytes | None:
        try:
            return store.get_bytes(layout.run_file(RUN, step, name))
        except NotFound:
            return None

    def keep(step: str, name: str, data: bytes) -> None:
        if kept is not None:
            kept[name] = data
        store.put_bytes(layout.run_file(RUN, step, name), data, "image/png")

    return rp.RunData(
        run={"run_id": RUN, "status": status},
        site={"geom": shapely.geometry.mapping(aoi.shape())},
        read=lambda name: None,
        file=file,
        layer=lambda step, name: None,
        lens="planner",
        distributed=distributed,
        keep=keep,
        raw=file,
        digests=digests or {},
    )


def test_each_map_is_drawn_from_the_stored_layers_where_the_run_holds_them(
    stored: tuple[LocalStore, Any],
) -> None:
    store, aoi = stored
    doc, d = rp.Doc(), run_data(store, aoi)
    for key in ("landcover", "people", "regional-access", "biomass-map", "risk-map"):
        got = lm.SLOTS[key](doc, d)
        assert got and "<figure" in got, key
    # the synthetic data holds no wind atlas: that slot keeps its placeholder
    assert lm.SLOTS["wind-map"](doc, d) is None
    supply = "".join(evidence.slots(doc, d, "supply"))
    assert "Wind exposure" in supply and "not supplied" not in supply
    assert "The Global Wind Atlas is not stored for this run's area" in html.unescape(supply)
    context = "".join(evidence.slots(doc, d, "context"))
    assert "data:image/png;base64," in context and "not supplied" not in context
    # v7's Annex 2 holds the concentration pair, so Community and demand does not draw it twice
    annex = "".join(evidence.slots(doc, d, "annex-2"))
    assert "id='population-concentration'" in annex and "id='electricity-concentration'" in annex
    assert "population-concentration" not in "".join(evidence.slots(doc, d, "community"))
    # the regional map names the stored town and says what is not stored
    regional = lm.regional(rp.Doc(), d) or ""
    assert "Testville" in regional and "Ports and airports are not stored" in regional
    assert "data-map=" in regional


def test_a_map_is_drawn_once_a_run_and_kept(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The first report of a done run draws a map from the stored layers and keeps
    it beside them; every later report reads the kept image, and nothing is drawn again."""
    shared, aoi = stored
    # its own copy of the run's folder, so no other test has kept this map first
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    kept: dict[str, bytes] = {}
    first = lm.draw_land_cover(run_data(store, aoi, kept=kept))
    assert first and kept
    d = run_data(store, aoi)
    name = lm.kept_name("landcover", d, lm.map_inputs(d, [("land_cover", None)]))
    assert name.startswith(f"{lm.KEPT}/landcover-") and kept[name] == first

    def no_drawing(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a kept map was drawn again")

    monkeypatch.setattr(lm, "raster_map", no_drawing)
    assert lm.draw_land_cover(run_data(store, aoi)) == first


def test_only_a_done_run_keeps_and_its_inputs_name_the_kept_map(
    stored: tuple[LocalStore, Any], tmp_path: Path
) -> None:
    shared, aoi = stored
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    kept: dict[str, bytes] = {}
    assert lm.draw_land_cover(run_data(store, aoi, kept=kept, status="running"))
    assert kept == {}
    d = run_data(store, aoi)
    before = lm.kept_name("landcover", d, lm.map_inputs(d, [("land_cover", None)]))
    later = run_data(store, aoi, digests={"block2": "a later roads output"})
    after = lm.kept_name("landcover", later, lm.map_inputs(later, [("land_cover", None)]))
    assert before != after
    assert lm.band_digest(d, "land_cover") and lm.band_digest(d, "land_cover") in "".join(
        lm.band_inputs(d, [("land_cover", None)])
    )
    # the risk map names block 7's output too
    risk = [lm.step_input(run_data(store, aoi, digests={"block7@planner": "x"}), "block7@planner")]
    assert risk == ["block7@planner:x"]


def test_a_partial_map_is_drawn_but_never_kept(
    stored: tuple[LocalStore, Any], tmp_path: Path
) -> None:
    """A band asked for and not read leaves the map short of a panel: it is drawn without
    it, the hole is noted for the report, and nothing is kept."""
    from gisele.api import report_cache as kept_cache

    shared, aoi = stored
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    kept: dict[str, bytes] = {}
    d = run_data(store, aoi, kept=kept)
    first = lm.band_names(d, "land_use")[0]

    def raw(step: str, name: str) -> bytes | None:
        if name.endswith(f"/{first}.tif") or f"land_use/{first}" in name:
            return None  # this one band fails to read
        try:
            return store.get_bytes(layout.run_file(RUN, step, name))
        except NotFound:
            return None

    d.raw = raw
    with kept_cache.watching() as holes:
        got = lm.draw_land_use(d)
    assert got and kept == {}
    assert any("land_use" in h for h in holes)


def test_a_failing_map_never_fails_the_report(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A map that raises, a read error or anything else, leaves its slot with one honest
    line and a hole noted, the report goes on, and no pyplot figure is left open."""
    import matplotlib.pyplot as plt

    from gisele.api import report_cache as kept_cache

    shared, aoi = stored
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    open_before = set(plt.get_fignums())

    def broken(*_a: Any, **_k: Any) -> Any:
        # raised after the map's figure is open, as a failed read would
        raise OSError("RasterioIOError: the band could not be read")

    monkeypatch.setattr(lm, "_raster_panels", broken)
    with kept_cache.watching() as holes:
        context = html.unescape("".join(evidence.slots(rp.Doc(), run_data(store, aoi), "context")))
    assert evidence.FAILED in context
    assert any("landcover" in h for h in holes)
    assert set(plt.get_fignums()) == open_before


def test_the_feedstock_map_carries_mapspam_s_licence_in_full(
    stored: tuple[LocalStore, Any],
) -> None:
    """MapSPAM is share-alike: its whole attribution, IFPRI's "bears no responsibility" sentence
    included, and "CC BY-SA 4.0" go with the map."""
    src = {
        "dataset": {"id": "mapspam-2020", "version": "2020-v2r2"},
        "attribution": "IFPRI (2024), MapSPAM 2020. IFPRI bears no responsibility for the "
        "analyses or interpretations of the data presented here.",
        "licence": "CC-BY-SA-4.0",
    }
    line = lm.source_credit(src)
    assert "IFPRI bears no responsibility" in line and "CC BY-SA 4.0" in line
    assert lm.source_credit({**src, "dataset": {"id": "glw4"}}) == "IFPRI (2024), MapSPAM 2020"
    store, aoi = stored
    got = html.unescape(lm.feedstock(rp.Doc(), run_data(store, aoi)) or "")
    assert "CC BY-SA 4.0" in got


def test_a_band_is_read_windowed_and_decimated(stored: tuple[LocalStore, Any]) -> None:
    store, aoi = stored
    d = run_data(store, aoi)
    whole = lm.band(d, "land_cover")
    c = aoi.shape().centroid
    frame = (c.x - 0.01, c.y - 0.01, c.x + 0.01, c.y + 0.01)
    part = lm.band(d, "land_cover", frame=frame)
    assert part.data.size < whole.data.size
    assert max(part.data.shape) <= lm.MAX_PX


def test_a_distributed_copy_keeps_its_own_maps_and_masks_few_homes(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A downloaded report is the distributed view. Its kept maps are its own, and the demand
    surface's squares of fewer than 3 homes show no figure, as its route serves them."""
    store, aoi = stored
    # a raster map masks nothing, so the preview's and the copy's are one kept map; a map that
    # masks is kept apart in the masked view
    assert lm.kept_name("people", run_data(store, aoi)) == lm.kept_name(
        "people", run_data(store, aoi, distributed=True)
    )
    dist = lm.kept_name("masked", run_data(store, aoi, distributed=True), masks=True)
    assert dist.endswith("-distributed.png")
    assert not lm.kept_name("masked", run_data(store, aoi), masks=True).endswith("-distributed.png")

    c = aoi.shape().centroid
    squares = [
        shapely.box(c.x + i * 0.001, c.y, c.x + (i + 1) * 0.001, c.y + 0.001) for i in range(3)
    ]
    fc = {
        "unit": "kWh/year per square",
        "features": [
            {
                "geometry": shapely.geometry.mapping(g),
                "properties": {
                    "few_buildings": i == 1,
                    "total_kwh": None if i == 1 else 100.0 * (i + 1),
                },
            }
            for i, g in enumerate(squares)
        ],
    }
    asked: list[bool] = []

    def surface(d: rp.RunData) -> dict[str, Any]:
        asked.append(d.distributed)
        return fc

    monkeypatch.setattr(lm, "demand_squares", surface)
    got = lm.demand_pair(rp.Doc(), run_data(store, aoi, distributed=True)) or ""
    assert asked == [True]
    assert "no figure shown" in got and "Hatched squares show no figure" in got
    assert "fewer than 3 homes" not in got.replace("fewer than 3 homes (or", "")
    assert got.count("kWh in year 1") == 2


def test_the_release_view_masks_and_keeps_its_maps_apart(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A report built granular, then the release switch flipped and the preview built again: the
    demand surface's squares under 3 homes are masked, and no map kept granular is read."""
    from gisele.api import demand_breakdown as db
    from gisele.api import release

    shared, aoi = stored
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    store.put_bytes(layout.run_file(RUN, "block4", db.SURFACE_FILE), b"{}")
    store.put_bytes(
        layout.run_file(RUN, "block4", db.SUMMARY_FILE),
        json.dumps({"status": "available", "bundles": {"central": {}}}).encode(),
    )
    asked: list[bool] = []

    def surface(*_a: Any, protect: bool, **_k: Any) -> dict[str, Any]:
        asked.append(protect)
        return {"features": []}

    monkeypatch.setattr(db, "surface", surface)
    monkeypatch.delenv(release.VARIABLE, raising=False)
    granular = run_data(store, aoi)
    lm.demand_squares(granular)
    first = lm.draw_people(granular)

    def people_name(d: rp.RunData) -> str:
        panels = [(p[0], p[1]) for p in lm.people_panels(d)]
        return lm.kept_name("people", d, lm.map_inputs(d, panels))

    kept_granular = people_name(granular)
    assert first and store.get_bytes(layout.run_file(RUN, "context", kept_granular)) == first

    monkeypatch.setenv(release.VARIABLE, release.RELEASE)
    preview = run_data(store, aoi)  # the preview, not a downloaded copy
    lm.demand_squares(preview)
    assert asked == [False, True]
    kept_release = people_name(preview)
    # the population map masks nothing, so the release view reads the one kept map
    assert kept_release == kept_granular
    drawn: list[str] = []
    real = lm.raster_map

    def counted(*a: Any, **k: Any) -> Any:
        drawn.append("x")
        return real(*a, **k)

    monkeypatch.setattr(lm, "raster_map", counted)
    assert lm.draw_people(preview) == first
    assert drawn == []  # read kept: nothing in it is masked in either view


def test_no_map_draws_a_home_or_a_building(stored: tuple[LocalStore, Any]) -> None:
    """The maps read layers, never the twin's buildings: a run data that cannot give them
    still draws every map."""
    store, aoi = stored
    d = run_data(store, aoi, distributed=True)

    def no_buildings() -> list[dict[str, Any]]:
        raise AssertionError("a map read the buildings")

    d.buildings = no_buildings  # type: ignore[method-assign]
    for key, draw in lm.SLOTS.items():
        if key == "electricity-concentration":
            continue  # the surface's own route masks it, tested above
        draw(rp.Doc(), d)


def test_a_run_with_no_stored_layers_says_why_each_map_is_not_drawn(tmp_path: Path) -> None:
    """A run made before its layers were stored draws none of them and says so, slot by slot, never
    "not supplied"."""
    store = LocalStore(tmp_path)
    d = run_data(store, _aoi())
    for key, draw in lm.SLOTS.items():
        assert draw(rp.Doc(), d) is None, key
    for section in ("context", "annex-2", "community", "supply", "risks", "fieldplan"):
        got = html.unescape("".join(evidence.slots(rp.Doc(), d, section)))
        assert "not supplied" not in got.lower(), section
    context = html.unescape("".join(evidence.slots(rp.Doc(), d, "context")))
    assert context.count(lm.BEFORE) == 3
    annex = html.unescape("".join(evidence.slots(rp.Doc(), d, "annex-2")))
    assert "stored no 100 m demand surface" in annex


def test_the_regional_map_carries_the_stored_grid_for_orientation(
    stored: tuple[LocalStore, Any],
) -> None:
    """The district's roads and the mapped grid around the site and its nearest
    town, said to be for orientation; a run with no grid stored draws none and says none."""
    store, aoi = stored
    d = run_data(store, aoi)
    bare = lm.regional(rp.Doc(), d) or ""
    assert "with the mapped grid" not in bare and "gridfinder" not in bare
    c = aoi.shape().centroid
    d.grid = [(shapely.LineString([(c.x - 0.05, c.y), (c.x + 0.05, c.y + 0.01)]), "mv")]
    got = lm.regional(rp.Doc(), d) or ""
    assert "with the mapped grid for orientation" in got
    assert "grid lines: OpenStreetMap (P) and gridfinder (P)" in got
    assert "MV line (mapped)" in got


def test_a_site_in_a_town_says_so(stored: tuple[LocalStore, Any], tmp_path: Path) -> None:
    store, aoi = stored
    local = LocalStore(tmp_path)
    for part in (rs.PART,):
        local.put_bytes(cp.part_path(RUN, part), store.get_bytes(cp.part_path(RUN, part)))
    town = {"name": "Bigtown", "people": 63994, "distance_km": 0.0, "line": None}
    local.put_bytes(
        cp.part_path(RUN, "tiles"),
        json.dumps({"version": "test", "body": {"layers": [], "nearest_town": town}}).encode(),
    )
    got = lm.regional(rp.Doc(), run_data(local, aoi)) or ""
    assert "The site lies in Bigtown, 63,994 people" in got


def test_a_key_shows_the_decimals_its_stops_need() -> None:
    stops = [{"value": v} for v in (0.0, 2.7, 5.4, 10.9)]
    assert [lm.stop_label(float(s["value"]), stops) for s in stops] == ["0.0", "2.7", "5.4", "10.9"]
    assert lm.stop_label(1142.0, [{"value": 1142.0}]) == "1,142"
    assert lm.first_sentence("Data from the Atlas. More words here.") == "Data from the Atlas"


def test_the_plan_labels_the_stored_sizes_and_says_what_is_not_designed(
    stored: tuple[LocalStore, Any],
) -> None:
    store, aoi = stored
    c = aoi.shape().centroid
    plot = shapely.box(c.x, c.y, c.x + 0.0004, c.y + 0.0004)
    outputs = {
        "block5": {
            "chosen": {
                "polygon": shapely.geometry.mapping(plot),
                "area_m2": 2076.4,
                "width_m": 45.1,
                "height_m": 46.1,
                "access_road_m": 71.7,
                "land_status": {
                    "landcover": "grassland",
                    "inside_study_area": False,
                    "overlaps": [],
                    "tenure": "a field item, always",
                },
            }
        },
        "block6@planner": {
            "sizes": {
                "pv_kwp": {"value": 143.032},
                "battery_kwh_usable": {"value": 270.348},
                "genset_kw": {"value": 7.2},
                "wind_kw": {"value": 0.0},
            }
        },
    }
    ph = {"features": [{"geometry": shapely.geometry.mapping(c), "properties": {}}]}
    d = run_data(store, aoi)
    d.read = lambda name: outputs.get(name)  # type: ignore[method-assign]
    d.layer = lambda step, name: ph if name == "power_house" else None  # type: ignore[method-assign]
    assert lm.plan_sizes(d) == [
        "PV array 143 kWp",
        "battery, usable 270 kWh",
        "diesel genset 7.2 kW",
    ]
    got = lm.powerhouse(rp.Doc(), d) or ""
    assert "45 by 46 m, 2,076 m²" in got and "PV array 143 kWp" in got
    assert "The fenced compound and the PV rows are not designed at this step" in got
    assert "not supplied" not in got
    # block 5's stored road access and land status
    assert (
        "The plot: its edge is 72 m from the nearest mapped road; it lies on grassland, "
        "outside the study outline; it overlaps no mapped land use or public building; who "
        "holds the land is checked in the field." in got
    )
    assert "stands" not in got  # the power house is on its plot
    supply = "".join(evidence.slots(rp.Doc(), d, "supply"))
    assert (
        "Powerhouse: the site plan" in supply
        and "physical plant layout is not supplied" not in supply
    )
    # a power house the run's user set off the plot is drawn where it is stored, and the caption
    # says how far it stands
    far = shapely.Point(c.x + 0.012, c.y + 0.012)
    d_far = run_data(store, aoi)
    d_far.run = {"run_id": RUN, "params": {"root_point": [far.x, far.y]}}
    d_far.read = d.read  # type: ignore[method-assign]
    d_far.layer = lambda step, name: (  # type: ignore[method-assign]
        {"features": [{"geometry": shapely.geometry.mapping(far), "properties": {}}]}
        if name == "power_house"
        else None
    )
    off = html.unescape(lm.powerhouse(rp.Doc(), d_far) or "")
    assert "The power house stands 1.7 km from this plot, at the point the run's user" in off
    # v8 keeps the power house in its community's frame (M11) before the plan (M15), and the
    # figures number in that order
    frame = supply.index("the plan with the plot block 5 chose follows")
    plan = supply.index("the plot block 5 chose for the plant")
    assert frame < plan
    assert supply.count("<figure") >= 2


# ----------------------------------------------------------------------- v8's new rows


def test_the_solar_maps_are_labelled_by_their_band(stored: tuple[LocalStore, Any]) -> None:
    """v8's P04: the solar layer's one unit field names both units, so each map takes its
    unit from the band it draws."""
    store, aoi = stored
    d = run_data(store, aoi)
    names = lm.band_names(d, "solar")
    assert names
    got = html.unescape(lm.solar(rp.Doc(), d) or "")
    assert "kWh/m2 or kWh/kWp" not in got
    if "GHI" in names:
        assert "Global horizontal irradiation around the site, in kWh/m² a day" in got
    if "PVOUT" in names:
        assert "Specific PV output around the site, in kWh/kWp a day" in got
    # each band kept under its own inputs, so a new solar band draws anew
    inputs = lm.map_inputs(d, [("solar", names[0])])
    assert lm.kept_name(f"solar-{names[0]}", d, inputs).startswith(f"{lm.KEPT}/solar-{names[0]}-")
    assert lm.band_digest(d, "solar", names[0]) in "".join(inputs)


def test_the_wealth_cells_carry_the_credit(stored: tuple[LocalStore, Any], tmp_path: Path) -> None:
    """The 2.4 km cells in their stored colours, credited in the words from the one
    constant, though the stored layer carries the older ones."""
    from gisele.api import rwi_credit

    store, aoi = stored
    local = LocalStore(tmp_path)
    local.put_bytes(cp.part_path(RUN, rs.PART), store.get_bytes(cp.part_path(RUN, rs.PART)))
    c = aoi.shape().centroid
    cells = [
        shapely.box(c.x + i * 0.02, c.y, c.x + (i + 1) * 0.02, c.y + 0.02) for i in range(-1, 2)
    ]
    wealth = {
        "id": "wealth-cells",
        "legend": {
            "stops": [
                {"value": -1.5, "colour": "#a50026"},
                {"value": 0.0, "colour": "#feffbe"},
                {"value": 1.5, "colour": "#006837"},
            ]
        },
        "source": {"attribution": "Relative Wealth Index, Meta and CIESIN (Chi et al. 2022)"},
        "data": {
            "features": [
                {
                    "geometry": shapely.geometry.mapping(g),
                    "properties": {"rwi": v, "colour": col},
                }
                for g, v, col in zip(
                    cells, (-0.5, -0.2, 0.4), ("#fdbf6f", "#fee08b", "#d9ef8b"), strict=True
                )
            ]
        },
    }
    local.put_bytes(
        cp.part_path(RUN, "tiles"),
        json.dumps({"version": "test", "body": {"layers": [wealth]}}).encode(),
    )
    got = html.unescape(lm.wealth_cells(rp.Doc(), run_data(local, aoi)) or "")
    assert "3 cells of 2.4 km around the site, from -0.50 to 0.40 here" in got
    assert rwi_credit.CREDIT in got and "Meta and CIESIN" not in got
    assert "it describes the area, not a home" in got
    # a run whose tiles hold no wealth cells keeps the slot empty
    assert lm.wealth_cells(rp.Doc(), run_data(LocalStore(tmp_path / "none"), aoi)) is None


def test_tree_km_reads_the_network_against_the_tree_class() -> None:
    """v8's P08: a line across a band whose west half is tree cover crosses trees for about
    half its length."""
    import numpy as np

    data = np.full((10, 20), 30, dtype=np.int16)
    data[:, :10] = lm.TREE_CLASS
    g = lm.Grid(data=data, ok=np.ones_like(data, dtype=bool), extent=(0.0, 0.02, 0.0, 0.01))
    line = shapely.LineString([(0.0005, 0.005), (0.0195, 0.005)])
    total, trees = lm.tree_km(g, [line])
    assert total == pytest.approx(2.11, abs=0.02)
    assert trees / total == pytest.approx(0.5, abs=0.04)


def test_the_trees_map_draws_under_the_network(stored: tuple[LocalStore, Any]) -> None:
    store, aoi = stored
    d = run_data(store, aoi)
    c = aoi.shape().centroid
    line = shapely.LineString([(c.x - 0.003, c.y), (c.x + 0.003, c.y + 0.002)])
    backbone = {"features": [{"geometry": shapely.geometry.mapping(line), "properties": {}}]}
    d.layer = lambda step, name: backbone if name == "backbone" else None  # type: ignore[method-assign]
    got = html.unescape(lm.trees(rp.Doc(), d) or "")
    assert "tree cover at 10 m under the designed network" in got
    assert "None of the network's 0.7 km crosses mapped tree cover." in got
    # no network designed: no map
    assert lm.trees(rp.Doc(), run_data(store, aoi)) is None


def test_the_sample_sections_show_no_small_count(stored: tuple[LocalStore, Any]) -> None:
    """v8's P13: block 2's sections with the field plan's sample in each; a section of fewer than 3
    households shows no figure, and no home is drawn."""
    store, aoi = stored
    c = aoi.shape().centroid
    boxes = [
        shapely.box(c.x + i * 0.002, c.y, c.x + (i + 1) * 0.002, c.y + 0.002) for i in range(3)
    ]
    sections = {
        "features": [
            {"geometry": shapely.geometry.mapping(b), "properties": {"section": i}}
            for i, b in enumerate(boxes)
        ]
    }
    rule = "10 points at 90% confidence, finite-population corrected against 50 households"
    d = run_data(store, aoi)
    d.layer = lambda step, name: sections if name == "sections" else None  # type: ignore[method-assign]
    d.fieldplan = {
        "samples": [
            {"section": 0, "households": 50, "sample": 29, "rule": rule},
            {"section": 1, "households": 2, "sample": 2, "rule": rule},
            {"section": 2, "households": 25, "sample": 19, "rule": rule},
        ]
    }
    got = html.unescape(lm.sample_sections(rp.Doc(), d) or "")
    assert "section 1: 29 of 50 households sampled" in got
    assert "section 2: fewer than 3 households, no figure shown" in got
    assert "2 of 2" not in got
    assert "48 of 75 in all" in got and "No home is drawn" in got
    d.fieldplan = None
    assert lm.sample_sections(rp.Doc(), d) is None


def test_the_national_map_reads_the_ranks_table(stored: tuple[LocalStore, Any]) -> None:
    """v8's P01: the country's atlas settlements from the table the ranks read, kept for the
    table's version; no reader or no table keeps the slot empty."""
    store, aoi = stored
    c = aoi.shape().centroid
    nat = {
        "status": "computed",
        "iso3": "MOZ",
        "reference_version": "2025-06-10",
        "count": 3,
        "left_out": 1,
        "lon": [c.x - 1.0, c.x, c.x + 1.0],
        "lat": [c.y - 1.0, c.y, c.y + 1.0],
        "rwi": [-0.9, -0.2, 0.6],
        "source": "the settlement atlas, 2025-06-10",
    }
    d = run_data(store, aoi)
    assert lm.national_wealth(rp.Doc(), d) is None
    d.national_rwi = lambda: nat
    got = lm.national_wealth(rp.Doc(), d) or ""
    assert "Relative wealth across Mozambique: 3 atlas settlements" in got
    assert "1 settlement without an index is not drawn" in got
    assert "data:image/png;base64," in got
    # before the report reads the ranks, the caption promises no annex
    assert "wealth annex" not in got and "not placed among them" not in got
    # kept under the table's version, so a rebuilt table draws anew
    assert lm.kept_name("national-wealth", d, ["rwi-table:2025-06-10"]) != lm.kept_name(
        "national-wealth", d, ["rwi-table:2026-01-01"]
    )
    d.national_rwi = lambda: {"status": "unavailable"}
    assert lm.national_wealth(rp.Doc(), d) is None


def test_the_national_map_names_the_annex_only_where_it_draws(
    stored: tuple[LocalStore, Any],
) -> None:
    """P01's caption: the ranks follow in the wealth annex only where C27 and T26 draw them; a site
    no atlas settlement holds says why it is not ranked, in Wealth's words."""
    store, aoi = stored
    c = aoi.shape().centroid
    nat = {
        "status": "computed",
        "iso3": "MOZ",
        "count": 2,
        "left_out": 0,
        "lon": [c.x - 1.0, c.x + 1.0],
        "lat": [c.y - 1.0, c.y + 1.0],
        "rwi": [-0.5, 0.5],
        "source": "the settlement atlas, 2025-06-10",
    }
    d = run_data(store, aoi)
    d.national_rwi = lambda: nat
    d.ranks = {"status": "no_settlement", "note": "none"}  # type: ignore[attr-defined]
    got = html.unescape(lm.national_wealth(rp.Doc(), d) or "")
    assert "The site holds no settlement of the settlement atlas, so it is not placed" in got
    assert "wealth annex" not in got
    bins = [{"from": -1.0, "to": 0.0, "count": 4}, {"from": 0.0, "to": 1.0, "count": 6}]
    d.ranks = {  # type: ignore[attr-defined]
        "indicators": {"rwi": {"value": -0.2, "levels": [{"level": "country", "bins": bins}]}}
    }
    got = html.unescape(lm.national_wealth(rp.Doc(), d) or "")
    assert "follow in the wealth annex" in got and "not placed among them" not in got
    assert lm.wealth_histograms(rp.Doc(), d) is not None


def test_the_wealth_annex_reads_the_ranks_when_the_report_has_them(
    stored: tuple[LocalStore, Any],
) -> None:
    """v8's C27 and T26: the four reference sets' histograms and the table that names each set, from
    the ranks the report's run data carries; none before."""
    store, aoi = stored
    d = run_data(store, aoi)
    assert lm.wealth_histograms(rp.Doc(), d) is None and lm.wealth_table(rp.Doc(), d) is None

    def level(level: str, name: str, n: int, words: str) -> dict[str, Any]:
        bins = [
            {"from": -1.0 + i * 0.25, "to": -0.75 + i * 0.25, "count": c}
            for i, c in enumerate((3, 9, 1200, 40))
        ]
        return {
            "level": level,
            "set": f"DRE Atlas settlements in {name}",
            "n": n,
            "words": words,
            "bins": bins,
            "site_bin": 2,
        }

    d.ranks = {  # type: ignore[attr-defined]
        "settlement": {"name": "Testville"},
        "indicators": {
            "rwi": {
                "value": -0.2,
                "source": "DRE Atlas settlements, 2025-06-10",
                "levels": [
                    level("admin3", "Chigubo", 44, "above 81% of DRE Atlas settlements in Chigubo"),
                    level("country", "the country", 52425, "above 81% of them in the country"),
                ],
            }
        },
    }
    hist = html.unescape(lm.wealth_histograms(rp.Doc(), d) or "")
    assert "Testville's relative wealth index, -0.20, among the atlas settlements" in hist
    assert "data:image/png;base64," in hist
    table = html.unescape(lm.wealth_table(rp.Doc(), d) or "")
    assert "locality" in table and "country" in table and "52,425" in table
    assert "DRE Atlas settlements in Chigubo" in table


def test_every_v8_row_this_module_draws_is_named() -> None:
    """The v8 rows drawn here, by their register IDs, each a drawer of the report."""
    assert set(lm.V8) == {
        "M05",
        "M06",
        "M07",
        "M08",
        "M12",
        "M14",
        "M15",
        "M18",
        "M20",
        "P01",
        "P04",
        "P08",
        "P13",
        "C27",
        "T26",
    }
    assert all(callable(f) for f in lm.V8.values())


def test_the_new_rows_sit_in_their_sections_only_when_drawn(
    stored: tuple[LocalStore, Any], tmp_path: Path
) -> None:
    """v8's new rows go in the report's current sections where the run stores what they
    read, and leave no placeholder where it does not, since none was a v7 slot."""
    store, aoi = stored
    supply = "".join(evidence.slots(rp.Doc(), run_data(store, aoi), "supply"))
    assert "id='solar-map'" in supply
    bare = run_data(LocalStore(tmp_path), aoi)
    for section in evidence.V8_ROWS:
        got = "".join(evidence.slots(rp.Doc(), bare, section))
        for key, _, _ in evidence.V8_ROWS[section]:
            assert f"id='{key}'" not in got, key
    assert {row for rows in evidence.V8_ROWS.values() for _, _, row in rows} <= set(lm.V8)


def test_a_distributed_copy_draws_placed_businesses_as_cells(
    stored: tuple[LocalStore, Any],
) -> None:
    """In a distributed copy, a business the study places, or one found without a known
    type, is drawn as its 100 m cell, and a found business of a known type keeps its point. The
    preview draws every one as a point."""
    store, aoi = stored
    c = aoi.shape().centroid
    loads = [
        {"status": "candidate_v2", "lon": c.x, "lat": c.y, "type_name": "Mill", "rated_kw": 5.0},
        {"status": "existing_untyped", "lon": c.x + 0.002, "lat": c.y, "type_name": "Shop"},
        {"status": "existing", "lon": c.x - 0.002, "lat": c.y, "type_name": "Welder"},
    ]

    def build(distributed: bool) -> str:
        d = run_data(store, aoi, distributed=distributed)
        d.read = lambda name: {"loads": loads} if name == "block4" else None  # type: ignore[method-assign]
        return html.unescape(rp.productive(rp.Doc(), d).html())

    shown = build(False)
    assert "by 100 m cell" not in shown and "existing productive user (2)" in shown
    copy = build(True)
    assert "shown as its 100 m cell" in copy
    assert "existing productive user (1)" in copy  # the welder keeps its point
    assert "productive users found, type not known, by 100 m cell (1)" in copy
    assert "businesses the study places, by 100 m cell (1)" in copy
    assert "fewer than 3 businesses the study places in this 100 m cell" in copy


def test_a_distributed_site_map_shows_the_households_by_cell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Figure 1 in a distributed copy draws the households as their 100 m cells, in place
    of the buildings it may not draw; the preview draws the buildings."""
    from tests.api.test_report import SITE, outputs
    from tests.api.test_report import run_data as report_data

    c = SITE.centroid
    homes = [
        (
            shapely.box(c.x + i * 0.0003, c.y, c.x + i * 0.0003 + 0.0001, c.y + 0.0001),
            0.5,
            1,
            f"b{i}",
        )
        for i in range(4)
    ]
    monkeypatch.setattr(rp, "seen_of", lambda d: rp.Seen(homes, []))
    got: dict[str, Any] = {}

    def site_map(spec: dict[str, Any], *_a: Any, **_k: Any) -> str:
        got.update(spec)
        return "<svg>site</svg>"

    monkeypatch.setattr(rp.figs, "site_map", site_map)
    copy = html.unescape(
        "".join(rp.executive(rp.Doc(), report_data(outputs(), distributed=True)).body)
    )
    assert got["home_cells"] and got["buildings"] == []
    assert "The study polygon, its households by 100 m cell and the designed network." in copy
    got.clear()
    shown = html.unescape("".join(rp.executive(rp.Doc(), report_data(outputs())).body))
    assert got["home_cells"] == []
    assert "The study polygon, its buildings and the designed network." in shown


def test_both_kinds_of_business_share_one_lattice() -> None:
    """M10's squares for placed and untyped businesses are one grid's, so a placed and a
    found business in the same 100 m cell get the same square, each kind counted apart."""
    got = rp.business_cells(
        {
            "existing": [{"lon": 36.85001, "lat": -14.31001}],
            "placed": [{"lon": 36.85002, "lat": -14.31002}, {"lon": 36.86, "lat": -14.30}],
        }
    )
    kinds = sorted((k, n) for _, k, n in got)
    assert kinds == [("existing", 1), ("placed", 1), ("placed", 1)]
    shared = [g for g, k, _ in got if g.contains(shapely.Point(36.85001, -14.31001))]
    assert len(shared) == 2 and shared[0].equals(shared[1])


def test_a_failing_v8_row_never_fails_the_report(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api import report_cache as kept_cache

    store, aoi = stored

    def broken(*_a: Any, **_k: Any) -> Any:
        raise MemoryError("a band too large")

    monkeypatch.setitem(lm.V8, "P04", broken)
    with kept_cache.watching() as holes:
        supply = html.unescape("".join(evidence.slots(rp.Doc(), run_data(store, aoi), "supply")))
    assert "id='solar-map'" in supply and evidence.FAILED in supply
    assert any("solar-map" in h for h in holes)


def test_the_credit_follows_the_rows_drawn_from_the_index(
    stored: tuple[LocalStore, Any], tmp_path: Path
) -> None:
    """Once M07, P01, C27 or T26 is drawn, the report's credit note holds whatever block 3's wealth
    source is, and T26's source line carries the credit."""
    from gisele.api import rwi_credit

    store, aoi = stored
    d = run_data(store, aoi)
    assert rp.rwi_note(d) == ""  # nothing drawn from the index yet, no households reading it
    row = {
        "value": -0.2,
        "source": "DRE Atlas settlements, 2025-06-10",
        "levels": [
            {
                "level": "country",
                "set": "DRE Atlas settlements in the country",
                "n": 9,
                "words": "above 50% of them",
                "site_bin": 0,
                "bins": [{"from": -1.0, "to": 0.0, "count": 9}],
            },
        ],
    }
    d.ranks = {"settlement": {"name": "Testville"}, "indicators": {"rwi": row}}  # type: ignore[attr-defined]
    table = html.unescape(lm.wealth_table(rp.Doc(), d) or "")
    assert rwi_credit.CREDIT in table
    assert "data-credit='rwi'" in rp.rwi_note(d)


def test_a_kept_build_reads_no_band(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """P08's kilometres and P04's span are kept beside their maps, so a later build reads no
    band, and its caption is the same."""
    shared, aoi = stored
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    c = aoi.shape().centroid
    line = shapely.LineString([(c.x - 0.003, c.y), (c.x + 0.003, c.y + 0.002)])
    backbone = {"features": [{"geometry": shapely.geometry.mapping(line), "properties": {}}]}

    def with_network() -> rp.RunData:
        d = run_data(store, aoi)
        d.layer = lambda step, name: backbone if name == "backbone" else None  # type: ignore[method-assign]
        return d

    first_trees = lm.trees(rp.Doc(), with_network())
    first_solar = lm.solar(rp.Doc(), with_network())
    assert first_trees and first_solar

    def no_band(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a kept build read a band")

    monkeypatch.setattr(lm, "band", no_band)
    assert lm.trees(rp.Doc(), with_network()) == first_trees
    assert lm.solar(rp.Doc(), with_network()) == first_solar


def test_a_failed_band_read_notes_its_hole(stored: tuple[LocalStore, Any], tmp_path: Path) -> None:
    from gisele.api import report_cache as kept_cache

    shared, aoi = stored
    shutil.copytree(shared.root, tmp_path / "copy")
    store = LocalStore(tmp_path / "copy")
    for p in (tmp_path / "copy").rglob("report_maps"):
        shutil.rmtree(p)
    c = aoi.shape().centroid
    line = shapely.LineString([(c.x - 0.003, c.y), (c.x + 0.003, c.y + 0.002)])
    backbone = {"features": [{"geometry": shapely.geometry.mapping(line), "properties": {}}]}
    d = run_data(store, aoi)
    d.layer = lambda step, name: backbone if name == "backbone" else None  # type: ignore[method-assign]
    d.raw = lambda step, name: None  # every band read fails (the manifest reads through file)
    with kept_cache.watching() as holes:
        assert lm.trees(rp.Doc(), d) is None
    assert any("land_cover" in h for h in holes)


def test_print_names_business_cells_as_the_screen_does(
    stored: tuple[LocalStore, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    store, aoi = stored
    c = aoi.shape().centroid
    loads = [{"status": "existing_untyped", "lon": c.x, "lat": c.y, "type_name": "Shop"}]
    got: dict[str, Any] = {}

    def points_map(spec: dict[str, Any], kinds: Any) -> str:
        got.update(spec)
        return "<svg>points</svg>"

    monkeypatch.setattr(rp.figs, "points_map", points_map)
    d = run_data(store, aoi, distributed=True)
    d.read = lambda name: {"loads": loads} if name == "block4" else None  # type: ignore[method-assign]
    rp.productive(rp.Doc(), d)
    assert got["cell_labels"]["existing"] == "productive users found, type not known"
