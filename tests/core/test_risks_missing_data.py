"""Wetland and tree cover read "not assessed" where a WorldCover tile could not be read, and say
where a tile is open sea; the access in the rainy season reads "not assessed" where no road is
mapped or block 2's roads layer could not be read. Text and levels only: every measure and every
cost line stays as it was."""

from __future__ import annotations

from typing import Any

from gisele.core.block10 import register as rg
from tests.core.test_block10 import inputs, rows


def _register(**kw: Any) -> tuple[rg.RiskRegister, dict[str, rg.RiskRow]]:
    reg = rg.build_register(inputs(**kw))
    return reg, rows(reg)


def test_an_unread_worldcover_tile_is_not_assessed_never_low() -> None:
    # an earlier version read an unread tile as no wetland and no tree cover: "low" and "none"
    _, read = _register(plot_class=30)
    assert read["wetland"].level == "low" and read["tree_cover"].level == "none"
    _, by = _register(worldcover_unread=["S27E033"])
    for rid in ("wetland", "tree_cover"):
        assert by[rid].level == "not_assessed", rid
        assert by[rid].evidence.startswith("WorldCover tile S27E033 could not be read"), rid
        assert by[rid].value_tag is None
    assert "wetland and mangrove not assessed" in by["wetland"].evidence
    assert "tree cover along the network not assessed" in by["tree_cover"].evidence
    _, two = _register(worldcover_unread=["S27E033", "S27E036"])
    assert two["wetland"].evidence.startswith("WorldCover tiles S27E033, S27E036 could not")


def test_the_measures_and_the_clearing_line_do_not_move() -> None:
    # a window read in part: the reading of the read tile is kept, only its level is withheld
    kw: dict[str, Any] = {"network_tree_m": 300.0, "network_wetland_m": 20.0, "plot_class": 10}
    read, a = _register(**kw)
    part, b = _register(**kw, worldcover_unread=["S27E036"])
    for rid in ("wetland", "tree_cover"):
        assert a[rid].measure == b[rid].measure, rid
    assert read.block8_lines == part.block8_lines
    assert next(ln for ln in part.block8_lines if ln["line"] == "clearing")["usd"] == 600.0


def test_an_ocean_tile_is_said_apart_and_keeps_the_reading() -> None:
    _, land = _register(plot_class=30, network_tree_m=50.0)
    _, coast = _register(plot_class=30, network_tree_m=50.0, worldcover_sea=["S27E036"])
    for rid in ("wetland", "tree_cover"):
        assert coast[rid].level == land[rid].level, rid
        assert coast[rid].evidence == land[rid].evidence + (
            "; tile S27E036 open sea (ESA publishes no WorldCover tile there)"
        ), rid
    # a window all at sea: the plot is outside WorldCover's tiles, and nothing is unread
    _, sea = _register(plot_class=None, worldcover_sea=["S30E060"])
    assert sea["wetland"].evidence.startswith("plot outside WorldCover's tiles")
    assert sea["wetland"].level == "low"


def test_no_road_to_read_is_not_a_safe_access() -> None:
    _, read = _register(road_flood_share=0.0)
    assert read["access"].level == "low" and read["access"].value_tag == "proxy"
    _, none = _register(road_flood_share=None)
    assert none["access"].level == "not_assessed" and none["access"].value_tag is None
    assert none["access"].evidence == (
        "no road is mapped around the site in OpenStreetMap: the access in the rainy season "
        "is not assessed"
    )
    _, unread = _register(road_flood_share=None, roads_read=False)
    assert unread["access"].level == "not_assessed"
    assert unread["access"].evidence.startswith("block 2's roads layer could not be read")
    # the measure is the default's
    assert none["access"].measure == {"road_flood_share": None}


def test_the_register_prints_its_new_version() -> None:
    reg, _ = _register()
    assert rg.CODE_VERSION == reg.code_version == "block10/8"
