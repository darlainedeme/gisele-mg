"""Block 4 keeps its productive day of years 1 and 5 by activity (`daily_by_activity_kw`): the
businesses found by type (typed and pinned), the found buildings whose activity is not typed,
each anchor, the users the density target expects and the household businesses. The groups
are the same terms as the day block 4 already reported, so they add up to it hour by hour.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block4 import productive as prod
from gisele.core.block4.anchor import Anchor
from gisele.core.block4.productive import run_productive
from gisele.core.pins import Pin
from tests.core.test_block4 import LAT0, LON0, _inputs

TOL = 5e-5  # kW: the day is stored to 5 or 6 decimals, each group to 6


def _adds_up(r: Any) -> None:
    for year, groups in r.daily_by_activity_kw.items():
        total = np.sum([np.asarray(v) for v in groups.values()], axis=0) if groups else 0.0
        np.testing.assert_allclose(
            total, r.daily_profile_kw[f"{year}_productive"], atol=TOL, err_msg=year
        )


def test_the_groups_add_up_to_the_productive_day() -> None:
    r = run_productive(_inputs())
    assert r.code_version == prod.OUTPUT_VERSION == "block4/20"
    assert set(r.daily_by_activity_kw) == {"year1", "year5"}
    _adds_up(r)
    groups = r.daily_by_activity_kw["year1"]
    # the twin's typed shops and mill by type, and its untyped commercial buildings together
    found = {k for k in groups if k.startswith("found, ")}
    assert "found, activity not typed" in found
    assert {k.removeprefix("found, ") for k in found} - {"activity not typed"} <= {
        u.type_id for u in r.loads
    }
    assert all(v >= 0 for day in groups.values() for v in day)


@pytest.mark.parametrize("scenario", ["low", "central", "high"])
def test_anchors_pins_and_household_businesses_are_groups_of_their_own(scenario: str) -> None:
    mill = Anchor(name="mill", kw=7.5, hours_per_day=6, lon=LON0, lat=LAT0 + 0.001)
    pins = (Pin(kind="milling", count=2, kw=11.0, source="synthetic field visit"),)
    r = run_productive(_inputs(anchors=(mill,), pins=pins, scenario=scenario))
    _adds_up(r)
    y5 = r.daily_by_activity_kw["year5"]
    # the anchor's own day: the energy block 4 states for it
    assert sum(y5["anchor, mill"]) == pytest.approx(r.anchors[0]["kwh_day"], rel=1e-5)
    # two pinned mills at 11 kW: 22 kWh a day each, on the milling shape
    assert sum(y5["found, milling"]) >= 2 * 22.0 - 1e-4
    # lever 2's new entrepreneurs are in block 4's own day, so they are a group of it
    if any(yt.new_entrepreneurs.p50 > 0 for yt in r.by_year):
        assert sum(y5["household businesses"]) > 0


@pytest.mark.parametrize("all_facilities", [False, True])
def test_on_a_run_the_split_follows_productive_use_v2_and_appliance_finance(
    tmp_path_factory: pytest.TempPathFactory,
    all_facilities: bool,
) -> None:
    """The synthetic site, blocks 1 to 4, productive use v2 on (the default) with a pinned
    mill: block 4's stored day by activity adds up to its stored productive day, with finance
    off and with finance paygo, where the uplift is a group of its own."""
    from fastapi.testclient import TestClient

    from gisele.api.app import create_app
    from gisele.core import graph
    from gisele.core.block4.appliance_finance import SWITCH
    from gisele.data.adapters import MEMO
    from tests.api.test_appliance_finance import FIXED
    from tests.fixtures import synthetic
    from tests.fixtures.golden import block, new_site, run

    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("act_data"))
    client = TestClient(
        create_app(
            profile="test",
            ctx=ctx,
            home=tmp_path_factory.mktemp("act_home"),
            skip=tuple(
                n.id for n in graph.nodes() if n.id not in {"block1", "block2", "block3", "block4"}
            ),
        )
    )
    site = new_site(client)
    params = {
        **FIXED,
        "bundles": ["central"],
        "pins": [{"kind": "milling", "kwh_day": 12, "source": "synthetic field visit"}],
    }
    for assumptions, finance in (({}, False), ({SWITCH: "paygo"}, True)):
        # the preset list's formats: the population plan off
        assumptions = {
            **assumptions,
            "block3.all_public_facilities": all_facilities,
            "block4.population_productive": False,
        }
        b4 = block(client, run(client, site, {**params, "assumptions": assumptions}), "block4")
        assert b4["code_version"] == (
            prod.FACILITIES_OUTPUT_VERSION if all_facilities else "block4/20"
        )
        for year, groups in b4["daily_by_activity_kw"].items():
            total = np.sum([np.asarray(v) for v in groups.values()], axis=0)
            np.testing.assert_allclose(
                total, b4["daily_profile_kw"][f"{year}_productive"], atol=TOL, err_msg=year
            )
            assert ("appliance finance" in groups) is finance
            # v2 on: the expected baseline leaves, the found businesses and candidates stay
            assert "expected from the density target" not in groups
            assert any(k.startswith("found, ") for k in groups)
