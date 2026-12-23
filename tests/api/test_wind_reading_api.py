"""Tests of wind reading api."""

from __future__ import annotations

import io
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
import shapely

from gisele.api import graph_inputs, runner
from gisele.api.pipeline import make_site, new_pool
from gisele.api.runner import Orchestrator, RunParams, RunState
from gisele.api.sitedata import WIND_LAYERS
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.types import Artefact, Mode, Provenance, Status, Tag
from gisele.data import resource
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from tests.fixtures import synthetic
from tests.fixtures.sources import SOURCES_OFF

BOX = shapely.box(
    synthetic.LON0 - 0.012, synthetic.LAT0 - 0.012, synthetic.LON0 + 0.012, synthetic.LAT0 + 0.012
)
# the other sources named off, so ON is the wind reading alone and OFF a run without any of them
OFF = RunParams(assumptions=dict(SOURCES_OFF))
ON = {**SOURCES_OFF, "block5.wind_option": True}
CELL = 0.0025


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("synthetic_wind"))
    made = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="wind"))
    assert made.ok and made.aoi and made.card
    return SimpleNamespace(ctx=ctx, aoi=made.aoi, card=made.card)


def _cells(ctx: Any, bounds: tuple[float, float, float, float], iso3: str | None) -> Any:
    """The atlas over the window: 2.24 m/s at 10 m and 3.64 at 50 m."""
    lons = np.arange(np.floor(bounds[0] / CELL), np.ceil(bounds[2] / CELL)) * CELL + CELL / 2
    lats = np.arange(np.floor(bounds[1] / CELL), np.ceil(bounds[3] / CELL)) * CELL + CELL / 2
    gx, gy = np.meshgrid(lons, lats)
    n = gx.size
    prov = Provenance(
        dataset_id="global-wind-atlas-10m",
        version="test",
        mode=Mode.MIRROR,
        tag=Tag.PROXY,
        licence="CC BY 4.0",
        attribution="test",
        uri="memory://gwa",
        retrieved_at="2026-10-29T00:00:00Z",
    )
    return Artefact(
        payload={
            "lon": gx.ravel(),
            "lat": gy.ravel(),
            "v10": np.full(n, 2.24),
            "v50": np.full(n, 3.64),
            "cell_deg": CELL,
            "releases": ["country_tifs_v4", "country_tifs_v4"],
        },
        provenance=(prov,),
    )


def _block5_of(site: Any, params: RunParams) -> tuple[RunState, Any]:
    host = SimpleNamespace(ctx=site.ctx, data_pool=new_pool())
    state = Orchestrator._state(host, "r_x", site.aoi, site.card, params, "")  # type: ignore[arg-type]
    state.results["block2"] = runner._block2(state)
    return state, runner._block5(state)


def test_off_fetches_nothing_and_writes_mains_bytes(site: Any) -> None:
    state, out = _block5_of(site, OFF)
    assert not state.data.wind
    assert not set(WIND_LAYERS) & set(state.data._futures)  # never fetched
    dumped = out.output.model_dump(mode="json")
    assert "wind" not in dumped and "wind_option" not in dumped["parameters"]
    cols = pq.read_table(io.BytesIO(out.files["resource_8760.parquet"])).column_names
    assert not any(c.startswith("wind_ms") for c in cols)


