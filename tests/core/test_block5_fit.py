"""The plot-PV loop: block 6's PV back into block 5.

Block 5 sizes the plot for a first guess; on the loop's pass block 6's PV is its hint. No
plot of the full size within the search takes the largest the suitable ground holds and
says how much land is short; no suitable cell at all takes the wider search (1 km, a
placeholder); nothing found there roots at the load centre and says so. Without the switch,
or without the hint, block 5 computes as before."""

from __future__ import annotations

import pytest
import shapely

from gisele.api.sitedata import SiteData
from gisele.core.block5 import fit, siting
from gisele.core.features import Feature
from gisele.core.geometry import WGS84, project
from tests.core.test_block5 import _inputs, data  # noqa: F401  (the module's fixture)

ON = {"block5.plot_fit_loop": True}


def _wide(data: SiteData, **kw: object) -> siting.SitingInputs:  # noqa: F811
    """The loop pass's inputs: the wider layers in place of block 5's own."""
    args: dict[str, object] = {
        "roads": data.get("roads_wide").payload,
        "water": data.get("water_wide").payload,
        "land_use": data.get("protected_wide").payload,
        "landcover": data.get("landcover_wide"),
        "dem": data.get("dem_wide"),
        "roads_access": data.get("roads_access_wide").payload,
    }
    args.update(kw)
    return _inputs(data, **args)


def _ring(data: SiteData, metres: float) -> Feature:  # noqa: F811
    """A no-go area over the site and `metres` around it."""
    crs = data.aoi.crs
    ring = project(project(data.aoi.shape(), WGS84, crs).buffer(metres), crs, WGS84)
    return Feature(
        id="no-go",
        kind="land_class",
        geometry=shapely.geometry.mapping(ring),
        properties={"land_class": "no_go_pv"},
    )


def test_without_the_hint_or_the_switch_block_5_is_as_before(data: SiteData) -> None:  # noqa: F811
    base = siting.run_siting(_inputs(data))
    assert base.fit is None and base.candidates
    on = siting.run_siting(_inputs(data, assumptions=ON))
    off = siting.run_siting(_inputs(data, assumptions={"block5.plot_fit_loop": False}))
    hint_off = siting.run_siting(
        _inputs(data, kwp_hint=1.0, assumptions={"block5.plot_fit_loop": False})
    )
    for other in (on, off, hint_off):
        assert other.fit is None
        assert other.candidates == base.candidates
        assert other.root == base.root and other.grid == base.grid
    # on by default; a run without the hint computes the same with it on or off
    assert base.parameters["plot_fit_loop"].value is True
    assert base.parameters["wide_search_m"].value == 1000.0


def test_a_hint_the_ground_holds_sizes_the_plot_for_it(data: SiteData) -> None:  # noqa: F811
    base = siting.run_siting(_inputs(data))
    kwp = float(base.kwp_first_guess.value) * 1.5 + 5.0  # type: ignore[arg-type]
    res = siting.run_siting(
        _wide(data, kwp_hint=kwp, assumptions=ON, hint_from={"lens": "planner"})
    )
    assert res.fit is not None and res.fit.step == "fits"
    need = kwp * 8.0 * 1.5 + 60.0
    assert res.fit.need_m2 == pytest.approx(need, abs=0.1)
    assert res.chosen is not None and res.chosen.area_m2 >= need
    assert all(pl.area_m2 >= need for pl in res.candidates)
    assert res.fit.short_m2 is None and res.fit.search_m == 500.0
    assert res.fit.kwp_hint == res.fit.kwp_sized == round(kwp, 1)
    assert "on the planner lens" in res.fit.text and "holds the field" in res.fit.text
    assert "first guess" not in res.fit.text


