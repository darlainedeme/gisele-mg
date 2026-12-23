"""Block 5 on the synthetic site."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.api.pipeline import make_site, new_pool, run_twin
from gisele.api.sitedata import SiteData
from gisele.core import canonical
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block5 import siting
from gisele.core.types import FeatureSet
from gisele.data import resource
from gisele.data.adapters import MEMO, DataContext
from tests.fixtures import synthetic
from tests.fixtures.pvgis_fake import FakeSolarApis

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
BOX = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> SiteData:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("synthetic_block5"))
    site = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="b5"))
    assert site.ok and site.aoi and site.card
    sd = SiteData(ctx.for_run(), site.aoi, site.card, new_pool())
    sd.prefetch()
    sd.get("solar")  # resolved now, under the session's fake PVGIS
    return sd


def _table(data: SiteData) -> FeatureSet:
    return run_twin(data).table  # type: ignore[no-any-return]


def _inputs(data: SiteData, **kw: object) -> siting.SitingInputs:
    div = data.get("divisions")
    args: dict[str, object] = {
        "site_id": "s",
        "aoi": data.aoi,
        "buildings": _table(data),
        "roads": data.get("roads").payload,
        "water": data.get("water").payload,
        "land_use": data.get("protected").payload,
        "landcover": data.get("landcover_search"),
        "dem": data.get("dem"),
        "solar": data.get("solar"),
        "solar_atlas": data.get("solar_atlas"),
        "divisions": div.payload if div.available else None,
    }
    args.update(kw)
    return siting.SitingInputs(**args)  # type: ignore[arg-type]


def test_plots_avoid_buildings_water_wetland_and_protected_areas(data: SiteData) -> None:
    res = siting.run_siting(_inputs(data))
    assert res.candidates, res.warnings
    assert res.root["source"].startswith("proposed plot")
    table = _table(data)
    water = data.get("water").payload
    lu = data.get("protected").payload
    protected = lu.geometry[lu.column("subtype") == "protected"]
    lc = data.get("landcover_search").payload
    for plot in res.candidates:
        box = shapely.geometry.shape(plot.polygon)
        assert not shapely.intersects(box, table.geometry).any()
        assert not shapely.intersects(box, water.geometry).any()
        assert not shapely.intersects(box, protected).any()
        # the land cover under the plot allows a PV field
        xs = np.linspace(box.bounds[0] + 1e-5, box.bounds[2] - 1e-5, 6)
        ys = np.linspace(box.bounds[1] + 1e-5, box.bounds[3] - 1e-5, 6)
        gx, gy = np.meshgrid(xs, ys)
        codes = set(lc.sample(gx.ravel(), gy.ravel()).astype(int).tolist())
        assert not codes & {50, 70, 80, 90, 95}
    # ranked by score
    assert [p.rank for p in res.candidates] == list(range(1, len(res.candidates) + 1))
    assert all(a.score <= b.score for a, b in zip(res.candidates, res.candidates[1:], strict=False))
    assert res.land_status is not None
    assert "field item" in res.land_status.tenure


def test_steep_ground_is_never_proposed(data: SiteData) -> None:
    res = siting.run_siting(_inputs(data))
    hill = shapely.Point(LON0 + 1_400 / 101_600, LAT0 + 1_400 / 110_600).buffer(0.001)
    for plot in res.candidates:
        assert plot.components["slope_pct"] < 10
        assert not shapely.geometry.shape(plot.polygon).intersects(hill)


def test_plot_for_50_kwp_is_large_enough(data: SiteData) -> None:
    p = siting.PARAMS
    need = siting.required_area(50.0, p)
    assert need == pytest.approx(50 * 8 * 1.5 + 60)
    res = siting.run_siting(_inputs(data, kwp_hint=50.0 / 1.5))
    for plot in res.candidates:
        assert plot.area_m2 >= need


def test_wind_flag_rule() -> None:
    assert siting.wind_flag(4.0, 5.5) is False
    assert siting.wind_flag(6.0, 5.5) is True
    assert siting.wind_flag(None, 5.5) is None


def test_nasa_power_series_when_pvgis_is_down(
    data: SiteData, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(fail_pvgis=True))
    solar = resource.SOLAR.fetch_point(
        data.ctx.for_run(), data.lat, data.lon, "MOZ", fallback_nasa=True
    )
    res = siting.run_siting(_inputs(data, solar=solar))
    assert res.resource is not None
    assert res.resource.source == "nasa-power"
    assert res.resource.tag.value == "proxy"
    assert res.resource.solar_source["source"] == "nasa-power"
    assert res.resource.solar_source["tag"] == "proxy"
    assert res.series["typical"].shape == (8760,)
    # one year: no P50 to P99, reported as not available, never as 0
    yr = res.resource.yield_range
    assert yr is not None and yr.status == "not_available"
    assert all(v.value is None and v.status.value == "unavailable" for v in yr.empirical.values())
    assert set(yr.empirical) == {"P50", "P90", "P95", "P99"}


def test_the_solar_p_values_beside_the_typical_year_and_their_switch(data: SiteData) -> None:
    """Block 5 reports the one-year P50 to P99 of PVGIS's 19 years beside the typical year; the
    Study options switch off (block5.solar_uncertainty) takes them away and moves no other byte of
    block 5's output but the switch's own parameter."""
    on = siting.run_siting(_inputs(data))
    off = siting.run_siting(_inputs(data, assumptions={"block5.solar_uncertainty": False}))
    assert on.resource is not None and off.resource is not None
    yr = on.resource.yield_range
    assert yr is not None and yr.status == "computed" and yr.n_years == 19
    assert yr.typical_year.value == on.resource.annual_kwh_per_kwp.value
    assert float(yr.empirical["P90"].value) <= float(yr.empirical["P50"].value)  # type: ignore[arg-type]
    assert on.parameters["solar_uncertainty"].value is True
    assert off.parameters["solar_uncertainty"].value is False
    assert off.resource.yield_range is not None and off.resource.yield_range.status == "off"
    assert not off.resource.yield_range.empirical
    for k in on.series:
        assert np.array_equal(on.series[k], off.series[k])
    a = on.model_dump(mode="json", exclude={"parameters"})
    b = off.model_dump(mode="json", exclude={"parameters"})
    a["resource"].pop("yield_range")
    b["resource"].pop("yield_range")
    assert canonical.canonical_json(a) == canonical.canonical_json(b)


def test_resource_summary_and_atlas_check(data: SiteData) -> None:
    res = siting.run_siting(_inputs(data))
    r = res.resource
    assert r is not None and r.source == "pvgis"
    # the run records which year it sized on: PVGIS's service, version and dataset, M
    assert r.tag.value == "measured"
    assert r.solar_source["source"] == "pvgis" and r.solar_source["tag"] == "measured"
    assert r.solar_source["label"].startswith("PVGIS 5.3, ")
    assert r.annual_kwh_per_kwp.value == pytest.approx(sum(r.monthly_kwh_per_kwp), rel=1e-3)
    # what filled SARAH3's holes: the fixture's year has none, and the run says so
    assert r.holes["rule"].startswith("an hour of SARAH3 with no radiation")
    assert r.holes["filled_from"] is None and r.holes["typical_year_filled_hours"] == 0
    assert r.ratio_to_atlas.value is not None
    assert res.flags["wind"].status.value == "unavailable"  # no wind mirror in the fixture
    assert res.flags["hydro"].status.value == "not_yet_computed"


def test_determinism(data: SiteData) -> None:
    a = siting.run_siting(_inputs(data))
    b = siting.run_siting(_inputs(data))
    assert canonical.canonical_json(a) == canonical.canonical_json(b)


def test_the_pick_puts_the_power_house_on_a_plot_or_a_point(data: SiteData) -> None:
    """Block 5's analysis proposes its first plot and carries every plot's land checks; the light
    pick step puts the power house on the plot the run pins (the user's, or block 7's with its
    reason), on the user's point, or on the first plot."""
    from gisele.core.block5.pick import PickInputs, pick_plot

    res = siting.run_siting(_inputs(data))
    assert len(res.candidates) >= 2
    assert res.chosen is not None and res.chosen.rank == 1
    assert res.root["source"] == "proposed plot, rank 1"
    assert all(p.land_status is not None for p in res.candidates)
    assert res.land_status == res.chosen.land_status

    def pick(**kw: object) -> object:
        args: dict[str, object] = {
            "site_id": "s",
            "candidates": res.candidates,
            "proposed_root": res.root,
            "load_centre": res.load_centre,
            **kw,
        }
        return pick_plot(PickInputs(**args))  # type: ignore[arg-type]

    first = pick()
    assert first.how == "plot_finder" and first.chosen == res.chosen  # type: ignore[attr-defined]
    assert first.root == res.root  # type: ignore[attr-defined]
    user = pick(plot_rank=2)
    two = res.candidates[1]
    assert user.how == "picked_by_user" and user.chosen == two  # type: ignore[attr-defined]
    assert user.root == {  # type: ignore[attr-defined]
        "lon": two.lon,
        "lat": two.lat,
        "source": "plot 2, picked by the user",
        "tag": "proxy",
    }
    assert user.land_status == two.land_status  # type: ignore[attr-defined]
    why = "plot 2, recommended by block 7"
    moved = pick(plot_rank=2, pinned_source=why)
    assert moved.how == "recommended_by_block7" and moved.root["source"] == why  # type: ignore[attr-defined]
    point = pick(plot_rank=2, root_point=(LON0 + 0.001, LAT0))
    assert point.how == "placed_by_user" and point.chosen is None  # type: ignore[attr-defined]
    assert point.land_status is None and "field plan" in point.note  # type: ignore[attr-defined]
    assert point.root["source"] == "moved by the user"  # type: ignore[attr-defined]
    # the power house and the load centre, where the pick puts them
    feats = point.layers["points"].as_dict()["features"]  # type: ignore[attr-defined]
    assert feats[0]["geometry"]["coordinates"] == pytest.approx([LON0 + 0.001, LAT0])
    unknown = pick(plot_rank=99)
    assert unknown.chosen == res.chosen and "not one of the plot finder's" in unknown.note  # type: ignore[attr-defined]
