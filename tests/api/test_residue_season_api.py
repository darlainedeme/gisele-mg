"""Tests of residue season api."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from gisele.api import graph_inputs, runner
from gisele.api import productive_v2 as pv
from gisele.api.runner import RunParams
from gisele.data.catalogue import Catalogue
from tests.api.test_biomass_reading_api import (  # noqa: F401
    ENTRIES,
    ON,
    _block5_of,
    _entry,
    _tables,
    site,
)

SEASON = {**ON, "block5.residue_seasonal": True}
CAL = _entry("ggcmi-crop-calendar", "phase3-v1.01-zenodo-5062513", "CC-BY-4.0")
ALL = {**ENTRIES, "ggcmi-crop-calendar": CAL}


def _stub(monkeypatch: pytest.MonkeyPatch, site: Any, calendar: bool = True) -> None:  # noqa: F811
    c = site.aoi.shape().centroid
    lon, lat = float(c.x), float(c.y)
    tables = _tables(lon, lat)
    if calendar:
        # maize matures on day 121 (1 May) in the half-degree cell over the site, and a cell
        # 3 degrees away is never read
        tables["ggcmi-crop-calendar"] = pa.table(
            {
                "crop": ["maize", "maize"],
                "lon": [lon, lon + 3.0],
                "lat": [lat, lat],
                "planting_day": [320, 320],
                "maturity_day": [121, 200],
            }
        )

    def extract(ctx: Any, dataset: str, iso3: Any, fname: Any = None) -> Any:
        if dataset in tables:
            return tables[dataset], f"{dataset}@{ALL[dataset].version}"
        return None, None

    monkeypatch.setattr(pv, "_extract_table", extract)
    monkeypatch.setattr(
        pv, "_entry", lambda ctx, dataset, iso3: ALL[dataset] if dataset in tables else None
    )


def test_off_reads_no_calendar(site: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    _stub(monkeypatch, site)
    state, out = _block5_of(site, RunParams(assumptions=ON))
    assert state.data.biomass and not state.data.residue_seasonal
    assert "ggcmi" not in state.data.get("biomass_cells").payload
    reading = out.output.biomass
    assert reading is not None and reading.residues.season is None


def test_on_reads_the_calendar_over_the_site_and_names_its_licence(
    site: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub(monkeypatch, site)
    state, out = _block5_of(site, RunParams(assumptions=SEASON))
    assert state.data.residue_seasonal
    cal = state.data.get("biomass_cells").payload["ggcmi"]
    assert cal["maturity_day"] == [121.0] and cal["crop"] == ["maize"]
    reading = out.output.biomass
    assert reading is not None and reading.residues.season is not None
    (cohort,) = reading.residues.season.cohorts
    assert (cohort.crop, cohort.released, cohort.expires) == ("maize", "05-01", "11-01")
    assert cohort.kwh == pytest.approx(reading.residues.kwh_year, abs=0.1)
    assert reading.residues.season.calendar == "ggcmi-crop-calendar@phase3-v1.01-zenodo-5062513"
    ledger = {(r.dataset_id, r.licence) for r in state.data.ctx.ledger.rows()}
    assert ("ggcmi-crop-calendar", "CC-BY-4.0") in ledger
    # block 6 is handed the cohort, its total the gasifier's year
    state.results["block5"] = out
    bi = runner.biomass_inputs(state)
    assert bi is not None
    res = {f.pool: f for f in bi.fuels}["residues"]
    assert res.budget_kwh == pytest.approx(reading.residues.season.kwh_year)
    assert [(c.crop, c.release, c.usable) for c in res.cohorts] == [("maize", 120, 184)]
    assert res.opening == "steady"
    # the biogas genset keeps its annual budget
    assert {f.pool: f for f in bi.fuels}["dung"].cohorts == ()


def test_no_calendar_leaves_the_residues_not_evaluated(
    site: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub(monkeypatch, site, calendar=False)
    state, out = _block5_of(site, RunParams(assumptions=SEASON))
    reading = out.output.biomass
    assert reading is not None and reading.residues.season is not None
    assert reading.residues.season.cohorts == [] and reading.residues.season.kwh_year == 0.0
    assert "not in the catalogue" in reading.residues.season.not_evaluated[0]["reason"]
    # The season reads not evaluated with its reason, and block 6 is told the limit is on with
    # nothing dated, so it says not evaluated too, never a gasifier computed on a zero budget
    season = reading.residues.season
    assert season.status == "not_evaluated" and season.reason is not None
    assert "not in the catalogue" in season.reason
    state.results["block5"] = out
    bi = runner.biomass_inputs(state)
    res = {f.pool: f for f in bi.fuels}["residues"]
    assert res.seasonal and res.cohorts == () and res.budget_kwh == 0.0
    assert "not in the catalogue" in res.season_reason
    (left,) = res.left_out
    assert left.crop == "maize" and "not in the catalogue" in left.reason
    # the annual reading keeps its 0.1 kWh display rounding (switch off), the season full precision
    assert left.kwh == pytest.approx(reading.residues.kwh_year, abs=0.05)
    assert left.kwh != round(left.kwh, 1)
    # off, block 6's fuel is as before: no seasonal flag, nothing left out
    state_off, out_off = _block5_of(site, RunParams(assumptions=ON))
    state_off.results["block5"] = out_off
    plain = {f.pool: f for f in runner.biomass_inputs(state_off).fuels}["residues"]
    assert not plain.seasonal and plain.left_out == () and plain.season_reason == ""


def test_the_calendar_keys_block_5_only_with_the_switch_on(
    site: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = list(ALL.values())
    monkeypatch.setattr(pv, "v2_catalogue", lambda ctx: Catalogue(list(ctx.v2)))
    newer = [*base[:2], CAL.model_copy(update={"checksum": "sha256:y"})]

    def key(assumptions: dict[str, object], entries: list[Any]) -> Any:
        s = SimpleNamespace(
            params=RunParams(assumptions=assumptions),
            data=SimpleNamespace(ctx=SimpleNamespace(v2=entries)),
            aoi=site.aoi,
        )
        return graph_inputs.key_inputs(s, ("data.biomass",))["data.biomass"]

    # a new calendar file moves block 5's key with the switch on, and not with it off
    assert key(ON, base) == key(ON, newer)
    assert key(SEASON, base) != key(SEASON, newer)
    assert key(SEASON, base) != key(ON, base)
