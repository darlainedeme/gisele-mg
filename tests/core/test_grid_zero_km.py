"""Where a mapped line crosses the site, the connection point is 0.0 km from its edge. The verdict
found that headline and quoted its figure, while the comparison table picked its headline with
`d.km`, which is false at 0.0, and left the grid column blank. The table now prices a 0.0 km
headline as the verdict does, and the route's own ratio, priced km over straight km, is taken only
above 0 km."""

from __future__ import annotations

from typing import Any

import pytest

from gisele.core.block9 import grid as gm
from gisele.core.block9.model import CODE_VERSION, UNSELECTED_OUTPUT_VERSION, _setup
from tests.core.test_block9 import _inputs

DETOUR = "the detour factor (no route along the roads for the headline distance)"
ROUTE = "the headline route's priced km over its straight km from the site edge"


def _run(distances: list[gm.Distance]) -> dict[str, Any]:
    inp: Any = _inputs(500.0)
    grid = gm.GridInputs(**{**inp.grid.__dict__, "distances": list(distances)})
    return gm.compare(grid, _setup(inp), inp)


def _table(out: dict[str, Any]) -> dict[str, Any]:
    return {r["row"]: r["grid_usd"] for r in out["table"]}


def _head(out: dict[str, Any]) -> dict[str, Any]:
    return next(d for d in out["distances"] if d["key"] == out["headline_distance"])


def _ratio(out: dict[str, Any]) -> tuple[float, str]:
    mv = out["options"]["mv_line"]
    return mv["priced_per_straight_km"], mv["priced_per_straight_km_basis"]


@pytest.mark.parametrize(
    "crossing",
    [
        # a mapped line crosses the site and the route step found the way to it
        gm.Distance("current", "mapped", 0.0, "OSM", "connection point", 0.4, 0.5, 1.0, "routed"),
        # no route: the straight line, 0 km, times the detour factor
        gm.Distance("current", "mapped", 0.0, "OSM", "connection point"),
    ],
    ids=["routed", "no route"],
)
def test_a_headline_at_zero_km_fills_the_grid_column_the_verdict_quotes(
    crossing: gm.Distance,
) -> None:
    out = _run([crossing])
    head = _head(out)
    assert head["km"] == 0.0 and head["grid_per_connection_usd"] is not None
    assert out["verdict"].startswith("At 0.0 km")
    table = _table(out)
    # every grid figure of the table is filled, and its cost per connection is the one the
    # verdict quotes, the headline row's
    for row, usd in table.items():
        if row.startswith(("LV network", "Supply", "Net present", "Per connection", "Level")):
            assert usd is not None, row
    assert table["Per connection (households for the kits)"] == pytest.approx(
        head["grid_per_connection_usd"], abs=0.01
    )
    # the route's ratio needs a km above 0: at 0 km it is the detour factor's
    assert _ratio(out)[1] == DETOUR


def test_a_headline_above_zero_km_is_priced_as_before() -> None:
    """The default path, unchanged: the headline's own route ratio, and the table's grid
    column equal to the headline row's figure."""
    out = _run([gm.Distance("current", "mapped", 4.0, "OSM", "connection point", 6.0, 6.4, 0.8)])
    ratio, basis = _ratio(out)
    assert basis == ROUTE and ratio == pytest.approx(6.4 / 4.0)
    head = _head(out)
    assert _table(out)["Per connection (households for the kits)"] == pytest.approx(
        head["grid_per_connection_usd"], abs=0.01
    )


def test_no_mapped_headline_still_leaves_the_column_blank() -> None:
    out = _run([gm.Distance("current", "mapped", None, "", "connection point")])
    assert out["verdict"] == "no mapped connection point to compare against"
    assert _table(out)["Net present cost"] is None


def test_the_version_moves_on_every_run() -> None:
    """Every run's label moves (block 1's ceiling, not "up to 66 kV"), so the result
    envelope prints the new version whatever the run."""
    assert UNSELECTED_OUTPUT_VERSION == "block9/30"
    # 31 keys the currency bundles' own flag and prints only where a bundle carries it; 32 the
    # load held to the horizon, printed only where it is
    assert CODE_VERSION == "block9/37"


def test_the_label_says_block_1_s_ceiling() -> None:
    """The headline's label reads block 1's MV ceiling where it said "up to 66 kV" whatever
    the ceiling was: 33 kV by default, a user's edit where block 1 recorded one, and block
    1's parameter where its output records none."""
    from gisele.api import runner

    def b1(kv: float) -> dict[str, Any]:
        return {"parameters": {"mv_max_kv": {"value": kv, "unit": "kV", "tag": "default"}}}

    assert runner.mv_ceiling_kv(b1(33.0), {}) == 33.0
    assert runner.mv_ceiling_kv(b1(66.0), {}) == 66.0
    assert runner.mv_ceiling_kv({}, {}) == 33.0
    label = runner.connection_point_label(33.0)
    assert label == "grid connection point today (mapped MV line up to 33 kV or substation)"
    assert "66" not in label
    assert "up to 22 kV" in runner.connection_point_label(22.0)
