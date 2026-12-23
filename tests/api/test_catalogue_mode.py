"""The catalogue mode through a run on the synthetic site.

`catalogue.mode` is a run assumption: `revised_recalibrated`, `revised_uncalibrated` or
`current_v5_0147` (v5 at 0.147, the named legacy alternative; tests/core/test_catalogue_mode.py has
the modes). A run naming v5 has the catalogue inputs every run had before, empty, so its
steps are reused from stored runs where their versions allow. A revised mode, the default
included, reaches every step that reads the catalogue (blocks 6, 7, 8, 9 and the loop), with 06's
lines as sourced defaults and the mode's opex factor, and a user's own edits still win.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gisele.api.graph_inputs import RESOLVERS
from gisele.api.runner import RunParams, catalogue_edits
from gisele.core.block8.costing import OPEX_CALIBRATION, REVISED_OPEX_CALIBRATION
from tests.fixtures.golden import LENSES, block, client_on, figures, new_site, run

REVISED = {"assumptions": {"catalogue.mode": "revised_recalibrated"}}
NO_FACTOR = {"assumptions": {"catalogue.mode": "revised_uncalibrated"}}
V5 = {"assumptions": {"catalogue.mode": "current_v5_0147"}}


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, dict[str, str]]:
    c = client_on(tmp_path_factory.mktemp("cm_data"), tmp_path_factory.mktemp("cm_home"))
    site = new_site(c)
    ids = {
        "default": run(c, site, {}),
        "revised": run(c, site, REVISED),  # the default, named
        "v5": run(c, site, V5),
        "no_factor": run(c, site, NO_FACTOR),
        "revised_edit": run(
            c,
            site,
            {"assumptions": {"catalogue.mode": "revised_recalibrated", "catalogue.pv_module": 0.2}},
        ),
    }
    return c, ids


def _status(c: TestClient, rid: str) -> dict[str, Any]:
    st: dict[str, Any] = c.get(f"/api/runs/{rid}").json()
    return st


def _line(b8: dict[str, Any], line: str) -> dict[str, Any]:
    out: dict[str, Any] = next(x for x in b8["capex_lines"] if x["line"] == line)
    return out


KEY_INPUTS = ("catalogue.all", "catalogue.block6", "catalogue.block7")


@pytest.mark.parametrize("key", KEY_INPUTS)
def test_v5_named_keeps_the_keys_from_before_the_flip(key: str) -> None:
    """The catalogue inputs of every step's key are empty for a run naming v5, as they were for
    every earlier run: a v5 step whose own version held is reused as stored."""
    assert RESOLVERS[key](SimpleNamespace(params=RunParams(**V5))) == {}, key
    assert catalogue_edits(RunParams(**V5), "block6") == {}
    assert catalogue_edits(RunParams(**V5), "block7") == {}


@pytest.mark.parametrize("key", KEY_INPUTS)
def test_a_revised_mode_enters_every_catalogue_key(key: str) -> None:
    """The default too, the mode absent or named: no default run's step is answered from a
    v5 one."""
    for params in (RunParams(), RunParams(**REVISED)):
        got = RESOLVERS[key](SimpleNamespace(params=params))
        assert got.get("catalogue.mode") == "revised_recalibrated", key
        # the revised table's version too, so a new version of 06's lines reruns what it feeds
        assert got.get("catalogue.revised_version") == "v4", key


def test_the_default_drops_its_name_and_v5_keeps_its_own() -> None:
    assert "catalogue.mode" not in RunParams(**REVISED).assumptions
    assert RunParams(**V5).assumptions == {"catalogue.mode": "current_v5_0147"}


def test_an_unknown_mode_is_refused(runs: tuple[TestClient, dict[str, str]]) -> None:
    c, _ = runs
    site = new_site(c)
    r = c.post(
        "/api/runs", json={"site_id": site, "params": {"assumptions": {"catalogue.mode": "v6"}}}
    )
    assert r.status_code == 422, r.text


def test_every_run_finishes(runs: tuple[TestClient, dict[str, str]]) -> None:
    c, ids = runs
    for name, rid in ids.items():
        st = _status(c, rid)
        assert st["run"]["status"] == "done", (name, st["run"])
        assert [b["block"] for b in st["blocks"] if b.get("status") == "failed"] == [], name


def test_an_explicit_default_is_the_default_run(runs: tuple[TestClient, dict[str, str]]) -> None:
    """Named or absent, the default mode is one run: the same run comes back, or every
    block is reused, and the figures are the default run's to the digit (the golden of
    test_demand_fixes holds the default run's own)."""
    c, ids = runs
    if ids["revised"] != ids["default"]:  # the same run id back is fine too
        st = _status(c, ids["revised"])
        assert {b.get("status") for b in st["blocks"]} <= {"cached", "skipped"}, st["blocks"]
    assert figures(c, ids["revised"]) == figures(c, ids["default"])


