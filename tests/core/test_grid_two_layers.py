"""The grid comparison against both grid layers. The mapped OpenStreetMap line (observed) stays the
headline; gridfinder's predicted line (an estimate) is read beside it, each with its distance, its
break-even and band and its reading under the close-call rule, and a flag when the predicted line is
closer. Each layer is read in its own km: its route against the band in km of route, which is its
distance from the site's edge against the band in its own straight km.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from gisele.core.block9 import grid as gm
from gisele.core.block9.model import CODE_VERSION, PARAMS, _setup
from gisele.core.types import Tag
from tests.core.test_block9 import _inputs

MAPPED = gm.Distance(
    "current", "mapped MV line", 50.3, "OSM", "connection point", 61.0, 70.0, 0.8, "routed"
)
PREDICTED = gm.Distance(
    "gridfinder", "gridfinder predicted", 19.4, "gridfinder", "predicted", 21.0, 24.0, 0.9, "routed"
)
NO_MAPPED = gm.Distance("current", "mapped MV line", None, "", "connection point")
# the flag's base text and its additions, final from the evidence
FLAG = (
    "Predicted grid (gridfinder, an estimate) is {gridfinder} away, against {mapped} on the "
    "mapped line; the reading against it is {reading}."
)
MOZ_NOTE = (
    "In Mozambique the mapped layers miss most of EDM's 33 kV network, and EDM lines have been "
    "confirmed near several towns where gridfinder draws one, so check on the ground before "
    "relying on the headline distance."
)
LIT = "The settlement shows night lights (VIIRS {year}): it may already be electrified."
SITE_NOTE = (
    "The utility's network reaches the district, but supply has been interrupted for several years."
)


def _run(distances: list[gm.Distance], inp: Any = None, **kw: Any) -> dict[str, Any]:
    inp = inp or _inputs(500.0)
    grid = gm.GridInputs(**{**inp.grid.__dict__, "distances": list(distances), **kw})
    return gm.compare(grid, _setup(inp), inp)


def _layer(out: dict[str, Any], key: str) -> dict[str, Any]:
    return next(x for x in out["layers"] if x["key"] == key)


def _route_band(out: dict[str, Any]) -> tuple[float, float]:
    """Today's straight band times the headline route's own ratio: the band in km of route."""
    lo, hi = out["breakeven_band_km"]
    r = out["options"]["mv_line"]["priced_per_straight_km"]
    return lo * r, hi * r


def test_the_version_moves() -> None:
    # 31 keys the currency bundles' own `reachable` flag, 32 the load held to the horizon; this
    # module's change keyed 22
    assert CODE_VERSION == "block9/37"


def test_the_two_layers_mapped_first_with_their_names() -> None:
    out = _run([MAPPED, PREDICTED])
    assert [x["key"] for x in out["layers"]] == ["current", "gridfinder"]
    m, g = out["layers"]
    assert (m["layer"], m["name"], m["status"]) == ("mapped", "OpenStreetMap", "observed")
    assert (g["layer"], g["name"], g["status"]) == ("predicted", "gridfinder", "estimate")
    assert "observed" in m["label"] and "estimate" in g["label"]
    assert "route" in out["layer_rule"]
    assert (
        "estimate" in out["headline_rule"] and "gridfinder's line and" not in out["headline_rule"]
    )
    # a back-cast's mapped layer is the line mapped by the as-of year
    asof = dataclasses.replace(MAPPED, key="as_of", label="grid connection point as of 2015")
    back = _run([asof, PREDICTED], headline="as_of")
    assert [x["key"] for x in back["layers"]] == ["as_of", "gridfinder"]
    # published distances and an HV corridor stay rows of `distances`, never layers
    named = gm.Distance("named", "Come Zebra et al. 2026, p. 7", 54.0, "paper", "published")
    hv = gm.Distance("hv_corridor", "400 kV corridor", 34.5, "OSM", "hv corridor")
    out = _run([MAPPED, PREDICTED, named, hv])
    assert [x["key"] for x in out["layers"]] == ["current", "gridfinder"]
    assert {d["key"] for d in out["distances"]} == {"current", "gridfinder", "named", "hv_corridor"}


def test_each_layer_is_priced_on_its_own_route() -> None:
    out = _run([MAPPED, PREDICTED])
    rows = {d["key"]: d for d in out["distances"]}
    lo, hi = _route_band(out)
    for d in (MAPPED, PREDICTED):
        x = _layer(out, d.key)
        for f in (
            "km",
            "route_km",
            "priced_km",
            "priced_by",
            "grid_per_connection_usd",
            "grid_wins",
        ):
            assert x[f] == rows[d.key][f], (d.key, f)
        # the break-even in km of route is the same for both layers
        assert x["breakeven_route_km"] == pytest.approx(out["breakeven_route_km"], abs=2e-3)
        assert x["breakeven_band_route_km"] == pytest.approx([lo, hi], abs=5e-3)
        # and in the layer's own straight km, through its own route's ratio
        assert d.priced_km is not None and d.km is not None
        r = d.priced_km / d.km
        assert x["breakeven_km"] == pytest.approx(out["breakeven_route_km"] / r, abs=5e-3)
        assert x["breakeven_band_km"] == pytest.approx([lo / r, hi / r], abs=5e-3)
    # the mapped layer's straight figures are today's headline ones
    m = _layer(out, "current")
    assert m["breakeven_km"] == pytest.approx(out["breakeven_km"], abs=2e-3)
    assert m["breakeven_band_km"] == pytest.approx(out["breakeven_band_km"], abs=2e-3)
    # a layer without a route is priced on the straight line times the detour factor, and
    # its ratio is the detour factor
    plain = dataclasses.replace(PREDICTED, route_km=None, priced_km=None, road_share=None)
    out = _run([MAPPED, plain])
    g = _layer(out, "gridfinder")
    assert g["priced_km"] == pytest.approx(19.4 * 1.3, abs=1e-3) and "detour" in g["priced_by"]
    assert g["breakeven_km"] == pytest.approx(out["breakeven_route_km"] / 1.3, abs=5e-3)


def test_the_close_call_rule_itself() -> None:
    band = (2.0, 5.0)
    assert gm.layer_reading(5.01, band) == "mini-grid"
    assert gm.layer_reading(1.99, band) == "grid"
    for km in (2.0, 3.5, 5.0):
        assert gm.layer_reading(km, band) == "too close to call"
    assert gm.layer_reading(None, band) is None
    assert gm.layer_reading(3.0, None) is None
    # a negative band (the grid costs more before any line is built): the mini-grid anywhere
    assert gm.layer_reading(0.0, (-3.0, -1.0)) == "mini-grid"


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        ("below", "grid"),
        ("inside_low", "too close to call"),
        ("middle", "too close to call"),
        ("inside_high", "too close to call"),
        ("above", "mini-grid"),
    ],
)
def test_the_predicted_layer_reads_its_route_against_the_band(where: str, expected: str) -> None:
    lo, hi = _layer(_run([MAPPED, PREDICTED]), "gridfinder")["breakeven_band_route_km"]
    priced = {
        "below": lo - 0.05,
        "inside_low": lo + 0.01,
        "middle": (lo + hi) / 2,
        "inside_high": hi - 0.01,
        "above": hi + 0.05,
    }[where]
    d = dataclasses.replace(PREDICTED, km=0.8 * priced, route_km=0.9 * priced, priced_km=priced)
    g = _layer(_run([MAPPED, d]), "gridfinder")
    assert g["reading"] == expected
    # the same reading as the layer's straight distance against its own straight band
    lo_s, hi_s = g["breakeven_band_km"]
    straight = "mini-grid" if g["km"] > hi_s else "grid" if g["km"] < lo_s else "too close to call"
    assert straight == expected


@pytest.mark.parametrize("km", [4.0, 9.0, 30.0, 60.0, 120.0])
@pytest.mark.parametrize("routed", [True, False])
def test_the_headline_reading_is_254s(km: float, routed: bool) -> None:
    """For the mapped layer the ratio is the headline route's own."""
    extra = (1.1 * km, 1.45 * km, 0.8, "routed") if routed else ()
    d = gm.Distance("current", "mapped MV line", km, "OSM", "connection point", *extra)
    out = _run([d, PREDICTED])
    lo, hi = out["breakeven_band_km"]
    expected = "mini-grid" if km > hi else "grid" if km < lo else "too close to call"
    assert _layer(out, "current")["reading"] == expected


