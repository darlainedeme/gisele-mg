from __future__ import annotations

import copy
import inspect
from typing import Any

from gisele.api import grid_route, runner
from gisele.api import portfolio as pf
from gisele.api import report as rp
from tests.api.test_batch import OUTPUTS, SITE, _view
from tests.api.test_report import outputs, run_data

FLAG = (
    "Predicted grid (gridfinder, an estimate) is 0.9 km away, against 39.5 km on the mapped "
    "line; the reading against it is mini-grid. In Mozambique the mapped layers miss most of "
    "EDM's 33 kV network, and EDM lines have been confirmed near several towns where gridfinder "
    "draws one, so check on the ground before relying on the headline distance."
)
NEW_COLUMNS = (
    "grid_distance_km",
    "grid_reading",
    "gridfinder_distance_km",
    "gridfinder_reading",
    "gridfinder_closer",
)


def _row(reading: str) -> dict[str, Any]:
    return {
        "grid_distance_km": 39.5,
        "grid_reading": "mini-grid",
        "gridfinder_distance_km": 0.9,
        "gridfinder_reading": reading,
        "gridfinder_closer": True,
    }


def test_the_batch_table_carries_both_readings_on_both_lenses() -> None:
    for c in NEW_COLUMNS:
        assert c in pf.LENS_COLUMNS, c
    outs = copy.deepcopy(OUTPUTS)
    outs["block9@planner"]["portfolio_row"].update(_row("mini-grid"))
    outs["block9@investor"] = {"portfolio_row": _row("too close to call")}
    log = {"status": "done", "run_id": "r_1", "runs": ["r_1"]}
    r = pf.row(SITE, log, _view(250.0), outs.get, None)
    assert r["gridfinder_reading@planner"] == "mini-grid"
    assert r["gridfinder_reading@investor"] == "too close to call"
    assert r["grid_reading@investor"] == "mini-grid" and r["grid_distance_km@planner"] == 39.5
    assert r["gridfinder_distance_km@investor"] == 0.9 and r["gridfinder_closer@planner"] is True
    # today's columns keep their values
    assert r["winner@planner"] == "minigrid" and r["grid_per_connection_usd@planner"] == 4000
    header = next(
        line
        for line in pf.to_csv([r], pf.threshold_default("MOZ")).splitlines()
        if not line.startswith("#")
    ).split(",")
    for lens in pf.LENSES:
        for c in NEW_COLUMNS:
            assert f"{c}@{lens}" in header
    # a run before the build has none of them: empty, never a guess
    old = pf.row(SITE, log, _view(250.0), OUTPUTS.get, None)
    assert old["gridfinder_reading@planner"] is None and old["grid_reading@planner"] is None


def test_gridfinder_is_named_an_estimate_in_the_runs_labels() -> None:
    label = grid_route.LABELS["gridfinder"]
    assert "estimate" in label and "sensitivity" not in label
    src = inspect.getsource(runner.block9_inputs)
    assert "gridfinder predicted MV line (sensitivity)" not in src
    assert "gridfinder predicted MV line (estimate)" in src
    # the flag's text reaches block 9 from its resolved parameter
    assert "grid_predicted_flag_text" in src and "predicted_flag_text=" in src
    # the country's note by the site's country, and the per-site additions
    assert "grid_predicted_flag_country_notes" in src and "predicted_flag_country_note=" in src
    for name in ("grid_predicted_flag_lit_text", "grid_settlement_lit_year", "grid_site_note"):
        assert name in src, name


def _layers() -> list[dict[str, Any]]:
    band = [0.71, 2.07]
    return [
        {
            "key": "current",
            "layer": "mapped",
            "name": "OpenStreetMap",
            "status": "observed",
            "label": "OpenStreetMap mapped line (observed)",
            "km": 39.5,
            "route_km": 48.0,
            "priced_km": 50.3,
            "priced_by": "route along the roads",
            "grid_per_connection_usd": 41234.0,
            "grid_wins": False,
            "breakeven_route_km": 1.44,
            "breakeven_band_route_km": band,
            "breakeven_km": 1.13,
            "breakeven_band_km": [0.56, 1.63],
            "reading": "mini-grid",
        },
        {
            "key": "gridfinder",
            "layer": "predicted",
            "name": "gridfinder",
            "status": "estimate",
            "label": "gridfinder predicted line (estimate)",
            "km": 0.9,
            "route_km": 2.5,
            "priced_km": 2.7,
            "priced_by": "route along the roads",
            "grid_per_connection_usd": 3100.0,
            "grid_wins": False,
            "breakeven_route_km": 1.44,
            "breakeven_band_route_km": band,
            "breakeven_km": 0.48,
            "breakeven_band_km": [0.24, 0.69],
            "reading": "mini-grid",
        },
    ]


def test_the_report_carries_both_readings_and_the_flag() -> None:
    assert (
        rp.grid_distance_label({"key": "gridfinder"}) == "Predicted MV line (gridfinder, estimate)"
    )
    outs = outputs()
    distances = [{"key": "current", "km": 39.5}, {"key": "gridfinder", "km": 0.9}]
    outs["block9@planner"]["grid_comparison"] = {
        "chart": {
            "distance_km": [0, 50],
            "grid_per_connection_usd": [0, 50000],
            "markers": distances,
            "minigrid_per_connection_usd": 2000,
        },
        "distances": distances,
        "verdict": "At 39.5 km from the mapped line, the mini-grid wins.",
        "layers": _layers(),
        "predicted_flag": {
            "gridfinder_km": 0.9,
            "mapped_km": 39.5,
            "reading": "mini-grid",
            "text": FLAG,
        },
    }
    sec = rp.grid_offgrid(rp.Doc(), run_data(outs))
    assert FLAG in sec.lead
    body = "".join(sec.body)
    assert "OpenStreetMap (observed)" in body and "gridfinder (estimate)" in body
    assert body.count("mini-grid") >= 2
    assert "0.7 to 2.1 km of route" in body  # the band in km of route, beside each reading
    # a run before the build: no flag, no layer rows, the distances as today
    outs["block9@planner"]["grid_comparison"].pop("layers")
    outs["block9@planner"]["grid_comparison"].pop("predicted_flag")
    sec = rp.grid_offgrid(rp.Doc(), run_data(outs))
    assert "Predicted grid (gridfinder" not in sec.lead
    assert "Predicted MV line (gridfinder, estimate)" in "".join(sec.body)


def test_the_grid_routes_version_moves_with_its_label() -> None:
    from gisele.core.block9 import route as rt

    assert rt.GRID_ROUTE_VERSION == "grid_route/4"
