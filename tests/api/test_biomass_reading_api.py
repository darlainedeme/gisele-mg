"""Tests of biomass reading api."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
import shapely

from gisele.api import graph_inputs, runner
from gisele.api import productive_v2 as pv
from gisele.api.pipeline import make_site, new_pool
from gisele.api.runner import Orchestrator, RunParams, RunState
from gisele.api.sitedata import BIOMASS_LAYERS
from gisele.core.block0.site import EntryMode, SiteInput
from gisele.core.block5 import biomass
from gisele.core.types import Mode
from gisele.data.adapters import MEMO, DataContext
from gisele.data.catalogue import Catalogue, CatalogueEntry
from tests.fixtures import synthetic
from tests.fixtures.sources import SOURCES_OFF

BOX = shapely.box(
    synthetic.LON0 - 0.012, synthetic.LAT0 - 0.012, synthetic.LON0 + 0.012, synthetic.LAT0 + 0.012
)
# the other sources named off, so ON is the yearly reading alone and OFF is a run without any of
# them
OFF = RunParams(assumptions=dict(SOURCES_OFF))
ON = {**SOURCES_OFF, "block5.biomass_option": True}
CEREAL_COLS = [c for cs in biomass.CEREALS.values() for c in cs]


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Any:
    MEMO.clear()
    ctx: DataContext = synthetic.build(tmp_path_factory.mktemp("synthetic_biomass"))
    made = make_site(ctx, BOX, SiteInput(mode=EntryMode.DRAW, name="biomass"))
    assert made.ok and made.aoi and made.card
    return SimpleNamespace(ctx=ctx, aoi=made.aoi, card=made.card)


def _entry(dataset: str, version: str, licence: str, checksum: str = "sha256:x") -> CatalogueEntry:
    return CatalogueEntry(
        dataset_id=dataset,
        version=version,
        iso3="MOZ",
        released=version,
        mode=Mode.MIRROR,
        uri=f"memory://{dataset}.parquet",
        format="parquet",
        licence=licence,
        attribution=f"{dataset} attribution",
        checksum=checksum,
    )


ENTRIES = {
    "mapspam-2020": _entry("mapspam-2020", "2020-v2r2", "CC-BY-SA-4.0"),
    "glw4": _entry("glw4", "2015-cattle-dvn-LHBICE-v1", "CC0-1.0"),
}


def _tables(lon: float, lat: float) -> dict[str, pa.Table]:
    """A cell on the site's centre and one 2 degrees away, which the reading never reaches."""
    far = lon + 2.0
    spam = {"lon": [lon, far], "lat": [lat, lat]}
    spam.update({c: [10.0, 999.0] if c == "maize_t" else [0.0, 0.0] for c in CEREAL_COLS})
    return {
        "mapspam-2020": pa.table(spam),
        "glw4": pa.table({"lon": [lon, far], "lat": [lat, lat], "cattle_heads": [40.0, 999.0]}),
    }


def _stub(monkeypatch: pytest.MonkeyPatch, site: Any, only: tuple[str, ...] = ()) -> None:
    c = site.aoi.shape().centroid
    tables = _tables(float(c.x), float(c.y))
    keep = only or tuple(tables)

    def extract(ctx: Any, dataset: str, iso3: Any, fname: Any = None) -> Any:
        if dataset in keep:
            return tables[dataset], f"{dataset}@{ENTRIES[dataset].version}"
        return None, None

    monkeypatch.setattr(pv, "_extract_table", extract)
    monkeypatch.setattr(
        pv, "_entry", lambda ctx, dataset, iso3: ENTRIES[dataset] if dataset in keep else None
    )


def _block5_of(site: Any, params: RunParams) -> tuple[RunState, Any]:
    host = SimpleNamespace(ctx=site.ctx, data_pool=new_pool())
    state = Orchestrator._state(host, "r_x", site.aoi, site.card, params, "")  # type: ignore[arg-type]
    state.results["block2"] = runner._block2(state)
    return state, runner._block5(state)