@pytest.mark.parametrize("lens", LENSES)
def test_revised_recalibrated_costs_the_revised_lines_at_the_re_solved_factor(
    runs: tuple[TestClient, dict[str, str]], lens: str
) -> None:
    c, ids = runs
    b8 = block(c, ids["revised"], f"block8@{lens}")
    k = b8["parameters"]["opex_calibration"]
    assert k["value"] == REVISED_OPEX_CALIBRATION and k["tag"] == "default"
    pv = _line(b8, "pv_module")["unit_cost"]
    assert pv["value"] == 0.156 and pv["tag"] == "default"
    assert "irena2026" in (pv.get("note") or "") + " ".join(pv.get("sources") or [])
    snap = {x["id"]: x for x in b8["catalogue"]}
    assert snap["meter_1ph"]["central"] == pytest.approx(67.5623)
    # the v5 run keeps v5's lines and factor
    d8 = block(c, ids["v5"], f"block8@{lens}")
    assert d8["parameters"]["opex_calibration"]["value"] == OPEX_CALIBRATION
    assert _line(d8, "pv_module")["unit_cost"]["value"] == 0.25
    # cheaper lines, less capex
    assert b8["capex"]["total"]["value"] < d8["capex"]["total"]["value"]


@pytest.mark.parametrize("lens", LENSES)
def test_revised_uncalibrated_has_no_factor(
    runs: tuple[TestClient, dict[str, str]], lens: str
) -> None:
    c, ids = runs
    k = block(c, ids["no_factor"], f"block8@{lens}")["parameters"]["opex_calibration"]
    assert k["value"] == 1.0 and k["tag"] == "default"


@pytest.mark.parametrize("lens", LENSES)
def test_block6_sizes_on_the_revised_prices(
    runs: tuple[TestClient, dict[str, str]], lens: str
) -> None:
    """Block 6 reads the catalogue (the PV, battery and inverter prices it sizes on): a
    revised mode sizes on 06's prices as defaults, never on the v5 run's sizing."""
    c, ids = runs
    st = {b["block"]: b.get("status") for b in _status(c, ids["revised"])["blocks"]}
    assert st[f"block6@{lens}"] == "done"
    inv = block(c, ids["revised"], f"block6@{lens}")["unit_costs"]["battery_inverter_usd_kw"]
    assert inv["value"] == pytest.approx(220.0154) and inv["tag"] == "default"
    d = block(c, ids["v5"], f"block6@{lens}")["unit_costs"]["battery_inverter_usd_kw"]
    assert d["value"] == 300.0


@pytest.mark.parametrize("lens", LENSES)
def test_block9_staffs_its_operating_models_as_block8_does(
    runs: tuple[TestClient, dict[str, str]], lens: str
) -> None:
    """Block 9 swaps operating models like for like (its staffing is block 8's table,
    rates, scaling and factor): in every mode the lens's own model costs the staff that
    block 8 costs in year 1."""
    c, ids = runs
    for name in ("default", "v5", "no_factor"):
        b8 = block(c, ids[name], f"block8@{lens}")
        model = b8["parameters"]["operating_model"]["value"]
        staff8 = sum(
            o["by_year"][0]
            for o in b8["opex_lines"]
            if o["line"] in ("staff_technician", "staff_sales", "staff_guard", "staff_manager")
        )
        om = {m["model"]: m for m in block(c, ids[name], f"block9@{lens}")["operating_models"]}
        # each staff line and the total rounded to the cent apart
        assert om[model]["staff_usd_year1"] == pytest.approx(staff8, rel=1e-5, abs=0.05), name


