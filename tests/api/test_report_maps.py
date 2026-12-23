"""The report's maps for the screen: each printed map carries what it draws, the screen draws it
again to pan and zoom with MapLibre GL laid into the page, and print never sees either. Whatever the
copy, the screen's map shows the households only in 100 m cells, the facilities and businesses by
building, and no service drop."""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any

import pytest
import shapely

from gisele.api import report as rp
from gisele.api import report_figs as figs
from gisele.api import report_interactive as ri
from gisele.api import report_maps as maps
from tests.api import test_report as tr
from tests.fixtures.pdf import needs_pdf


def homestead_run(distributed: bool) -> rp.RunData:
    """The web test's buildings with block 7's drops and a line (test_report's network
    test), and a power house."""

    def point(i: int) -> dict[str, Any]:
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [tr.LON0, tr.LAT0]},
            "properties": {"id": f"b{i}"},
        }

    layers = {
        ("block7@planner", "drops"): [point(1), point(9), point(13)],
        ("block7@planner", "not_connected"): [point(6)],
        ("block7@planner", "backbone"): [
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[tr.LON0, tr.LAT0], [tr.LON0 + 1e-3, tr.LAT0]],
                },
                "properties": {"conductor": "ABC 4x16", "feeder": 0},
            }
        ],
        ("block7@planner", "power_house"): [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [tr.LON0 + 5e-4, tr.LAT0 + 5e-4]},
                "properties": {},
            }
        ],
    }
    outs = {
        **tr.homestead_outputs(),
        "block7@planner": {
            "status": "computed",
            "lengths": {"cable_total_m": {"value": 111.0}},
            "feeders": [
                {
                    "feeder": 0,
                    "customers": 3.0,
                    "length_m": 111.0,
                    "coincident_peak_kw": 2.46,
                    "voltage_drop_horizon": 0.0312,
                    "losses_peak_kw": 0.041,
                }
            ],
        },
    }
    return tr.run_data(
        outs,
        layer=lambda step, name: (
            {"type": "FeatureCollection", "features": layers[(step, name)]}
            if (step, name) in layers
            else None
        ),
        cache={"buildings": tr.homestead_buildings()},
        distributed=distributed,
    )


def specs_of(page: str) -> list[dict[str, Any]]:
    return [json.loads(html.unescape(m)) for m in re.findall(r" data-map='([^']*)'", page)]


@pytest.mark.parametrize("distributed", [False, True])
def test_every_map_carries_its_layers_and_no_single_home(distributed: bool) -> None:
    _, page = rp.build(homestead_run(distributed))
    specs = specs_of(page)
    # the site map, the district map, the buildings map, the productive users' map (the
    # test's loads have no place, so the polygon alone), the network map, public
    # facilities and the saved power-house site plan.
    assert len(specs) == 7 == page.count('<img alt="" src="data:image/png')
    blds = {str(b["id"]): b for b in tr.homestead_buildings()}
    facilities = {"b9", "b11", "b13"}  # the shop, the school's store, the school
    homes = [b["geom"] for i, b in blds.items() if i not in facilities]
    drawn: list[Any] = []
    for sp in specs:
        assert sp["bounds"] and sp["attribution"]
        for layer in sp["layers"]:
            assert layer["data"], layer["label"]
            if layer["kind"] == "fill":
                drawn += [shapely.Polygon(p[0], p[1:]) for p in layer["data"]]
            if layer["kind"] == "point":
                drawn += [shapely.Point(p) for p in layer["data"]]
            if layer.get("tips") is not None:
                assert len(layer["tips"]) == len(layer["data"])
            # no service drop: each ends at its building, a home's among them
            assert not (layer["kind"] == "line" and "drop" in layer["label"])
    # no home's footprint is drawn as a building, whatever the copy
    for g in drawn:
        assert not any(g.equals_exact(h, 1e-6) for h in homes)
    # the facilities and the business are, each once on each map that shows them
    fills = [
        (layer["label"], tip)
        for sp in specs
        for layer in sp["layers"]
        if layer["kind"] == "fill"
        for tip in layer.get("tips") or []
    ]
    assert ("an institution (a public building)", "School (P)") in fills
    assert (figs.PRODUCTIVE, "Shop (P)") in fills
    # the network map: the shop has a drop, and its words say so
    assert (figs.CONNECTED, f"Shop (P): {figs.CONNECTED} (D)") in fills
    # every map with households says how they are drawn
    for sp in specs:
        if any(layer["kind"] == "cells" for layer in sp["layers"]):
            assert sp["note"] == rp.report_template.reader_words(rp.CELLS_NOTE)