def test_a_line_that_touches_the_site() -> None:
    """At 0 km from the site's edge there is no straight band (no ratio), and the reading is
    taken on the route from the power house."""
    touch = gm.Distance(
        "gridfinder",
        "gridfinder predicted",
        0.0,
        "gridfinder",
        "predicted",
        0.4,
        0.5,
        1.0,
        "routed",
    )
    out = _run([MAPPED, touch])
    g = _layer(out, "gridfinder")
    assert g["km"] == 0.0 and g["priced_km"] == 0.5
    assert g["breakeven_km"] is None and g["breakeven_band_km"] is None
    assert g["breakeven_band_route_km"] is not None
    assert g["reading"] == "grid"  # half a km of route, below the band's low end
    assert out["predicted_flag"]["gridfinder_km"] == 0.0


def test_a_layer_without_a_distance() -> None:
    none = gm.Distance("gridfinder", "gridfinder predicted", None, "", "predicted")
    out = _run([MAPPED, none])
    g = _layer(out, "gridfinder")
    assert g["km"] is None and g["priced_km"] is None and g["reading"] is None
    assert g["breakeven_km"] is None and g["breakeven_band_km"] is None
    assert out["predicted_flag"] is None
    # no gridfinder row at all: the layer is still listed, empty
    out = _run([MAPPED])
    assert [x["key"] for x in out["layers"]] == ["current", "gridfinder"]
    assert _layer(out, "gridfinder")["km"] is None and out["predicted_flag"] is None