def test_off_fetches_nothing_and_writes_mains_bytes(site: Any) -> None:
    state, out = _block5_of(site, OFF)
    assert not state.data.biomass
    assert not set(BIOMASS_LAYERS) & set(state.data._futures)  # never fetched
    dumped = out.output.model_dump(mode="json")
    assert "biomass" not in dumped and "biomass_option" not in dumped["parameters"]


def test_on_reads_the_cells_near_the_site_and_names_their_licences(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub(monkeypatch, site)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    assert state.data.biomass and state.data.biomass_reach_km == 5.0
    assert set(BIOMASS_LAYERS) <= set(state.data._futures)
    cells = state.data.get("biomass_cells")
    # the cell 2 degrees away is never handed to block 5
    assert cells.payload["mapspam"]["maize_t"] == [10.0]
    assert cells.payload["glw4"]["cattle_heads"] == [40.0]
    reading = out.output.biomass
    assert reading is not None
    assert 0 < reading.residues.by_crop["maize"] <= 10.0
    assert reading.residues.kwh_year == pytest.approx(
        reading.residues.by_crop["maize"] * 0.25 * 1000 / 1.3, abs=0.06
    )
    assert 0 < reading.biogas.resource <= 40.0
    assert {a["dataset"]: a["licence"] for a in reading.attributions} == {
        "mapspam-2020@2020-v2r2": "CC-BY-SA-4.0",
        "glw4@2015-cattle-dvn-LHBICE-v1": "CC0-1.0",
    }
    # both enter the run's dataset ledger, so Annex B's ledger table names them
    ledger = {(r.dataset_id, r.licence) for r in state.data.ctx.ledger.rows()}
    assert ("mapspam-2020", "CC-BY-SA-4.0") in ledger and ("glw4", "CC0-1.0") in ledger


def test_a_country_with_glw4_and_no_mapspam_reads_biogas_only(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub(monkeypatch, site, only=("glw4",))
    _, out = _block5_of(site, RunParams(assumptions=ON))
    reading = out.output.biomass
    assert reading is not None
    assert not reading.residues.available and reading.biogas.available
    assert "not in the catalogue for MOZ: mapspam-2020" in reading.residues.source


def test_mapspam_and_glw4_key_block_5_only_with_the_switch_on(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = list(ENTRIES.values())
    monkeypatch.setattr(pv, "v2_catalogue", lambda ctx: Catalogue(list(ctx.v2)))
    ctx_a = SimpleNamespace(v2=base)
    newer = [base[0].model_copy(update={"checksum": "sha256:y"}), base[1]]
    ctx_b = SimpleNamespace(v2=newer)
    for ctx in (ctx_a, ctx_b):
        off = SimpleNamespace(params=OFF, data=SimpleNamespace(ctx=ctx), aoi=site.aoi)
        assert "data.biomass" not in graph_inputs.key_inputs(off, ("edits.block5", "data.biomass"))
    on = [
        graph_inputs.key_inputs(
            SimpleNamespace(
                params=RunParams(assumptions=ON), data=SimpleNamespace(ctx=ctx), aoi=site.aoi
            ),
            ("data.biomass",),
        )["data.biomass"]
        for ctx in (ctx_a, ctx_b)
    ]
    # a new MapSPAM file is a new key for block 5's step with the switch on
    assert on[0] != on[1]


# ------------------------------------------------------- The sizing's input


def test_block_6_is_handed_nothing_with_the_switch_off(site: Any) -> None:
    state, out = _block5_of(site, OFF)
    state.results["block5"] = out
    assert runner.biomass_inputs(state) is None


def test_block_6_is_handed_each_fuel_on_block_5s_one_conversion(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The budget is block 5's year of net electricity, and the fuel's mass a kWh is block 5's own
    factor (1.3 kg of dry residue; one over 0.04 m3 a kg times 1.8 kWh a m3 of fresh dung), never a
    second one on top."""
    _stub(monkeypatch, site)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    bi = runner.biomass_inputs(state)
    assert bi is not None
    fuels = {f.pool: f for f in bi.fuels}
    reading = out.output.biomass
    assert reading is not None
    res, dung = fuels["residues"], fuels["dung"]
    # the stored output's precision: the canonical JSON keeps 9 significant figures
    assert res.budget_kwh == pytest.approx(reading.residues.kwh_year, rel=1e-8)
    assert res.kg_per_kwh == 1.3
    assert res.tonnes_a_year == pytest.approx(reading.residues.fuel_amount, rel=1e-3)
    assert dung.budget_kwh == pytest.approx(reading.biogas.kwh_year, rel=1e-8)
    assert dung.kg_per_kwh == pytest.approx(1.0 / (0.04 * 1.8))
    assert {a["dataset"] for a in bi.attributions} == {
        "mapspam-2020@2020-v2r2",
        "glw4@2015-cattle-dvn-LHBICE-v1",
    }


def test_a_fuel_without_its_dataset_is_left_out_never_read_as_zero(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub(monkeypatch, site, only=("glw4",))
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    bi = runner.biomass_inputs(state)
    assert bi is not None and [f.pool for f in bi.fuels] == ["dung"]


def test_a_nonpositive_yield_leaves_dung_not_evaluated_never_a_zero_coefficient(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Block 6 reads the reading's own conversion, and an unusable one leaves that fuel not
    evaluated with why; the residues are kept."""
    _stub(monkeypatch, site)
    zero = {**ON, "block5.biogas_m3_per_kg": 0.0}
    state, out = _block5_of(site, RunParams(assumptions=zero))
    state.results["block5"] = out
    bi = runner.biomass_inputs(state)
    assert bi is not None and [f.pool for f in bi.fuels] == ["residues"]
    why = bi.why_missing("dung")
    assert why is not None and "not a usable positive number" in why
    assert bi.why_missing("residues") is None


def test_the_conversion_is_read_from_the_record_not_the_settings() -> None:
    record = {
        "contract": "feedstock/1",
        "conversion": {"id": "biogas-net-electric", "value": 2.0, "m3_per_kg": 0.05},
    }
    assert runner.fuel_kg_per_kwh("dung", record) == (pytest.approx(10.0), "")
    res = {"contract": "feedstock/1", "conversion": {"value": 1.3}}
    assert runner.fuel_kg_per_kwh("residues", res) == (1.3, "")
    for bad in (0.0, -1.0, float("nan"), float("inf"), None, "x"):
        kg, why = runner.fuel_kg_per_kwh("residues", {**res, "conversion": {"value": bad}})
        assert kg is None and "not a usable positive number" in why
    kg, why = runner.fuel_kg_per_kwh("dung", {"conversion": {"value": 1.8, "m3_per_kg": 0.04}})
    assert kg is None and "feedstock/1" in why


def test_micro_gridspy_gets_each_fuel_the_reading_found_as_a_genset(
    site: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dataclasses

    from gisele.core.block6 import mgpy_bridge as mb
    from tests.core.test_mgpy import _village

    _stub(monkeypatch, site)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    bi = runner.biomass_inputs(state)
    assert bi is not None
    inp = dataclasses.replace(_village(), biomass=bi)
    types = mb.biomass_types(inp)
    assert [f.pool for _, f in types] == [f.pool for f in bi.fuels if f.budget_kwh > 0]
    caps = mb.payload(inp)[0]["biomass"]["caps_wh"]
    assert caps == {str(g): f.budget_kwh * 1000.0 for g, f in types}

    _stub(monkeypatch, site, only=("glw4",))
    state, out = _block5_of(site, RunParams(assumptions=ON))
    state.results["block5"] = out
    only = runner.biomass_inputs(state)
    assert only is not None
    types = mb.biomass_types(dataclasses.replace(_village(), biomass=only))
    assert [(g, f.pool) for g, f in types] == [(2, "dung")]


def test_the_engine_is_block_6s_lp_with_the_biomass_switch_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(runner, "_block6", lambda *a, **k: seen.append("lp") or "lp")
    params = RunParams(supply_engine="mgpy", assumptions=ON)
    state = SimpleNamespace(params=params)
    assert runner.size_supply(state) == "lp"  # type: ignore[arg-type]
    assert seen == ["lp"]
