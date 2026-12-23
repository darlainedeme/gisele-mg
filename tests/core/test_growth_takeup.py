"""No growth in a connected household's use by default,
today's 8% the named high-demand sensitivity; and take-up low and high, the Kenyan curve's location
moved by log 0.8 and log 1.25."""

from __future__ import annotations

import math

import pytest

from gisele.core.block3 import model as m


def growth(assumptions: dict[str, object], bundle: str = "central") -> float:
    return float(m.bundle_params(bundle, assumptions)["growth"].value)


def test_no_growth_by_default_and_the_8_percent_as_high_demand() -> None:
    assert growth({}) == 0.0
    assert "Lee, Miguel and Wolfram 2020" in m.bundle_params("central", {})["growth"].sources[1]
    assert growth({"block3.growth_calibrated": False}) == 0.08
    assert growth(m.SENSITIVITIES["high_demand"]["edits"]) == 0.08
    assert growth({"block3.central.growth": 0.05}) == 0.05  # an edit still wins
    # the other bundles are as they were
    assert growth({}, "low") == growth({"block3.growth_calibrated": False}, "low") == 0.0
    assert growth({}, "high") == growth({"block3.growth_calibrated": False}, "high")


def test_take_up_low_and_high_move_the_curve_by_log_k() -> None:
    mu = float(m.PARAMS["conn_log_mu"].value)
    low = m.SENSITIVITIES["takeup_low"]["edits"]["block3.conn_log_mu"]
    high = m.SENSITIVITIES["takeup_high"]["edits"]["block3.conn_log_mu"]
    assert low == pytest.approx(mu + math.log(0.8), abs=1e-6)
    assert high == pytest.approx(mu + math.log(1.25), abs=1e-6)
    assert high - mu == pytest.approx(mu - low, abs=1e-6)  # symmetric in log
    for name in ("takeup_low", "takeup_high"):
        assert set(m.SENSITIVITIES[name]["edits"]) == {"block3.conn_log_mu"}
        assert "TERESA" in m.SENSITIVITIES[name]["basis"]


def test_the_floor_switch_is_printed_only_when_on() -> None:
    """MicroGridsPy's power_floor_enforced: off, a run keeps its bytes."""
    from gisele.core.block6 import mgpy_bridge as mb
    from gisele.core.params import resolve

    off = mb.shown(resolve(mb.PARAMS, {"mgpy.power_floor_enforced": False}, "mgpy"))
    assert "power_floor_enforced" not in off
    assert mb.shown(resolve(mb.PARAMS, {}, "mgpy"))["power_floor_enforced"].value is True
    # block 3's switch the same way (demand.py's parameter filter reads this key)
    assert m.GROWTH_CALIBRATED_KEY == "growth_calibrated" and m.GROWTH_CALIBRATED_KEY in m.PARAMS