def test_the_flag_when_the_predicted_line_is_closer() -> None:
    out = _run([MAPPED, PREDICTED])
    reading = _layer(out, "gridfinder")["reading"]
    assert reading is not None
    assert out["predicted_flag"] == {
        "gridfinder_km": 19.4,
        "mapped_km": 50.3,
        "reading": reading,
        "text": FLAG.format(gridfinder="19.4 km", mapped="50.3 km", reading=reading),
    }
    # not when the mapped line is as close or closer
    assert _run([MAPPED, dataclasses.replace(PREDICTED, km=50.3)])["predicted_flag"] is None
    assert _run([MAPPED, dataclasses.replace(PREDICTED, km=60.0)])["predicted_flag"] is None
    # with no mapped line found, the predicted line is flagged, read on its own route
    out = _run([NO_MAPPED, PREDICTED])
    f = out["predicted_flag"]
    g = _layer(out, "gridfinder")
    assert f["mapped_km"] is None and g["reading"] is not None
    assert f["text"] == FLAG.format(gridfinder="19.4 km", mapped="no line", reading=g["reading"])
    assert _layer(out, "current")["reading"] is None


def test_the_flag_text_and_its_additions_are_parameters() -> None:
    p = PARAMS["grid_predicted_flag_text"]
    assert p.value == FLAG and p.tag == Tag.DEFAULT
    notes = PARAMS["grid_predicted_flag_country_notes"]
    assert notes.value == {"MOZ": MOZ_NOTE}
    assert PARAMS["grid_predicted_flag_lit_text"].value == LIT
    lit_year = PARAMS["grid_settlement_lit_year"]
    assert lit_year.value is None and lit_year.unit == "year" and "VIIRS" in lit_year.basis
    site = PARAMS["grid_site_note"]
    assert site.value == "" and "empty unless the user writes it" in site.basis
    fields = gm.GridInputs.__dataclass_fields__
    assert fields["predicted_flag_text"].default == FLAG
    assert fields["predicted_flag_country_note"].default == ""
    assert fields["predicted_flag_lit_text"].default == LIT
    assert fields["settlement_lit_year"].default is None
    assert fields["site_note"].default == ""
    custom = "gridfinder (estimate) {gridfinder}, mapped {mapped}: {reading}"
    out = _run([MAPPED, PREDICTED], predicted_flag_text=custom)
    reading = _layer(out, "gridfinder")["reading"]
    assert (
        out["predicted_flag"]["text"] == f"gridfinder (estimate) 19.4 km, mapped 50.3 km: {reading}"
    )
    with pytest.raises(ValueError, match="grid_predicted_flag_text"):
        _run([MAPPED, PREDICTED], predicted_flag_text="Predicted line at {distance}")
    with pytest.raises(ValueError, match="grid_predicted_flag_lit_text"):
        _run([MAPPED, PREDICTED], predicted_flag_lit_text="Lit in {when}")