def test_on_reads_the_plot_and_writes_its_hours(site: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(resource.WIND_CELLS, "fetch", _cells)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    # the plot search (the wider of the two) plus the optimistic case's 2 km
    assert state.data.wind and state.data.wind_reach_m == 1000.0 + 2000.0
    assert set(WIND_LAYERS) <= set(state.data._futures)
    reading = out.output.wind
    assert reading is not None
    (plot,) = reading.placements  # a flat atlas: no cell is windier than the plot's
    assert plot.label == "default" and not any(c.entry.passes for c in plot.classes)
    mid = next(c for c in plot.classes if c.turbine_class == "20 kW")
    assert mid.hub_mean_ms.value == pytest.approx(2.917, abs=1e-3)
    assert reading.atlas == "Global Wind Atlas 4"
    assert reading.hours.status == Status.COMPUTED and reading.hours.value is not None
    # the hours, from the solar year's point and database, scaled to each class's hub mean
    table = pq.read_table(io.BytesIO(out.files["resource_8760.parquet"]))
    for c in plot.classes:
        hub = np.asarray(table.column(f"wind_ms_plot_{c.hub_m:g}m").to_numpy(), dtype=float)
        assert hub.shape == (8760,)
        assert hub.mean() == pytest.approx(float(c.hub_mean_ms.value), abs=1e-3)  # type: ignore[arg-type]
    solar = state.data.get("solar")
    assert (
        state.data.get("wind_point").payload["database"]
        == (solar.payload["mounting"]["request"]["raddatabase"])
    )


def test_the_10_m_layer_keys_only_with_the_switch_on(site: Any) -> None:
    e10 = CatalogueEntry(
        dataset_id="global-wind-atlas-10m",
        version="country_tifs_v4",
        iso3="MOZ",
        released="country_tifs_v4",
        mode=Mode.MIRROR,
        uri="memory://gwa10.tif",
        format="cog",
        crs="EPSG:4326",
        licence="CC BY 4.0",
        attribution="test",
    )
    base = site.ctx
    with_10m = DataContext(public=base.public, catalogue=Catalogue([*base.catalogue.entries, e10]))
    host = lambda ctx: SimpleNamespace(ctx=ctx)  # noqa: E731
    # the catalogue digest every run keys on doesn't see it
    assert Orchestrator.catalogue_digest(host(with_10m), site.aoi) == (
        Orchestrator.catalogue_digest(host(base), site.aoi)
    )
    # block 5's step keys on it only with the switch on
    for ctx in (base, with_10m):
        off = SimpleNamespace(params=OFF, data=SimpleNamespace(ctx=ctx), aoi=site.aoi)
        assert "data.wind" not in graph_inputs.key_inputs(off, ("edits.block5", "data.wind"))
    on = [
        graph_inputs.key_inputs(
            SimpleNamespace(
                params=RunParams(assumptions=ON), data=SimpleNamespace(ctx=ctx), aoi=site.aoi
            ),
            ("data.wind",),
        )["data.wind"]
        for ctx in (base, with_10m)
    ]
    assert on[0] != on[1]
    new = e10.model_copy(update={"version": "country_tifs_v5"})
    v5 = DataContext(public=base.public, catalogue=Catalogue([*base.catalogue.entries, new]))
    assert runner.wind_digest(v5, site.aoi) != runner.wind_digest(with_10m, site.aoi)


def test_a_nasa_power_solar_year_takes_nasa_powers_wind_and_no_solar_year_none(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api.sitedata import SiteData

    seen: list[str] = []
    monkeypatch.setattr(
        resource.WIND_POINT,
        "fetch_power",
        lambda ctx, lat, lon, iso3: seen.append("nasa") or Artefact(payload={}, provenance=()),
    )
    monkeypatch.setattr(
        resource.WIND_POINT,
        "fetch_point",
        lambda ctx, lat, lon, iso3, db: seen.append(db) or Artefact(payload={}, provenance=()),
    )
    nasa_prov = Provenance(
        dataset_id="nasa-power",
        version="hourly-2023",
        mode=Mode.API,
        tag=Tag.PROXY,
        licence="public domain",
        attribution="NASA",
        uri="memory://power",
        retrieved_at="2026-11-04T00:00:00Z",
    )
    data = SiteData(site.ctx, site.aoi, site.card, new_pool())
    nasa_year = Artefact(payload={"mounting": {}}, provenance=(nasa_prov,))
    data.get = lambda name: nasa_year  # type: ignore[method-assign]
    data._wind_point()
    assert seen == ["nasa"]
    no_year = Artefact(payload={}, provenance=(), status=Status.UNAVAILABLE, note="no year")
    data.get = lambda name: no_year  # type: ignore[method-assign]
    none = data._wind_point()
    assert seen == ["nasa"] and not none.available
    assert "no solar year" in (none.note or "")


# What block 6 is handed


def _windy(ctx: Any, bounds: tuple[float, float, float, float], iso3: str | None) -> Any:
    """A flat windy atlas: 5.0 m/s at 10 m and 7.0 at 50 m everywhere, so every class passes
    at the plot and no cell is windier than the plot's."""
    art = _cells(ctx, bounds, iso3)
    n = len(art.payload["lon"])
    from dataclasses import replace

    return replace(art, payload={**art.payload, "v10": np.full(n, 5.0), "v50": np.full(n, 7.0)})


def test_block_6_is_handed_nothing_with_the_switch_off(site: Any) -> None:
    state, out = _block5_of(site, OFF)
    state.results["block5"] = out
    assert runner.wind_inputs(state) is None


def test_block_6_is_handed_each_passing_class_with_its_hours(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.core.block5.wind import power_curve

    monkeypatch.setattr(resource.WIND_CELLS, "fetch", _windy)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    wi = runner.wind_inputs(state)
    assert wi is not None and wi.optimistic is None  # a flat atlas: one case
    assert wi.default is not None and wi.atlas == "Global Wind Atlas 4"
    assert [c.name for c in wi.default.classes] == ["5 kW", "20 kW", "50 kW"]
    table = pq.read_table(io.BytesIO(out.files["resource_8760.parquet"]))
    for c in wi.default.classes:
        u = np.asarray(table.column(f"wind_ms_plot_{c.hub_m:g}m").to_numpy(), dtype=float)
        # the generic curve at the hub's hours, the losses applied once (block 5's 10%)
        assert np.allclose(c.profile, power_curve(u, 3.0, 11.0, 25.0) * 0.9)
        assert c.profile.shape == (8760,) and (c.profile >= 0).all() and (c.profile <= 0.9).all()


def test_a_passing_class_without_hours_is_not_evaluated_never_zero(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resource.WIND_CELLS, "fetch", _windy)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    monkeypatch.setattr(runner, "resource_series", lambda _s: {})  # the hours are missing
    wi = runner.wind_inputs(state)
    assert wi is not None and wi.default is None
    why = wi.why_missing("plot")
    assert why is not None and why.startswith("not evaluated:")
    assert "passes the entry rule but has no hourly wind" in why
    assert "missing weather is never calm weather" in why


def test_micro_gridspy_gets_the_kw_weighted_mix_of_the_classes_sized(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MicroGridsPy's wind is one source, the kW-weighted mix of the classes the preview sized at
    the plot, at the catalogue's wind_small price with block 6's O&M share, life and cap, its
    rounded procurement allowance on the largest class sized. No class sized gives no wind
    source."""
    from gisele.api import mgpy_run

    monkeypatch.setattr(resource.WIND_CELLS, "fetch", _windy)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    wi = runner.wind_inputs(state)
    assert wi is not None and wi.default is not None
    by = {c.name: c for c in wi.default.classes}

    def sized(kw: dict[str, float]) -> None:
        classes = [{"turbine_class": k, "kw": v} for k, v in kw.items()]
        state.results["block6"] = SimpleNamespace(
            output={"wind": {"default": {"classes": classes}}}
        )

    sized({"5 kW": 10.0, "20 kW": 30.0, "50 kW": 0.0})
    mix = mgpy_run.wind_mix(state)
    assert mix is not None
    want = (10.0 * by["5 kW"].profile + 30.0 * by["20 kW"].profile) / 40.0
    assert np.allclose(mix.profile, want)
    assert mix.largest_class == "20 kW" and mix.largest_rated_kw == 20.0  # 50 kW sized nothing
    assert mix.classes == (("5 kW", 5.0, 10.0), ("20 kW", 20.0, 30.0))
    assert mix.usd_kw == runner.cost_catalogue(state)["wind_small"].value("central")
    assert (mix.om_share, mix.life_years, mix.max_kw) == (0.02, 20.0, 100.0)

    sized({"5 kW": 0.0, "20 kW": 0.0, "50 kW": 0.0})
    assert mgpy_run.wind_mix(state) is None
    state.results["block6"] = SimpleNamespace(output={})
    assert mgpy_run.wind_mix(state) is None


def test_a_verdicts_wind_with_no_class_at_the_offer_is_named(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With 12 kW at the verdict and none at the offer there is no mix, and `recost_wind` says so,
    so MicroGridsPy's PV-only re-cost is named, never silent."""
    from gisele.api import mgpy_run
    from gisele.core.block6.mgpy_bridge import WindDropped

    monkeypatch.setattr(resource.WIND_CELLS, "fetch", _windy)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out

    def offer(kw: dict[str, float]) -> None:
        classes = [{"turbine_class": k, "kw": v} for k, v in kw.items()]
        state.results["block6"] = SimpleNamespace(
            output={
                "sizes": {"wind_kw": {"value": sum(kw.values()), "unit": "kW"}},
                "wind": {"default": {"classes": classes}},
            }
        )

    at = {"preview": {"wind_kw": 12.0}}
    offer({"5 kW": 0.0, "20 kW": 0.0, "50 kW": 0.0})
    assert mgpy_run.recost_wind(state, at) == (
        None,
        WindDropped(verdict_wind_kw=12.0, offer_wind_kw=0.0),
    )
    # wind at both: the mix, nothing dropped
    offer({"5 kW": 0.0, "20 kW": 12.0, "50 kW": 0.0})
    mix, dropped = mgpy_run.recost_wind(state, at)
    assert mix is not None and mix.largest_class == "20 kW" and dropped is None
    # no wind at the verdict: neither, whatever the offer sized
    assert mgpy_run.recost_wind(state, {"preview": {"wind_kw": 0.0}}) == (None, None)
    assert mgpy_run.recost_wind(state, {}) == (None, None)


def test_the_micro_gridspy_engine_with_wind_on_says_why_it_is_not_run() -> None:
    """On the MicroGridsPy engine with the wind reading on, the engine gate keeps the loop on block
    6's LP, so the loop keeps no MicroGridsPy sizing; the step names the gate, and says the re-cost
    with wind runs on block 6's LP. With the switch off the engine reads the loop's sizing."""
    from gisele.api.affordability import SUPPLY_LOAD
    from gisele.api.mgpy_run import WIND_ENGINE_GATE, block6_mgpy
    from gisele.api.runner import BlockOutput, _Raw

    aff = {"verdict_supply": {"kind": "fixed_point", "tariff_usd_kwh": 0.9}}

    def state(params: RunParams) -> Any:
        return SimpleNamespace(
            params=params,
            card=SimpleNamespace(site_id="s_x"),
            results={"affordability": BlockOutput(output=_Raw(aff), files={SUPPLY_LOAD: b"x"})},
        )

    on = block6_mgpy(state(RunParams(supply_engine="mgpy", assumptions=ON))).output
    assert (on.status, on.message) == ("not_run", WIND_ENGINE_GATE)
    assert "the loop kept no MicroGridsPy sizing" in WIND_ENGINE_GATE
    assert "re-cost with wind runs on a run on block 6's LP" in WIND_ENGINE_GATE
    off = block6_mgpy(state(RunParams(supply_engine="mgpy", assumptions=dict(SOURCES_OFF)))).output
    assert (off.status, off.message) == ("not_run", "the loop kept no MicroGridsPy sizing")