def test_the_screens_cells_are_the_printed_cells() -> None:
    """The buildings map's cells, squared on the screen from their grid as the browser does,
    are the distributed printed map's to the last digit, with its colours, and each says the
    households in it and their mean chance of connecting."""
    d = homestead_run(True)
    _, page = rp.build(d)
    community = next(
        sp
        for sp in specs_of(page)
        if any(layer["label"].startswith(figs.HOUSEHOLD) for layer in sp["layers"])
    )
    cells = next(layer for layer in community["layers"] if layer["kind"] == "cells")
    x0, y0, dx, dy = cells["grid"]
    screen = [
        (x0 + i * dx, y0 + j * dy, x0 + (i + 1) * dx, y0 + (j + 1) * dy) for i, j in cells["data"]
    ]
    seen = rp.seen_of(d)
    printed = rp.home_cells([(g, p) for g, p, _, _ in seen.homes])
    assert screen == [tuple(g.bounds) for g, _ in printed]
    assert cells["colors"] == [figs.ramp(p) for _, p in printed]
    assert cells["ramp"] == [figs.ramp(0), figs.ramp(1)]
    # on the fixed lattice b6 (two households) has a cell to itself, and b1 and b4 share the next
    # one (homestead_outputs): 0.60, and (0.80 + 0.30) / 2
    assert sorted(cells["tips"]) == [
        "1 building, 2 households (P); mean chance of connecting 0.60 (D)",
        "2 buildings, 2 households (P); mean chance of connecting 0.55 (D)",
    ]


def test_the_network_cells_say_who_is_connected() -> None:
    _, page = rp.build(homestead_run(False))
    net = next(sp for sp in specs_of(page) if any("LV " in x["label"] for x in sp["layers"]))
    cells = next(layer for layer in net["layers"] if layer["kind"] == "cells")
    # b6's two alone and beyond reach; b1 connected and b4 not connecting at the offer
    assert sorted(cells["tips"]) == [
        "1 building, 2 households (P): 0 connected, 0 not connecting at the offer, "
        "2 beyond reach or over the connection cost cap (D)",
        "2 buildings, 2 households (P): 1 connected, 1 not connecting at the offer, "
        "0 beyond reach or over the connection cost cap (D)",
    ]
    assert sorted(cells["colors"]) == sorted([figs.ramp(0.5), figs.ramp(0.0)])
    labels = [layer["label"] for layer in net["layers"]]
    assert "LV ABC 4x16 mm²" in labels and "the power house" in labels
    # a click on a line names its feeder with block 7's row for it
    lv = next(layer for layer in net["layers"] if layer["label"] == "LV ABC 4x16 mm²")
    assert lv["tips"] == [
        "Feeder 1, this span LV ABC 4x16 mm² (D): 111 m of line, 3 customers, peak 2.5 kW, "
        "voltage drop 3.1% at the design horizon, losses 0.04 kW at the P50 peak (D)"
    ]
    # feeders numbered within each cluster share numbers, so a line names its feeder only
    assert rp.feeder_words(0, {}, "ABC 4x16") == "Feeder 1, this span LV ABC 4x16 mm² (D)"


@needs_pdf
def test_print_and_the_zip_drop_the_maps_layers(monkeypatch: pytest.MonkeyPatch) -> None:
    import weasyprint

    _, page = rp.build(homestead_run(True))
    assert " data-map='" in page
    got: list[str] = []

    class Printer:
        def __init__(self, string: str) -> None:
            got.append(string)

        def write_pdf(self) -> bytes:
            return b"%PDF"

    monkeypatch.setattr(weasyprint, "HTML", Printer)
    rp.render_pdf(page)
    assert "data-map" not in got[0] and "data-csv" not in got[0]
    # the zip's copy has no overlay to draw a map with: its page is the page it was
    assert "data-map" not in rp.MAP_ATTR.sub("", page)
    assert rp.MAP_ATTR.sub("", page).count("<figure") == page.count("<figure")


def test_maplibre_is_the_vendored_version_laid_in_only_with_a_map() -> None:
    readme = (ri.VENDOR / "README.md").read_text()
    assert f"MapLibre GL JS {ri.MAPLIBRE_VERSION}, vendored" in readme
    for name in ("maplibre-gl.js", "maplibre-gl.css"):
        digest = hashlib.sha256((ri.VENDOR / name).read_bytes()).hexdigest()
        assert digest[:16] in readme, name
    assert "3-Clause BSD" in (ri.VENDOR / "maplibre-gl.js").read_text()[:200]
    assert (
        "Redistribution and use in source and binary forms"
        in (ri.VENDOR / "LICENSE.txt").read_text()
    )
    assert "MapLibre GL JS" in (Path(__file__).resolve().parents[2] / "NOTICE").read_text()
    css, js = ri.maplibre()
    assert "sourceMappingURL" not in js and "</script" not in js and "</style" not in css
    assert "</script" not in ri.MAP_SCRIPT and "<figure" not in ri.MAP_SCRIPT
    for text in (ri.MAP_STYLE, ri.MAP_SCRIPT):
        assert not re.search(r"https?:|//cdn|@import|url\(|fetch\(|XMLHttpRequest", text)
    plain = ri.interactive("<html><head></head><body><p>x</p></body></html>")
    assert "maplibregl" not in plain
    with_map = ri.interactive(MAP_PAGE)
    assert with_map.count(js) == 1 and with_map.count(css) == 1
    assert with_map.index(ri.MARK) < with_map.index(js) < with_map.index(ri.MAP_SCRIPT)


