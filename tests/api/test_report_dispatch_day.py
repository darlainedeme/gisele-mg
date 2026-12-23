"""The printed dispatch day stacks block 6's PV once (found with item d).

Block 6's PV used already holds the PV that charges the battery. The figure used to stack
PV used and then hatch the charge above it, so the charge was drawn twice.
"""

from __future__ import annotations

import numpy as np

from gisele.api import report_figs as figs


def _day(**cols: list[float]) -> dict[str, list[float]]:
    n = len(cols["load"])
    base = {"battery_net": [0.0] * n, "genset": [0.0] * n, "soc": [0.5] * n}
    return {**base, **cols}


def test_pv_charging_the_battery_is_drawn_once() -> None:
    day = _day(load=[6.0], pv_used=[10.0], battery_net=[-4.0], spilled=[1.0])
    lay = figs.dispatch_layers(day)
    assert lay["pv_load"].tolist() == [6.0] and lay["pv_charge"].tolist() == [4.0]
    top = lay["pv_load"] + lay["discharge"] + lay["genset"]
    assert top.tolist() == day["load"]
    # the hatched charge ends where PV used does, and spill sits above it
    assert (top + lay["pv_charge"]).tolist() == day["pv_used"]
    assert (top + lay["pv_charge"] + lay["spilled"]).tolist() == [11.0]


def test_a_charge_the_pv_cannot_cover_stays_in_the_generator_band() -> None:
    day = _day(load=[4.0], pv_used=[2.0], battery_net=[-3.0], genset=[5.0])
    lay = figs.dispatch_layers(day)
    assert lay["pv_charge"].tolist() == [2.0] and lay["pv_load"].tolist() == [0.0]
    total = lay["pv_load"] + lay["discharge"] + lay["genset"] + lay["pv_charge"]
    assert total.tolist() == [7.0]  # PV used plus the generator, each once


def test_discharge_hours_and_the_figure() -> None:
    h = 24
    rng = np.random.default_rng(0)
    net = rng.uniform(-3, 3, h)
    pv = np.maximum(net * -1, 0) + rng.uniform(0, 2, h)
    day = _day(
        load=list(rng.uniform(1, 4, h)),
        pv_used=list(pv),
        battery_net=list(net),
        genset=list(rng.uniform(0, 1, h)),
    )
    lay = figs.dispatch_layers(day)
    supply = pv + np.clip(net, 0, None) + np.asarray(day["genset"])
    stacked = lay["pv_load"] + lay["discharge"] + lay["genset"] + lay["pv_charge"]
    assert np.allclose(stacked, supply)
    out = figs.dispatch_day(day)
    assert "PV to the load" in out and "PV to the battery" in out and "PV used" not in out