def test_the_flag_carries_the_country_note_the_lights_and_the_site_note() -> None:
    """The base text, then the country's note (Mozambique's EDM sentence)."""
    base = _run([MAPPED, PREDICTED])
    reading = _layer(base, "gridfinder")["reading"]
    head = FLAG.format(gridfinder="19.4 km", mapped="50.3 km", reading=reading)
    assert base["predicted_flag"]["text"] == head
    moz = _run([MAPPED, PREDICTED], predicted_flag_country_note=MOZ_NOTE)
    assert moz["predicted_flag"]["text"] == f"{head} {MOZ_NOTE}"
    lit = _run(
        [MAPPED, PREDICTED],
        predicted_flag_country_note=MOZ_NOTE,
        settlement_lit_year=2023,
        site_note=SITE_NOTE,
    )
    assert lit["predicted_flag"]["text"] == (
        f"{head} {MOZ_NOTE} {LIT.format(year=2023)} {SITE_NOTE}"
    )
    # no flag, no additions: the mapped line is the closer one
    far = _run(
        [MAPPED, dataclasses.replace(PREDICTED, km=60.0)],
        predicted_flag_country_note=MOZ_NOTE,
        site_note=SITE_NOTE,
    )
    assert far["predicted_flag"] is None


def test_no_existing_number_moves() -> None:
    """Today's figures on the same inputs (ef709e2), kept to the cent."""
    off = {"block9.grid_comparison_same_basis": False}
    out = _run([MAPPED, PREDICTED], inp=_inputs(500.0, assumptions=off))
    assert out["breakeven_km"] == 29.913 and out["breakeven_route_km"] == 41.629
    assert out["breakeven_band_km"] == [11.959, 78.567]
    assert [(d["key"], d["grid_per_connection_usd"], d["grid_wins"]) for d in out["distances"]] == [
        ("current", 3810.98, False),
        ("gridfinder", 1876.24, True),
    ]
    assert out["winner_at_headline"] == "mini-grid"
    assert out["verdict"] == (
        "At 50.3 km from the mapped MV line (61.0 km along the roads), extending the grid costs "
        "about USD 3,811 per connection against USD 2,618 for the mini-grid. The grid wins "
        "inside 29.9 km."
    )


def test_a_negative_breakeven_reads_the_mini_grid_at_any_distance() -> None:
    """Where the grid costs more than the mini-grid before any line is built, d* < 0: the
    mini-grid is cheaper at every distance. Today's sentence says the grid wins there."""
    cat = {**_inputs(500.0).catalogue, "grid_cost_of_supply": 5.0}  # type: ignore[attr-defined]
    inp = _inputs(500.0, catalogue=cat)
    out = _run([MAPPED, PREDICTED], inp=inp)
    assert out["breakeven_km"] < 0 and out["winner_at_headline"] == "mini-grid"
    assert out["verdict"].endswith("the mini-grid costs less at any distance for this demand.")
    assert "the grid wins at any distance" not in out["verdict"]
    assert [x["reading"] for x in out["layers"]] == ["mini-grid", "mini-grid"]


def test_the_portfolio_row_carries_both_readings() -> None:
    inp = _inputs(500.0)
    out = _run([MAPPED, PREDICTED], inp=inp)
    row = gm.portfolio_row(inp, out, {}, None)
    m, g = _layer(out, "current"), _layer(out, "gridfinder")
    assert row["grid_reading"] == m["reading"]
    assert row["breakeven_band_route_km"] == m["breakeven_band_route_km"]
    assert row["gridfinder_distance_km"] == 19.4 and row["gridfinder_priced_km"] == 24.0
    assert row["gridfinder_grid_per_connection_usd"] == g["grid_per_connection_usd"]
    assert row["gridfinder_breakeven_band_km"] == g["breakeven_band_km"]
    assert row["gridfinder_reading"] == g["reading"] and row["gridfinder_closer"] is True
    # today's keys keep their values
    assert row["grid_distance_km"] == 50.3 and row["grid_priced_km"] == 70.0
    assert row["breakeven_band_km"] == out["breakeven_band_km"]
    far = _run([MAPPED, dataclasses.replace(PREDICTED, km=60.0)], inp=inp)
    assert gm.portfolio_row(inp, far, {}, None)["gridfinder_closer"] is False
    empty = _run([MAPPED], inp=inp)
    row = gm.portfolio_row(inp, empty, {}, None)
    assert row["gridfinder_distance_km"] is None and row["gridfinder_closer"] is None