def map_page() -> str:
    """A printed page with one map: the households' cells in two squares, the school, a line
    and the power house, in the report's own markup."""
    lon, lat = tr.LON0, tr.LAT0
    seen = rp.Seen(
        homes=[
            (shapely.box(lon, lat, lon + 1e-4, lat + 1e-4), 0.8, 3, "b1"),
            (shapely.box(lon + 2e-4, lat, lon + 3e-4, lat + 1e-4), 0.4, 1, "b2"),
            (shapely.box(lon + 2.5e-3, lat + 1e-3, lon + 2.6e-3, lat + 1.1e-3), 0.1, 2, "b3"),
        ],
        facilities=[
            (
                figs.INSTITUTION,
                shapely.box(lon + 1.5e-3, lat + 2e-3, lon + 2e-3, lat + 2.5e-3),
                "school",
                "b4",
            )
        ],
    )

    def by_chance(ks: list[int]) -> tuple[str, str]:
        p = sum(seen.homes[k][1] for k in ks) / len(ks)
        hh = sum(seen.homes[k][2] for k in ks)
        return figs.ramp(p), f"{rp.homes_words(len(ks), hh)}; mean chance {p:.2f} (D)"

    site = shapely.box(lon - 5e-4, lat - 5e-4, lon + 3e-3, lat + 3e-3)
    spec = maps.spec(
        figs.pad_bounds(site.bounds),
        [
            *rp.base_layers(site, [shapely.LineString([(lon, lat - 3e-4), (lon + 3e-3, lat)])], []),
            rp.cell_layer(
                seen, "households, in 100 m cells", by_chance, ramp=("#cdb08a", "#0072b2")
            ),
            *rp.facility_layers(seen),
            maps.points(
                "power house", figs.C_RED, [(lon + 2.5e-3, lat + 2.5e-3)], ["Power house (D)"]
            ),
        ],
        "test attribution",
        rp.CELLS_NOTE,
    )
    doc = rp.Doc()
    # the printed image: a pixel drawn at the printed map's size, in the page itself
    img = (
        "<img alt='' width='400' height='280' src='data:image/gif;base64,"
        "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'/>"
    )
    fig = doc.figure(img, "A map.", "test", map_spec=spec)
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>t</title></head>"
        f"<body data-run='r_x'><section id='summary' class='section pb'><h2>1. Map</h2>{fig}"
        "</section></body></html>"
    )


MAP_PAGE = map_page()


def test_a_distributed_report_frames_its_maps_on_lattice_cells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got: list[Any] = []
    for name in ("buildings_map", "network_map"):
        real = getattr(rp.figs, name)

        def spy(d: dict[str, Any], *a: Any, _real: Any = real) -> Any:
            got.append(d.get("focus"))
            return _real(d, *a)

        monkeypatch.setattr(rp.figs, name, spy)
    d = homestead_run(True)
    _, page = rp.build(d)
    focus = d.focus()
    assert focus is not None
    grid = rp.cell_grid([(b["geom"].centroid.x, b["geom"].centroid.y) for b in d.buildings()])
    assert grid is not None
    (x0, y0, dx, dy), _cells = grid
    # every edge of the frame is a lattice line
    for v, o, step in (
        (focus[0], x0, dx),
        (focus[2], x0, dx),
        (focus[1], y0, dy),
        (focus[3], y0, dy),
    ):
        assert (v - o) / step == pytest.approx(round((v - o) / step), abs=1e-9)
    # the printed maps and the screen's maps use that frame
    assert got == [focus, focus]
    framed = [
        sp["bounds"]
        for sp in specs_of(page)
        if any(layer["kind"] == "cells" for layer in sp["layers"])
    ]
    padded = [round(v, 6) for v in rp.figs.pad_bounds(focus)]
    # the buildings and network maps; the site overview frames the polygon, as before
    assert framed.count(padded) == 2
    site = [round(v, 6) for v in rp.figs.pad_bounds(d.polygon().bounds)]
    assert all(b in (padded, site) for b in framed)
