"""Mozambique's regional prices over the generic catalogue's (`catalogue.regional`), off by default;
a site elsewhere keeps the generic prices."""

from __future__ import annotations

import csv
import io
from types import SimpleNamespace

import pytest

from gisele.api import runner
from gisele.core import graph
from gisele.core.costs import DEFAULT_CATALOGUE_MODE, apply_mode, parse_catalogue
from gisele.core.costs_regional import REGIONAL_CATALOGUES, apply_regional
from gisele.core.types import Tag
from gisele.data import adapters
from gisele.data.regional_tables import COST_CATALOGUE_MOZ

MOVED = {
    "pv_module",
    "pv_mounting",
    "battery_lfp",
    "pole_wood_9m",
    "pole_concrete_9m",
    "meter_1ph",
    "grid_mv_line_33kv",
    "minigrid_mv_line_33kv",
}


def _generic() -> dict[str, object]:
    text, _ = adapters.COST_CATALOGUE.text(None)
    return apply_mode(
        parse_catalogue(text), DEFAULT_CATALOGUE_MODE, adapters.COST_CATALOGUE_06.package_text()
    )


def _state(iso3: str, **assumptions: object) -> SimpleNamespace:
    return SimpleNamespace(
        params=SimpleNamespace(assumptions=assumptions), aoi=SimpleNamespace(iso3=iso3)
    )


def test_the_table_moves_eight_lines_each_with_its_band_and_source() -> None:
    rows = list(csv.DictReader(io.StringIO(COST_CATALOGUE_MOZ.package_text())))
    assert {r["id"] for r in rows} == MOVED
    for r in rows:
        assert float(r["low"]) <= float(r["central"]) <= float(r["high"]), r["id"]
        assert r["source"] and r["basis"] and r["currency_year"]


def test_regional_prices_replace_only_their_lines() -> None:
    generic = _generic()
    moz = apply_regional(generic, COST_CATALOGUE_MOZ.package_text(), "moz_2025")
    assert {k for k in generic if moz[k] != generic[k]} == MOVED
    pv = moz["pv_module"]
    assert (pv.low, pv.central, pv.high) == (0.11, 0.279, 0.512)
    assert pv.tag == Tag.PROXY and pv.source.startswith("moz_2025: ")
    assert moz["grid_mv_line_33kv"].central == pytest.approx(33851.27)


def test_off_and_elsewhere_the_generic_prices_stand() -> None:
    generic = _generic()
    assert runner.regional_catalogue(dict(generic), _state("MOZ")) == generic
    assert (
        runner.regional_catalogue(
            dict(generic), _state("KEN", **{"catalogue.regional": "moz_2025"})
        )
        == generic
    )
    on = runner.regional_catalogue(
        dict(generic), _state("MOZ", **{"catalogue.regional": "moz_2025"})
    )
    assert on["pv_module"].central == 0.279
    assert REGIONAL_CATALOGUES == {"generic": None, "moz_2025": "MOZ"}


def test_the_switch_keys_every_catalogue_reader_and_off_keys_as_before() -> None:
    plain = runner.RunParams()
    on = runner.RunParams(assumptions={"catalogue.regional": "moz_2025"})
    assert (
        "catalogue.regional"
        not in runner.RunParams(assumptions={"catalogue.regional": "generic"}).assumptions
    )
    with pytest.raises(ValueError, match="unknown regional catalogue"):
        runner.RunParams(assumptions={"catalogue.regional": "atlantis"})
    for block in ("all", "block6", "block7", "access"):
        off, moved = runner.catalogue_edits(plain, block), runner.catalogue_edits(on, block)
        assert "catalogue.regional" not in off
        assert moved["catalogue.regional"] == "moz_2025"
        assert len(moved["catalogue.regional_table"]) == 16
    for name in ("catalogue.block6", "catalogue.block7", "catalogue.access", "catalogue.all"):
        assert graph.INPUTS[name].reads_edit("catalogue.regional"), name