def test_too_large_a_field_takes_the_largest_plot_and_says_the_shortfall(
    data: SiteData,  # noqa: F811
) -> None:
    res = siting.run_siting(_wide(data, kwp_hint=200_000.0, assumptions=ON))
    assert res.fit is not None and res.fit.step == "largest"
    assert res.chosen is not None
    need = 200_000.0 * 8.0 * 1.5 + 60.0
    assert res.fit.plot_m2 == res.chosen.area_m2 < need
    assert res.fit.short_m2 == pytest.approx(need - res.chosen.area_m2, abs=0.1)
    assert f"{res.chosen.area_m2:,.0f} m2" in res.fit.text and "short" in res.fit.text
    # the largest: one cell more on the side fits nowhere on the suitable ground
    side = shapely.geometry.shape(res.chosen.polygon)
    assert res.chosen.width_m > 0 and side.is_valid
    bigger = siting.find_plots(
        _wide(data, kwp_hint=200_000.0),
        siting.resolve(siting.PARAMS, ON, "block5"),
        (res.chosen.width_m + 12.0) * (res.chosen.height_m + 12.0),
    )
    assert not bigger["candidates"]
    assert res.root["source"] == "proposed plot, rank 1"


def test_no_suitable_cell_within_500_m_takes_the_wider_search(data: SiteData) -> None:  # noqa: F811
    feats = (_ring(data, 520.0),)
    near = siting.run_siting(
        _wide(data, kwp_hint=5.0, features=feats, assumptions={"block5.plot_fit_loop": False})
    )
    assert near.chosen is None  # switch off: no plot, as before
    res = siting.run_siting(_wide(data, kwp_hint=5.0, assumptions=ON, features=feats))
    assert res.fit is not None and res.fit.step in ("wider", "wider_largest")
    assert res.fit.search_m == 1000.0
    assert res.chosen is not None
    crs = data.aoi.crs
    aoi_m = project(data.aoi.shape(), WGS84, crs)
    box = project(shapely.geometry.shape(res.chosen.polygon), WGS84, crs)
    assert box.distance(aoi_m) > 500.0 and aoi_m.buffer(1000.0).contains(box.centroid)
    assert "wider search, 1,000 m" in res.fit.text


def test_nothing_suitable_roots_at_the_load_centre_and_names_the_exclusion(
    data: SiteData,  # noqa: F811
) -> None:
    res = siting.run_siting(
        _wide(data, kwp_hint=5.0, assumptions={**ON, "block5.max_slope_pct": 0.0})
    )
    assert res.fit is not None and res.fit.step == "none"
    assert res.chosen is None and res.root["source"].startswith("load centre")
    assert res.fit.main_exclusion == "slope" and res.fit.search_m == 1000.0
    assert "No land for the PV field was found within 1,000 m" in res.fit.text
    assert "Field plan has a row to find a plot" in res.fit.text
    # block 6's 5 kWp is below block 5's own first guess with its margin, which sizes the
    # plot; the record names both (Eastfield in the probe, 9.1 against 15.0 kWp)
    sized = res.fit.kwp_sized
    guess = float(res.kwp_first_guess.value)  # type: ignore[arg-type]
    assert res.fit.kwp_hint == 5.0 and sized == pytest.approx(guess * 1.5, abs=0.1) and sized > 5
    assert res.fit.need_m2 == pytest.approx(sized * 12.0 + 60.0, abs=1.0)
    assert (
        f"{sized:,.1f} kWp (block 5's first guess with its margin, above the 5.0 kWp block 6 "
        "sized)" in res.fit.text
    )


PARAMS = {"m2_per_kwp": {"value": 8.0}, "spacing_factor": {"value": 1.5}, "powerhouse_m2": 60.0}


def test_the_check_tests_the_larger_lens() -> None:
    # Newgate's planner and investor PV against its 984 m2 plot (plot note s3, gap B)
    c = fit.check(PARAMS, 984.0, {"planner": 86.4, "investor": 76.1})
    assert not c.fits and c.lens == "planner" and c.need_m2 == pytest.approx(1096.8)
    assert fit.check(PARAMS, 984.0, {"planner": 76.1, "investor": None}).fits
    # no plot: never fits; no PV on either lens: nothing to fit
    assert not fit.check(PARAMS, None, {"planner": 4.6}).fits
    assert fit.check(PARAMS, None, {"planner": None, "investor": None}).fits
    # a tie keeps the first lens
    assert fit.check(PARAMS, 10.0, {"planner": 5.0, "investor": 5.0}).lens == "planner"