@pytest.mark.parametrize("lens", LENSES)
def test_a_users_edit_wins_over_a_revised_line(
    runs: tuple[TestClient, dict[str, str]], lens: str
) -> None:
    c, ids = runs
    pv = _line(block(c, ids["revised_edit"], f"block8@{lens}"), "pv_module")["unit_cost"]
    assert pv["value"] == 0.2 and pv["tag"] == "user"


@pytest.mark.parametrize("lens", LENSES)
def test_the_revised_run_moves_the_subsidy_down(
    runs: tuple[TestClient, dict[str, str]], lens: str
) -> None:
    """06's lines cut capex, and with the factor re-solved the subsidy per connection at the
    affordable tariff falls."""
    c, ids = runs
    got = figures(c, ids["revised"])[f"{lens}.at_affordable"]
    want = figures(c, ids["v5"])[f"{lens}.at_affordable"]
    assert got["tariff_usd_kwh"] == want["tariff_usd_kwh"]  # the demand side is unchanged
    assert got["capex_usd"] < want["capex_usd"]
    assert got["subsidy_pv_per_connection_usd"] < want["subsidy_pv_per_connection_usd"]


def test_the_assumptions_listing_shows_the_mode_and_the_revised_values(
    runs: tuple[TestClient, dict[str, str]],
) -> None:
    """The Assumptions listing tells the truth about a revised run: a `catalogue.mode`
    row with its three choices, and 06's lines at their values as defaults."""
    c, ids = runs
    for name, mode in (("default", "revised_recalibrated"), ("v5", "current_v5_0147")):
        r = c.get(f"/api/runs/{ids[name]}/assumptions")
        assert r.status_code == 200, r.text[:300]
        rows = {x["key"]: x for x in r.json()["rows"]}
        m = rows["catalogue.mode"]
        assert m["value"] == mode and m["default"] == "revised_recalibrated"
        assert m["edited"] == (name == "v5")
        assert {x["value"] for x in m["choices"]} == {
            "current_v5_0147",
            "revised_recalibrated",
            "revised_uncalibrated",
        }
    rows = {x["key"]: x for x in c.get(f"/api/runs/{ids['default']}/assumptions").json()["rows"]}
    pv = rows["catalogue.pv_module"]
    assert pv["value"] == 0.156 and pv["tag"] == "default" and not pv["edited"]


def test_block6_keys_on_the_rows_it_reads_with_the_wind_reading_on() -> None:
    """Those edits enter block 6's key whatever the switch, as the graph declares them; a run with
    no catalogue edit keys as before, so no default key moves."""
    from gisele.core import graph

    edits = {
        "catalogue.wind_small": 4000.0,
        "catalogue.life_cable": 25.0,
        "catalogue.om_network": 3.0,
        "catalogue.minigrid_mv_line_11kv": 20000.0,
        "catalogue.lv_abc_4x95": 9.0,
        "catalogue.pole_wood_9m": 100.0,
        "catalogue.transformer": 60.0,
    }
    # whatever the switch: the graph declares one set of readers (test_graph_declared), and
    # a run with no catalogue edit keys as before
    assert set(edits) <= set(catalogue_edits(RunParams(assumptions=edits), "block6"))
    on = {**edits, "block5.wind_option": True}
    assert set(edits) <= set(catalogue_edits(RunParams(assumptions=on), "block6"))
    assert catalogue_edits(RunParams(), "block6") == catalogue_edits(
        RunParams(assumptions={"block5.wind_option": True}), "block6"
    )
    # a changed wind price is a new block 6 key
    wind = {"block5.wind_option": True}
    a = catalogue_edits(RunParams(assumptions=wind), "block6")
    b = catalogue_edits(RunParams(assumptions={**wind, "catalogue.wind_small": 4000.0}), "block6")
    assert a != b
    # a tie row the settings name enters the key too
    named = {**wind, "block6.wind_tie_mv_row": "minigrid_mv_line_33kv"}
    edited = {**named, "catalogue.minigrid_mv_line_33kv": 1.0}
    got = catalogue_edits(RunParams(assumptions=edited), "block6")
    assert "catalogue.minigrid_mv_line_33kv" in got
    # and the graph says block 6 reads them
    for key in edits:
        assert "block6" in graph.readers(key), key
